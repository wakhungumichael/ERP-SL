import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { ERPDataTable, type ERPTableColumn } from "@/components/erp/listing/data-table";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { downloadDocumentPdf } from "@/lib/document-download";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { useToast } from "@/hooks/use-toast";

type Kind = "fim" | "sca" | "mitre";
type Row = { id: string; code?: string; name?: string; hostname?: string; timestamp?: string; severity?: string;
  fim_path?: string; fim_change?: string; sca_policy?: string; sca_title?: string; sca_result?: string;
  event_count?: number; endpoint_count?: number; last_seen?: string; description?: string;
  analysis?: { fim?: Record<string, unknown>; sca?: Record<string, unknown>; source_truncated?: boolean };
  techniques?: { code: string; name: string }[]; tactics?: string[]; raw?: unknown };
type Result = { results: Row[]; count: number; analysis_pending: number; summary: Record<string, number | Record<string, number>>;
  tactics?: { name: string; count: number }[] };
const names = { fim: "File integrity changes", sca: "Configuration assessment alerts", mitre: "MITRE ATT&CK coverage" };
const selectClass = "h-9 rounded-md border bg-background px-2 text-xs";
const pretty = (value?: string) => value?.replaceAll("_", " ") || "Not reported";

export default function SiemAnalysisPanel({ kind, source }: { kind: Kind; source: string }) {
  const { token, user } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const { toast } = useToast();
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [hours, setHours] = useState("24");
  const [severity, setSeverity] = useState("");
  const [result, setResult] = useState("");
  const [agent, setAgent] = useState("");
  const [policy, setPolicy] = useState("");
  const [tactic, setTactic] = useState("");
  const [technique, setTechnique] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [evidencePage, setEvidencePage] = useState(1);
  const [selected, setSelected] = useState<Row | null>(null);
  const [exporting, setExporting] = useState(false);
  useEffect(() => { const timeout = setTimeout(() => { setDebouncedSearch(search); setPage(1); }, 300); return () => clearTimeout(timeout); }, [search]);
  useEffect(() => { setPage(1); setSelected(null); setTactic(""); setTechnique(""); setResult(""); setPolicy(""); }, [kind, source, user?.organization_id]);
  const params = new URLSearchParams({ source, hours, severity, search: debouncedSearch, agent_id: agent.trim(),
    policy: policy.trim(), tactic, technique, ordering: "-timestamp", [kind === "fim" ? "fim_change" : "sca_result"]: result });
  const scope = [token, user?.organization_id, user?.active_membership_id, user?.active_role_group_name];
  const request = async <T,>(path: string, signal?: AbortSignal): Promise<T> => {
    const response = await fetch(`/api/siem/analysis/${path}`, { signal, headers: { Authorization: `Token ${token}` } });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const query = useQuery({ queryKey: ["siem", "analysis", ...scope, kind, params.toString(), page, pageSize],
    enabled: Boolean(token && active), retry: false,
    queryFn: ({ signal }) => request<Result>(`${kind}/?${params}&page=${page}&page_size=${pageSize}`, signal), refetchInterval: active ? 10_000 : false });
  const detail = useQuery({ queryKey: ["siem", "analysis-detail", ...scope, selected?.id, source, hours],
    enabled: Boolean(token && active && selected), retry: false,
    queryFn: ({ signal }) => request<Row>(`events/${selected?.id}/?source=${source}&hours=${hours}`, signal) });
  useEffect(() => { setEvidencePage(1); }, [technique, source, hours, debouncedSearch, tactic]);
  const evidence = useQuery({ queryKey: ["siem", "mitre-evidence", ...scope, params.toString(), evidencePage],
    enabled: Boolean(token && active && kind === "mitre" && technique), retry: false,
    queryFn: ({ signal }) => request<{ count: number; results: Row[] }>(`mitre/?${params}&events=1&page=${evidencePage}&page_size=25`, signal), refetchInterval: active ? 10_000 : false });
  const download = async (format: "csv" | "pdf") => {
    setExporting(true);
    try {
      const exportParams = new URLSearchParams(params); exportParams.set("download", format);
      const response = await fetch(`/api/siem/analysis/${kind}/?${exportParams}`, { headers: { Authorization: `Token ${token}` } });
      if (!response.ok) throw await apiErrorFromResponse(response);
      const name = `sl-siem-${source}-${kind}.${format}`;
      if (format === "pdf") await downloadDocumentPdf(response, name);
      else { const url = URL.createObjectURL(await response.blob()); const link = document.createElement("a");
        link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
    } catch (error) { toast({ title: "Export failed", description: (error as Error).message, variant: "destructive" }); }
    finally { setExporting(false); }
  };
  const columns: ERPTableColumn<Row>[] = kind === "mitre" ? [
    { key: "code", label: "Technique", render: row => <Button variant="link" onClick={() => { setTechnique(row.code ?? ""); setPage(1); }}>{row.code}</Button> },
    { key: "name", label: "Reported name", render: row => row.name || "Not reported" },
    { key: "events", label: "Events", render: row => row.event_count },
    { key: "endpoints", label: "Endpoints", render: row => row.endpoint_count },
    { key: "last", label: "Last observed", render: row => row.last_seen ? new Date(row.last_seen).toLocaleString() : "—" },
  ] : [
    { key: "timestamp", label: "Observed", render: row => row.timestamp ? new Date(row.timestamp).toLocaleString() : "—" },
    { key: "hostname", label: "Endpoint", render: row => row.hostname },
    { key: "severity", label: "Severity", render: row => <span className="capitalize">{row.severity}</span> },
    ...(kind === "fim" ? [
      { key: "file", label: "File path", render: (row: Row) => <Button variant="link" className="max-w-md truncate text-left" onClick={() => setSelected(row)}>{row.fim_path || row.description || "Review change"}</Button> },
      { key: "change", label: "Change", render: (row: Row) => pretty(row.fim_change) },
    ] : [
      { key: "policy", label: "Policy", render: (row: Row) => row.sca_policy || "Not reported" },
      { key: "check", label: "Check", render: (row: Row) => <Button variant="link" className="max-w-md truncate text-left" onClick={() => setSelected(row)}>{row.sca_title || row.description || "Review assessment"}</Button> },
      { key: "result", label: "Result", render: (row: Row) => <span className={row.sca_result === "failed" ? "font-medium text-red-600" : row.sca_result === "passed" ? "text-emerald-700" : ""}>{pretty(row.sca_result)}</span> },
    ]),
  ];
  const current = detail.data;
  const facts = kind === "fim" ? current?.analysis?.fim : current?.analysis?.sca;
  return <section className="space-y-4" aria-label={names[kind]}>
    <div className="rounded-lg border bg-card p-4">
      <h2 className="text-sm font-semibold">{names[kind]}</h2>
      <p className="mt-1 text-xs text-muted-foreground">{kind === "fim" ? "Review observed file changes, hashes and reported user/process evidence." : kind === "sca" ? "Review policy check changes reported in Security engine alerts. This is alert history; a missing or old result does not establish current compliance." : "Techniques and tactics reported by imported rules. Counts represent observations, rather than complete framework coverage or confirmed attacks."} Searches and exports read ERP records.</p>
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <Input className="max-w-sm" aria-label={`Search ${kind}`} placeholder={kind === "fim" ? "Search path, host or description…" : kind === "sca" ? "Search policy, check or endpoint…" : "Search technique, host or description…"} value={search} onChange={event => setSearch(event.target.value)} />
      <select className={selectClass} aria-label="Analysis time range" value={hours} onChange={event => { setHours(event.target.value); setPage(1); }}>{[["24", "Last 24 hours"], ["168", "Last 7 days"], ["720", "Last 30 days"]].map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
      <select className={selectClass} aria-label="Analysis severity" value={severity} onChange={event => { setSeverity(event.target.value); setPage(1); }}><option value="">All severities</option>{["critical", "high", "medium", "low", "informational"].map(value => <option key={value} value={value}>{value}</option>)}</select>
      {kind !== "mitre" && <select className={selectClass} aria-label="Analysis result" value={result} onChange={event => { setResult(event.target.value); setPage(1); }}><option value="">All {kind === "fim" ? "changes" : "results"}</option>{(kind === "fim" ? ["added", "modified", "deleted"] : ["failed", "passed", "not_applicable", "unknown"]).map(value => <option key={value} value={value}>{pretty(value)}</option>)}</select>}
      <Button size="sm" variant="outline" disabled={exporting || !query.data} onClick={() => download("pdf")}>PDF report</Button>
      <Button size="sm" variant="outline" disabled={exporting || !query.data} onClick={() => download("csv")}>Export CSV</Button>
    </div>
    <div className="flex flex-wrap gap-2">
      <Input aria-label="Analysis agent ID" className="max-w-44" placeholder="Agent ID" value={agent} onChange={event => { setAgent(event.target.value); setPage(1); }} />
      {kind === "sca" && <Input aria-label="Assessment policy" className="max-w-xs" placeholder="Policy name" value={policy} onChange={event => { setPolicy(event.target.value); setPage(1); }} />}
      {kind === "mitre" && <>{technique && <Button variant="outline" size="sm" onClick={() => setTechnique("")}>Clear {technique} filter</Button>}{query.data?.tactics?.map(item => <Button key={item.name} size="sm" variant={tactic === item.name ? "default" : "outline"} onClick={() => { setTactic(tactic === item.name ? "" : item.name); setPage(1); }}>{item.name} · {item.count.toLocaleString()}</Button>)}</>}
    </div>
    {query.data && <div className="flex flex-wrap gap-4 rounded-lg bg-muted/40 p-3 text-xs">{Object.entries(query.data.summary).filter(([,value]) => typeof value === "number").map(([name,value]) => <span key={name}><strong>{Number(value).toLocaleString()}</strong> {pretty(name)}</span>)}<span>{query.data.count.toLocaleString()} matching {kind === "mitre" ? "techniques" : "observations"}</span></div>}
    {Boolean(query.data?.analysis_pending) && <p className="text-xs text-amber-700">{query.data?.analysis_pending.toLocaleString()} observations await local evidence indexing.</p>}
    {query.error && <p role="alert" className="text-sm text-destructive">{query.error.message}</p>}
    <ERPDataTable<Row> label={names[kind]} rows={query.data?.results ?? []} columns={columns} toolbar={false} emptyState={query.isLoading ? "Loading observations…" : "No observations match these filters. Check the time range and selected source; an empty view does not mean there are no risks."} />
    <ListingPagination page={page} pageSize={pageSize} totalCount={query.data?.count ?? 0} onPage={setPage} onPageSize={value => { setPageSize(value); setPage(1); }} wrap />
    {kind === "mitre" && technique && <section className="space-y-3 rounded-lg border bg-card p-4" aria-label="Technique evidence"><h3 className="text-sm font-semibold">{technique} · source observations</h3>
      {evidence.error && <p role="alert" className="text-xs text-destructive">{evidence.error.message}</p>}
      <ERPDataTable<Row> label="MITRE technique evidence" rows={evidence.data?.results ?? []} toolbar={false} columns={[
        { key: "time", label: "Observed", render: row => row.timestamp ? new Date(row.timestamp).toLocaleString() : "—" },
        { key: "host", label: "Endpoint", render: row => row.hostname },
        { key: "description", label: "Evidence", render: row => <Button variant="link" className="max-w-lg truncate text-left" onClick={() => setSelected(row)}>{row.description}</Button> },
        { key: "severity", label: "Severity", render: row => row.severity },
      ]} emptyState="No source observations match the selected filters." />
      <ListingPagination page={evidencePage} pageSize={25} totalCount={evidence.data?.count ?? 0} onPage={setEvidencePage} onPageSize={() => {}} wrap />
    </section>}
    <Dialog open={Boolean(selected)} onOpenChange={open => { if (!open) setSelected(null); }}>
      <DialogContent className="max-h-[88vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader><DialogTitle>{selected?.fim_path || selected?.sca_title || "Observation evidence"}</DialogTitle><DialogDescription>Evidence reported in this organization’s selected data source.</DialogDescription></DialogHeader>
        {detail.isLoading && <p>Loading evidence…</p>}{detail.error && <p role="alert" className="text-destructive">{detail.error.message}</p>}
        {facts && <dl className="grid gap-3 text-xs sm:grid-cols-2">{Object.entries(facts).filter(([, value]) => value !== "" && value != null && (!Array.isArray(value) || value.length > 0)).map(([key, value]) => <div key={key} className={key === "diff" || key === "remediation" || key === "description" ? "sm:col-span-2" : ""}><dt className="font-semibold capitalize">{pretty(key)}</dt><dd className="mt-1 whitespace-pre-wrap break-all text-muted-foreground">{Array.isArray(value) ? value.join(", ") : String(value)}</dd></div>)}</dl>}
        {current?.analysis?.source_truncated && <p className="text-xs text-amber-700">The retained source was truncated. Consult the Indexer for complete evidence.</p>}
        {current?.techniques?.length ? <p className="text-xs">Techniques: {current.techniques.map(item => `${item.code} ${item.name}`).join(", ")}</p> : null}
        {current && <details className="rounded border p-3 text-xs"><summary>Retained source JSON</summary><pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap break-all">{JSON.stringify(current.raw, null, 2)}</pre></details>}
      </DialogContent>
    </Dialog>
  </section>;
}
