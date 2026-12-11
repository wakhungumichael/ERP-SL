import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, RefreshCw, Search } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspace, useWorkspaceTab } from "@/context/workspace-context";
import { ERPDataTable, type ERPTableColumn } from "@/components/erp/listing/data-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { useToast } from "@/hooks/use-toast";
import SiemAnalysisPanel from "./analysis";

type Policy = { id: string; hostname: string; agent_id: string; name: string; policy_id: string; passed: number; failed: number;
  invalid: number; total_checks: number; score: number | null; end_scan: string; synced_at: string };
type Check = { id: string; check_id: string; title: string; result: string; description: string; rationale: string;
  remediation: string; reason: string; references: string; compliance: {key: string; value: string}[] };
const when = (value?: string | null) => value ? new Date(value).toLocaleString("en-KE", { timeZone: "Africa/Nairobi" }) : "Not collected";

export default function ScaWorkspace({ source }: { source: string }) {
  const { token, user, role } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const workspace = useWorkspace();
  const can = (permission: string) => role === "tenant_admin" || role === "superadmin" || (Array.isArray(user?.permissions) && user.permissions.includes(`SL_SIEM.${permission}`));
  const [tab, setTab] = useState("policies");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [agent, setAgent] = useState("");
  const [page, setPage] = useState(1);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [result, setResult] = useState("failed");
  const [checkPage, setCheckPage] = useState(1);
  const [selectedCheck, setSelectedCheck] = useState<Check | null>(null);
  const { toast } = useToast(), client = useQueryClient();
  const scope = [token, user?.organization_id, user?.active_membership_id, user?.active_role_group_name, source];
  const scopeKey = JSON.stringify(scope), currentScope = useRef(scopeKey);
  currentScope.current = scopeKey;
  useEffect(() => { setPolicy(null); setSelectedCheck(null); setPage(1); setCheckPage(1); setSearch(""); setQuery(""); setAgent(""); setTab(can("view_scapolicy") ? "policies" : "alerts"); }, [...scope]);
  useEffect(() => { const timer = setTimeout(() => { setQuery(search); setPage(1); }, 300); return () => clearTimeout(timer); }, [search]);
  const request = async <T,>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> => {
    const response = await fetch(`/api/siem/${path}${path.includes("?") ? "&" : "?"}source=${source}`, {
      method: body ? "POST" : "GET", signal, headers: {Authorization: `Token ${token}`, "Content-Type": "application/json"},
      ...(body ? {body: JSON.stringify(body)} : {}) });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const policies = useQuery({ queryKey: ["siem", "sca-policies", ...scope, query, page], enabled: Boolean(token && active && tab === "policies" && can("view_scapolicy")),
    queryFn: ({signal}) => request<{count: number; results: Policy[]; collection: {enabled: boolean; endpoints_collected: number; latest_snapshot: string | null; failed_endpoints: number; explanation: string}}>(`sca/policies/?search=${encodeURIComponent(query)}&page=${page}`, undefined, signal), refetchInterval: active && tab === "policies" ? 30_000 : false });
  const checks = useQuery({ queryKey: ["siem", "sca-checks", ...scope, policy?.id, result, checkPage], enabled: Boolean(token && active && policy && tab === "policies"),
    queryFn: ({signal}) => request<{count: number; results: Check[]; policy: Policy}>(`sca/policies/${policy?.id}/checks/?result=${result}&page=${checkPage}`, undefined, signal), retry: false });
  const collection = useMutation({ mutationFn: (operation: string) => request<{message?: string}>("connection/sca/", operation === "sync" ? {operation, agent_id: agent.trim(), confirm_sync: true} : {operation: "configure", enabled: !policies.data?.collection.enabled}),
    onMutate: () => ({scopeKey: currentScope.current}), onSuccess: async (data, _op, context) => { if (context?.scopeKey !== currentScope.current) return; await client.invalidateQueries({queryKey:["siem","sca-policies"]}); setPolicy(null); toast({title:"SCA collection updated",description:data.message}); },
    onError: (error: Error) => toast({title:"SCA collection needs attention",description:error.message,variant:"destructive"}) });
  const columns: ERPTableColumn<Policy>[] = [
    {key:"endpoint",label:"Endpoint",render:row=><div className="font-medium">{row.hostname}<p className="font-mono text-xs text-muted-foreground">{row.agent_id}</p></div>},
    {key:"policy",label:"Source policy",render:row=><button className="text-left font-medium text-blue-600" onClick={()=>{setPolicy(row);setCheckPage(1);setSelectedCheck(null);}}>{row.name}<p className="font-mono text-xs text-muted-foreground">{row.policy_id}</p></button>},
    {key:"results",label:"Passed / failed / N/A",render:row=><span><span className="text-emerald-700">{row.passed}</span> / <span className="font-semibold text-red-600">{row.failed}</span> / {row.invalid}</span>},
    {key:"score",label:"Source policy score",render:row=>row.score === null ? "Not reported" : `${row.score}%`},
    {key:"scan",label:"Source scan completed",render:row=>when(row.end_scan)},
    {key:"synced",label:"ERP collected",render:row=>when(row.synced_at)},
  ];
  const checkColumns: ERPTableColumn<Check>[] = [
    {key:"id",label:"Check",render:row=>row.check_id}, {key:"title",label:"Assessment",render:row=><button className="max-w-xl text-left font-medium text-blue-600" onClick={()=>setSelectedCheck(row)}>{row.title}</button>},
    {key:"result",label:"Source result",render:row=><span className={row.result === "failed" ? "text-red-600" : "text-muted-foreground"}>{row.result.replaceAll("_"," ")}</span>},
  ];
  const pagination = (total: number, value: number, update: (page:number)=>void) => <div className="flex items-center justify-between border-t p-3 text-xs"><span>{total.toLocaleString()} records</span><div className="flex gap-2"><Button size="sm" variant="outline" disabled={value===1} onClick={()=>update(value-1)}>Previous</Button><Button size="sm" variant="outline" disabled={value*25>=total} onClick={()=>update(value+1)}>Next</Button></div></div>;
  return <div className="space-y-4"><div className="flex gap-2">{can("view_scapolicy") && <Button size="sm" variant={tab==="policies"?"default":"outline"} onClick={()=>setTab("policies")}>Current policy snapshots</Button>}{can("view_securityevent") && <Button size="sm" variant={tab==="alerts"?"default":"outline"} onClick={()=>setTab("alerts")}>Assessment alert history</Button>}</div>
    {tab === "alerts" ? <SiemAnalysisPanel kind="sca" source={source}/> : <><section className="rounded-xl border bg-card p-5"><div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-blue-600"><CheckCircle2 className="h-4 w-4"/>Configuration assessment</div><h2 className="text-xl font-semibold">Review complete policy results and failed checks</h2><p className="mt-2 max-w-4xl text-sm text-muted-foreground">{policies.data?.collection.explanation || "Current source policy results are stored separately from assessment alerts. A policy score describes that source assessment and does not certify organization-wide compliance."}</p><div className="mt-4 flex flex-wrap gap-6 text-xs"><span>Collection: <b>{policies.data?.collection.enabled ? "Enabled" : "Disabled"}</b></span><span>Endpoints collected: <b>{policies.data?.collection.endpoints_collected ?? 0}</b></span><span>Latest snapshot: <b>{when(policies.data?.collection.latest_snapshot)}</b></span><span>Failed refreshes: <b>{policies.data?.collection.failed_endpoints ?? 0}</b></span></div>
      {source === "wazuh" && <div className="mt-4 flex flex-wrap gap-2">{can("configure_wazuh") && <Button size="sm" variant="outline" disabled={collection.isPending} onClick={()=>collection.mutate("configure")}>{policies.data?.collection.enabled ? "Pause snapshots" : "Enable snapshots"}</Button>}{can("sync_wazuh") && <><Input className="w-44" aria-label="SCA agent ID" placeholder="Agent ID (or next due)" value={agent} onChange={event=>setAgent(event.target.value)}/><Button size="sm" disabled={collection.isPending || !policies.data?.collection.enabled} onClick={()=>collection.mutate("sync")}><RefreshCw className="mr-2 h-4 w-4"/>Collect read-only snapshot</Button></>}<Button size="sm" variant="outline" onClick={()=>workspace?.open("/siem/reports")}>Assessment report</Button></div>}
      {!policies.data?.collection.enabled && source === "wazuh" && <p className="mt-3 text-xs text-muted-foreground">The Manager service account needs the separate sca:read scope. Collection reads existing completed scans and does not start scans or execute commands.</p>}</section>
      <div className="relative max-w-md"><Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground"/><Input className="pl-9" aria-label="Search SCA policies" placeholder="Search endpoint, policy or benchmark" value={search} onChange={event=>setSearch(event.target.value)}/></div>
      {(policies.error || checks.error) && <p role="alert" className="text-sm text-destructive">{(policies.error || checks.error)?.message}</p>}
      <section className="overflow-hidden rounded-xl border bg-card"><ERPDataTable rows={policies.data?.results ?? []} columns={columns} loading={policies.isLoading} emptyState="No complete SCA snapshots have been collected in this source."/>{pagination(policies.data?.count ?? 0,page,setPage)}</section>
      {policy && <section className="space-y-3 rounded-xl border bg-card p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold">{policy.hostname} · {policy.name}</h3><select aria-label="Filter SCA checks" className="h-9 rounded-md border bg-background px-2 text-sm" value={result} onChange={event=>{setResult(event.target.value);setCheckPage(1);setSelectedCheck(null);}}><option value="">All checks</option><option value="failed">Failed</option><option value="passed">Passed</option><option value="not_applicable">Not applicable</option></select></div><ERPDataTable rows={checks.data?.results ?? []} columns={checkColumns} loading={checks.isLoading} emptyState="No checks match this result. If the policy was refreshed, reopen it from the policy register."/>{pagination(checks.data?.count ?? 0,checkPage,setCheckPage)}
        {selectedCheck && <div className="space-y-3 rounded-lg bg-muted/40 p-4 text-sm"><h4 className="font-semibold">{selectedCheck.check_id} · {selectedCheck.title}</h4>{([['Description',selectedCheck.description],['Rationale',selectedCheck.rationale],['Source remediation guidance',selectedCheck.remediation],['Reported reason',selectedCheck.reason],['References',selectedCheck.references]] as const).map(([title,value])=>value && <div key={title}><p className="text-xs font-semibold uppercase text-muted-foreground">{title}</p><p className="mt-1 whitespace-pre-wrap break-words">{value}</p></div>)}<p className="text-xs text-muted-foreground">Source guidance is evidence for your approved change process. The ERP does not execute these instructions.</p></div>}
      </section>}</>}
  </div>;
}
