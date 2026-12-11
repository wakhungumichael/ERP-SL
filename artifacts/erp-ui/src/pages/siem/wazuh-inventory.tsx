import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/context/use-auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ERPDataTable, type ERPTableColumn } from "@/components/erp/listing/data-table";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { downloadDocumentPdf } from "@/lib/document-download";
import { useToast } from "@/hooks/use-toast";

type Inventory = { synced_at: string | null; configured: boolean; tenant: { name: string; code: string }; counts: Record<string, number> };
type Group = { id: string; name: string; endpoint_count: number; active_count: number; disconnected_count: number };

function useInventoryRequest() {
  const { token, user } = useAuth();
  const scope = [token, user?.organization_id, user?.active_membership_id];
  const request = async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(`/api/siem/${path}`, { ...init, headers: {
      Authorization: `Token ${token}`, "Content-Type": "application/json", ...init?.headers,
    } });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  return { request, scope, token };
}

export function WazuhInventoryPanel({ source }: { source: string }) {
  const { request, scope, token } = useInventoryRequest();
  const cache = useQueryClient();
  const { toast } = useToast();
  const status = useQuery({ queryKey: ["siem", "inventory", ...scope], enabled: Boolean(token) && source === "wazuh",
    queryFn: () => request<Inventory>("connection/inventory/") });
  const sync = useMutation({ mutationFn: () => request<Inventory>("connection/inventory/", {
    method: "POST", body: JSON.stringify({ confirm_sync: true }),
  }), onSuccess: async () => {
    await cache.invalidateQueries({ queryKey: ["siem"] });
    toast({ title: "Security engine inventory synchronized", description: "Endpoint details and group memberships are ready to review." });
  }, onError: (error: Error) => toast({ title: "Inventory sync failed", description: error.message, variant: "destructive" }) });
  if (source !== "wazuh") return null;
  const data = status.data;
  return <section className="my-4 space-y-3 rounded-xl border bg-card p-4" aria-label="Security engine inventory status">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="text-sm font-semibold">Security engine endpoint inventory</h2>
        <p className="mt-1 text-xs text-muted-foreground">{data ? `${data.tenant.name} (${data.tenant.code})` : "Active organization"}</p></div>
      <Button size="sm" disabled={!data?.configured || sync.isPending} onClick={() => sync.mutate()}>
        {sync.isPending ? "Reading inventory…" : "Sync Security engine inventory"}
      </Button>
    </div>
    {status.error && <p role="alert" className="text-sm text-destructive">{(status.error as Error).message}</p>}
    {data && !data.configured && <p className="text-sm text-amber-700 dark:text-amber-300">This organization has no enabled Security manager connection. Open Integrations to configure its connection.</p>}
    {data?.synced_at ? <div className="text-xs text-muted-foreground">
      {data.counts.endpoints ?? 0} endpoints · {data.counts.groups ?? 0} groups · {data.counts.active ?? 0} active · {data.counts.disconnected ?? 0} disconnected
      <p className="mt-1">Inventory read: {new Date(data.synced_at).toLocaleString()}. Status reflects this snapshot.</p>
    </div> : <p className="text-xs text-muted-foreground">Inventory has not been synchronized. Alert events alone show only endpoints observed in imported alerts.</p>}
    <p className="text-[11px] text-muted-foreground">Reads agents and their group memberships. Group and enrollment actions use the separate management controls. Inventory sync reads observed state; it sends no endpoint response commands.</p>
  </section>;
}

export function WazuhGroupsPanel({ source }: { source: string }) {
  const { request, scope, token } = useInventoryRequest();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [exporting, setExporting] = useState(false);
  const { toast } = useToast();
  const query = useQuery({ queryKey: ["siem", "groups", ...scope, source, search, page], enabled: Boolean(token),
    queryFn: () => request<{ count: number; results: Group[]; next: string | null; previous: string | null }>(
      `groups/?${new URLSearchParams({ source, search, page: String(page), page_size: "25" })}`) });
  const columns: ERPTableColumn<Group>[] = [
    { key: "name", label: "Endpoint group", render: row => row.name },
    { key: "endpoints", label: "Endpoints", render: row => row.endpoint_count },
    { key: "active", label: "Active", render: row => row.active_count },
    { key: "disconnected", label: "Disconnected", render: row => row.disconnected_count },
  ];
  const download = async (format: "csv" | "pdf") => {
    setExporting(true);
    try {
      const response = await fetch(`/api/siem/groups/?${new URLSearchParams({ source, search, download: format })}`, { headers: { Authorization: `Token ${token}` } });
      if (!response.ok) throw await apiErrorFromResponse(response);
      const name = `sl-siem-${source}-groups.${format}`;
      if (format === "pdf") await downloadDocumentPdf(response, name);
      else {
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a"); link.href = url; link.download = name; link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (error) { toast({ title: "Export failed", description: (error as Error).message, variant: "destructive" }); }
    finally { setExporting(false); }
  };
  return <section className="space-y-3">
    <div className="flex flex-wrap items-center gap-2">
      <Input className="max-w-sm" aria-label="Search endpoint groups" placeholder="Search endpoint groups…" value={search} onChange={event => { setSearch(event.target.value); setPage(1); }} />
      <Button variant="outline" size="sm" disabled={exporting || !query.data} onClick={() => download("pdf")}>PDF report</Button>
      <Button variant="outline" size="sm" disabled={exporting || !query.data} onClick={() => download("csv")}>Export CSV</Button>
    </div>
    <p className="text-xs text-muted-foreground">Groups observed in the latest Manager agent inventory. An endpoint can belong to several groups; empty configured groups are not listed.</p>
    {query.error && <p role="alert" className="text-sm text-destructive">{(query.error as Error).message}</p>}
    <ERPDataTable<Group> label="Endpoint groups" rows={query.data?.results ?? []} columns={columns} toolbar={false} emptyState={query.isLoading ? "Loading groups…" : "No groups in this inventory. Sync Security engine inventory first."} />
    <div className="flex items-center justify-between gap-3 text-xs"><span>{query.data?.count ?? 0} groups</span><div className="flex gap-2">
      <Button variant="outline" size="sm" disabled={!query.data?.previous} onClick={() => setPage(page - 1)}>Previous</Button>
      <Button variant="outline" size="sm" disabled={!query.data?.next} onClick={() => setPage(page + 1)}>Next</Button>
    </div></div>
  </section>;
}
