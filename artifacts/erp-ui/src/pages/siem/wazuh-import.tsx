import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Loader2 } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { useToast } from "@/hooks/use-toast";

type ImportState = {
  status: string;
  message: string;
  finished_at?: string;
  attempts?: number;
  last_successful_end?: string | null;
  cancel_requested_at?: string | null;
  counts: Record<string, number>;
  automatic?: {
    enabled: boolean; worker_online: boolean; poll_seconds: number; inventory_seconds: number;
    status: string; message: string; last_success_at?: string | null; next_alert_at?: string | null;
  };
};

export default function WazuhImportPanel({ onImported }: { onImported: () => void }) {
  const { token, user, role } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const allowed = role === "superadmin" || role === "tenant_admin" || (Array.isArray(user?.permissions) && user.permissions.includes("SL_SIEM.sync_wazuh"));
  const canConfigure = allowed && (role === "superadmin" || role === "tenant_admin" || (Array.isArray(user?.permissions) && user.permissions.includes("SL_SIEM.configure_wazuh")));
  const [minutes, setMinutes] = useState("1");
  const [maximum, setMaximum] = useState("5000");
  const [confirmed, setConfirmed] = useState(false);
  const key = ["siem", "import", token, user?.organization_id, user?.active_membership_id, user?.active_role_group_name];
  const request = async (init?: RequestInit): Promise<ImportState> => {
    const response = await fetch("/api/siem/connection/import/", { ...init, headers: {
      Authorization: `Token ${token}`, "Content-Type": "application/json",
    }});
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const query = useQuery({ queryKey: key, enabled: Boolean(allowed && token && active),
    queryFn: ({ signal }) => request({ signal }), retry: false,
    refetchInterval: active ? 10_000 : false });
  const automatic = useMutation({
    mutationFn: async (enabled: boolean) => {
      const response = await fetch("/api/siem/connection/automatic/", { method: "POST",
        headers: { Authorization: `Token ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }) });
      if (!response.ok) throw await apiErrorFromResponse(response);
      return response.json();
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key }),
    onError: (error: Error) => toast({ title: "Automatic sync could not change", description: error.message, variant: "destructive" }),
  });
  const run = useMutation({
    mutationFn: () => request({ method: "POST", body: JSON.stringify({ minutes: Number(minutes), maximum: Number(maximum), confirm_import: confirmed }) }),
    onMutate: () => {
      queryClient.setQueryData<ImportState>(key, (current) => ({
        status: "running",
        message: "Starting a bounded Security engine import.",
        counts: current?.counts ?? {},
        automatic: current?.automatic,
      }));
    },
    onSuccess: async (result) => {
      queryClient.setQueryData<ImportState>(key, (current) => ({ ...current, ...result }));
      await queryClient.invalidateQueries({ queryKey: ["siem"] });
      onImported();
      toast({ title: "Security engine alerts imported", description: `${result.counts.events_created ?? 0} new events; ${result.counts.duplicates ?? 0} duplicates preserved.` });
    },
    onError: async (error: Error) => {
      await query.refetch();
      toast({ title: "Import could not complete", description: error.message, variant: "destructive" });
    },
  });
  const cancel = useMutation({
    mutationFn: async () => {
      const response = await fetch("/api/siem/connection/import/cancel/", {
        method: "POST",
        headers: { Authorization: `Token ${token}`, "Content-Type": "application/json" },
      });
      if (!response.ok) throw await apiErrorFromResponse(response);
      return response.json() as Promise<ImportState>;
    },
    onSuccess: async (result) => {
      queryClient.setQueryData<ImportState>(key, (current) => ({ ...current, ...result }));
      await query.refetch();
    },
    onError: (error: Error) => toast({
      title: "Cancellation could not be requested",
      description: error.message,
      variant: "destructive",
    }),
  });
  if (!allowed) return null;
  return <section className="space-y-4 rounded-xl border bg-card p-5" aria-label="Import Security engine alert events">
    <div className="rounded-lg border bg-muted/30 p-3 text-xs" aria-label="Automatic Security engine sync">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">Automatic Security engine sync</h2>
        {canConfigure && <Button size="sm" variant="outline" disabled={!query.data || automatic.isPending}
          onClick={() => automatic.mutate(!query.data?.automatic?.enabled)}>
          {query.data?.automatic?.enabled ? "Pause automatic sync" : "Enable automatic sync"}
        </Button>}
      </div>
      <p className="mt-2 font-medium">{!query.data ? "Checking sync status…" : !query.data.automatic?.enabled ? "Paused" : !query.data.automatic.worker_online ? "Enabled — worker offline" : query.data.automatic.status.replaceAll("_", " ")}</p>
      <p className="mt-1 text-muted-foreground">Alerts every {query.data?.automatic?.poll_seconds ?? 15} seconds after each batch; inventory every {(query.data?.automatic?.inventory_seconds ?? 300) / 60} minutes. Busy or unavailable servers trigger slower retries. Screens refresh ERP data only.</p>
      {query.data?.automatic?.message && <p className="mt-1 text-muted-foreground">{query.data.automatic.message}</p>}
      {query.data?.automatic?.last_success_at && <p className="mt-1">Last successful sync: {new Date(query.data.automatic.last_success_at).toLocaleString()}</p>}
      {query.data?.automatic?.enabled && !query.data.automatic.worker_online && <p className="mt-1 text-amber-700">The background worker must be running to import new alerts.</p>}
      {query.data?.automatic?.status === "backoff" && query.data.automatic.next_alert_at && <p className="mt-1">Next retry: {new Date(query.data.automatic.next_alert_at).toLocaleString()}</p>}
    </div>
    <div><h2 className="text-sm font-semibold">Import endpoint alert logs</h2>
      <p className="mt-1 text-xs leading-relaxed text-muted-foreground">Manually import an additional bounded Security engine alert window. Repeated imports preserve existing events and investigation decisions. Automatic ingestion runs independently in the background; searches, charts and exports use stored ERP records. Full raw-log archives require a separate feed.</p>
    </div>
    <div className="flex flex-wrap items-end gap-4">
      <label className="space-y-1 text-xs"><span className="block">Import window</span>
        <select aria-label="Security engine import window" className="h-9 rounded-md border bg-background px-3" value={minutes} onChange={(event) => setMinutes(event.target.value)} disabled={run.isPending}>
          <option value="1">Last minute</option><option value="5">Last 5 minutes</option><option value="15">Last 15 minutes</option><option value="60">Last hour</option><option value="1440">Last 24 hours</option>
        </select></label>
      <label className="space-y-1 text-xs"><span className="block">Alert limit</span>
        <select aria-label="Security engine import alert limit" className="h-9 rounded-md border bg-background px-3" value={maximum} onChange={(event) => setMaximum(event.target.value)} disabled={run.isPending}>
          <option value="1000">1,000 alerts</option><option value="5000">5,000 alerts</option>
        </select></label>
      <Button disabled={!confirmed || run.isPending || query.data?.status === "running"} onClick={() => run.mutate()}>
        {run.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Download className="mr-2 h-4 w-4" />}Import Security engine alerts
      </Button>
      {query.data?.status === "running" && <Button variant="outline" disabled={cancel.isPending || Boolean(query.data.cancel_requested_at)} onClick={() => cancel.mutate()}>
        {cancel.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Cancel import
      </Button>}
    </div>
    <label className="flex items-start gap-2 text-xs"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} disabled={run.isPending} />
      <span>I authorize importing Security engine alert events into this organization’s ERP records.</span></label>
    {query.error && <p role="alert" className="text-xs text-red-600">{query.error.message}</p>}
    {query.data && <div role="status" className="rounded-lg bg-muted/40 p-3 text-xs">
      <p className="font-medium capitalize">{query.data.status.replaceAll("_", " ")}</p><p className="mt-1 text-muted-foreground">{query.data.message}</p>
      {query.data.finished_at && <p className="mt-1 text-muted-foreground">Last finished {new Date(query.data.finished_at).toLocaleString()}</p>}
      {query.data.attempts ? <p className="mt-1 text-muted-foreground">Request attempt {query.data.attempts}</p> : null}
      {query.data.last_successful_end && <p className="mt-1 text-muted-foreground">Incremental checkpoint through {new Date(query.data.last_successful_end).toLocaleString()}</p>}
      {query.data.cancel_requested_at && <p className="mt-1 text-muted-foreground">Cancellation requested; the current bounded API request will finish before any records are saved.</p>}
      {Object.keys(query.data.counts).length > 0 && <p className="mt-2">{query.data.counts.events_created ?? 0} new events · {query.data.counts.alerts_created ?? 0} alerts · {query.data.counts.endpoints_seen ?? 0} endpoints · {query.data.counts.duplicates ?? 0} duplicates</p>}
    </div>}
    <p className="text-[11px] text-muted-foreground">Choose Security data to search evidence, open incidents, document remediation and export PDF or CSV. Endpoint connection status comes from inventory snapshots. Pausing automatic sync lets the current batch finish. No endpoint response commands are sent.</p>
  </section>;
}
