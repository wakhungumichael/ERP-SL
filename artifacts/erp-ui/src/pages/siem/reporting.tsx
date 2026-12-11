import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CheckCircle2, ClipboardList, Download, FileBarChart2, FileText, Loader2, Save } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useAuth } from "@/context/use-auth";
import { useWorkspace, useWorkspaceTab } from "@/context/workspace-context";
import { ERPDataTable, type ERPTableColumn } from "@/components/erp/listing/data-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { securityLabel } from "@/lib/security-labels";
import { downloadDocumentPdf } from "@/lib/document-download";

const select = "h-9 rounded-md border bg-background px-2 text-sm";
const when = (value?: string | null) => value ? new Date(value).toLocaleString("en-KE", { timeZone: "Africa/Nairobi" }) : "Not available";
type Template = { key: string; title: string; audience: string; description: string };
type Section = { key: string; title: string; columns: string[]; rows: (string | number | null)[][]; included: number; total: number; link: string; explanation?: string };
type Payload = { title: string; template_title: string; organization: { name: string; code: string }; source: string;
  generated_at: string; prepared_by: string; period: { start: string; end: string; days: number }; summary: string[];
  metrics: { key: string; label: string; value: number; previous: number | null; change: number | null; scope: string }[];
  sections: Section[]; coverage: Record<string, string | number | null>; limitations: string[];
  trend: { date: string; observations: number }[] };
type Definition = { id: string; name: string; template: string; period_days: number; filters: Record<string, string>; shared: boolean; author: string };
type Run = { id: string; title: string; template: string; status: string; created_at: string; finished_at?: string; digest: string;
  author: string; payload?: Payload; reviews?: { id: string; decision: string; note: string; author_name: string; created_at: string }[]; message: string };
type Schedule = { id: string; report_name: string; cadence: string; timezone_name: string; hour: number; enabled: boolean;
  next_run_at: string; last_run_at?: string; status: string; message: string };
type Page<T> = { count: number; results: T[] };

export default function SiemReporting({ source, initialTemplate = 'executive', initialTab = 'builder' }: { source: string; initialTemplate?: string; initialTab?: 'builder' | 'history' | 'schedules' }) {
  const { token, user, role } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const workspace = useWorkspace();
  const client = useQueryClient();
  const { toast } = useToast();
  const scope = [token, user?.organization_id, user?.active_membership_id, user?.active_role_group_name, source];
  const scopeKey = JSON.stringify(scope);
  const currentScope = useRef(scopeKey);
  currentScope.current = scopeKey;
  const can = (permission: string) => role === "tenant_admin" || role === "superadmin" || (Array.isArray(user?.permissions) && user.permissions.includes(`SL_SIEM.${permission}`));
  const request = async <T,>(path: string, body?: unknown, method = "POST", signal?: AbortSignal): Promise<T> => {
    const response = await fetch(`/api/siem/reports/${path}${path.includes("?") ? "&" : "?"}source=${source}`, {
      method: body ? method : "GET", signal, headers: { Authorization: `Token ${token}`, "Content-Type": "application/json" },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const [tab, setTab] = useState<"builder" | "history" | "schedules">(initialTab);
  const [template, setTemplate] = useState(initialTemplate);
  const [name, setName] = useState("Management security briefing");
  const [days, setDays] = useState("7");
  const [agent, setAgent] = useState("");
  const [department, setDepartment] = useState("");
  const [group, setGroup] = useState("");
  const [shared, setShared] = useState(false);
  const [payload, setPayload] = useState<Payload | null>(null);
  const [selectedRun, setSelectedRun] = useState<Run | null>(null);
  const [sectionKey, setSectionKey] = useState("metrics");
  const [reviewNote, setReviewNote] = useState("");
  const [decision, setDecision] = useState("reviewed");
  const [reportId, setReportId] = useState("");
  const [cadence, setCadence] = useState("weekly");
  const [hour, setHour] = useState("8");
  const [weekday, setWeekday] = useState("0");
  const [monthday, setMonthday] = useState("1");
  const [zone, setZone] = useState("Africa/Nairobi");
  const [historyPage, setHistoryPage] = useState(1);
  const [exporting, setExporting] = useState("");
  useEffect(() => { setPayload(null); setSelectedRun(null); setReviewNote(""); setReportId(""); setHistoryPage(1);
    setAgent(""); setDepartment(""); setGroup(""); setShared(false); setTab(initialTab); setName(initialTemplate === 'incidents' ? 'Incident and investigation review' : initialTemplate === 'governance' ? 'Security assurance and control review' : 'Management security briefing'); setTemplate(initialTemplate); }, [...scope, initialTemplate, initialTab]);
  const catalog = useQuery({ queryKey: ["siem", "report-catalog", ...scope], enabled: Boolean(token && active),
    queryFn: ({ signal }) => request<{ templates: Template[] }>("catalog/", undefined, "GET", signal) });
  useEffect(() => { const first = catalog.data?.templates[0]; if (first && !catalog.data?.templates.some(item => item.key === template)) { setTemplate(first.key); setName(first.title); } }, [catalog.data, template]);
  const definitions = useQuery({ queryKey: ["siem", "report-definitions", ...scope], enabled: Boolean(token && active),
    queryFn: ({ signal }) => request<Page<Definition>>("definitions/?page_size=100", undefined, "GET", signal) });
  const history = useQuery({ queryKey: ["siem", "report-history", ...scope, historyPage], enabled: Boolean(token && active && tab === "history" && can("view_securityreportrun")),
    queryFn: ({ signal }) => request<Page<Run>>(`runs/?page_size=25&page=${historyPage}`, undefined, "GET", signal), refetchInterval: active && tab === "history" ? 30_000 : false });
  const schedules = useQuery({ queryKey: ["siem", "report-schedules", ...scope], enabled: Boolean(token && active && tab === "schedules" && can("view_securityreportschedule")),
    queryFn: ({ signal }) => request<Page<Schedule>>("schedules/?page_size=100", undefined, "GET", signal), refetchInterval: active && tab === "schedules" ? 30_000 : false });
  const configuration = { name, template, source, period_days: Number(days), filters: ["governance", "training"].includes(template) ? {} : { agent_id: agent.trim(), department: department.trim(), group: group.trim() }, shared };
  const mutation = useMutation({ mutationFn: async ({ kind, id }: { kind: string; id?: string }) => {
    if (kind === "preview") return { kind, data: await request<Payload>("preview/", configuration) };
    if (kind === "generate") return { kind, data: await request<Run>("runs/", id ? { report_id: id } : configuration) };
    if (kind === "save") return { kind, data: await request<Definition>("definitions/", configuration) };
    if (kind === "open") return { kind, data: await request<Run>(`runs/${id}/`) };
    if (kind === "review") return { kind, data: await request(`runs/${selectedRun?.id}/`, { decision, note: reviewNote }) };
    if (kind === "schedule") return { kind, data: await request("schedules/", { report_id: reportId, cadence, hour: Number(hour), weekday: Number(weekday), monthday: Number(monthday), timezone_name: zone }) };
    const row = schedules.data?.results.find(value => value.id === id);
    return { kind, data: await request(`schedules/${id}/`, { enabled: !row?.enabled }, "PATCH") };
  }, onMutate: () => ({ scopeKey: currentScope.current }), onSuccess: async ({ kind, data }, _variables, context) => {
    if (context?.scopeKey !== currentScope.current) return;
    if (kind === "preview") { setPayload(data as Payload); setSelectedRun(null); setSectionKey("metrics"); }
    else if (kind === "generate" || kind === "open") { const run = data as Run; setSelectedRun(run); setPayload(run.payload ?? null); setSectionKey("metrics"); setReviewNote(""); }
    else if (kind === "save") { setReportId((data as Definition).id); toast({ title: "Report definition saved" }); }
    else if (kind === "review") { setReviewNote(""); const run = await request<Run>(`runs/${selectedRun?.id}/`); if (context.scopeKey !== currentScope.current) return; setSelectedRun(run); toast({ title: "Review recorded" }); }
    else toast({ title: "Report schedule updated" });
    await client.invalidateQueries({ queryKey: ["siem", "report-history"] });
    await client.invalidateQueries({ queryKey: ["siem", "report-definitions"] });
    await client.invalidateQueries({ queryKey: ["siem", "report-schedules"] });
  }, onError: (error: Error) => toast({ title: "Reporting action needs attention", description: error.message, variant: "destructive" }) });
  const download = async (format: string) => {
    if (!selectedRun) return;
    setExporting(format);
    try {
      const response = await fetch(`/api/siem/reports/runs/${selectedRun.id}/?source=${source}&download=${format}&section=${sectionKey}`, { headers: { Authorization: `Token ${token}` } });
      if (!response.ok) throw await apiErrorFromResponse(response);
      const filename = `sl-siem-${selectedRun.template}-${selectedRun.id}.${format}`;
      if (format === "pdf") await downloadDocumentPdf(response, filename);
      else { const url = URL.createObjectURL(await response.blob()); const anchor = document.createElement("a"); anchor.href = url; anchor.download = filename; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
    } catch (error) { toast({ title: "Download failed", description: (error as Error).message, variant: "destructive" }); }
    finally { setExporting(""); }
  };
  const busy = mutation.isPending;
  const historyColumns: ERPTableColumn<Run>[] = [
    { key: "title", label: "Archived report", render: row => <button className="text-left font-medium text-blue-600" disabled={busy} onClick={() => mutation.mutate({ kind: "open", id: row.id })}>{row.title}</button> },
    { key: "author", label: "Prepared by", render: row => row.author },
    { key: "status", label: "Status", render: row => row.status },
    { key: "created", label: "Created (Nairobi)", render: row => when(row.created_at) },
    { key: "reference", label: "Snapshot reference", render: row => <span className="font-mono text-[11px]">{row.digest.slice(0, 12) || row.message}</span> },
  ];
  const scheduleColumns: ERPTableColumn<Schedule>[] = [
    { key: "name", label: "Saved report", render: row => row.report_name },
    { key: "cadence", label: "Cadence", render: row => `${row.cadence} at ${String(row.hour).padStart(2, "0")}:00 ${row.timezone_name}` },
    { key: "next", label: "Next run (Nairobi)", render: row => when(row.next_run_at) },
    { key: "status", label: "Status", render: row => <><span className="font-medium">{row.enabled ? row.status : "paused"}</span><p className="mt-1 text-xs text-muted-foreground">{row.message}</p></> },
    { key: "actions", label: "Action", render: row => can("change_securityreportschedule") ? <Button size="sm" variant="outline" disabled={busy} onClick={() => mutation.mutate({ kind: "toggle", id: row.id })}>{row.enabled ? "Pause" : "Resume"}</Button> : "View only" },
  ];
  return <div className="space-y-5">
    <section className="rounded-xl border bg-card p-5"><div className="flex flex-wrap items-start justify-between gap-4"><div><div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-blue-600"><FileBarChart2 className="h-4 w-4" />Security reporting</div><h2 className="text-xl font-semibold">Decisions backed by security evidence</h2><p className="mt-2 max-w-3xl text-sm text-muted-foreground">Prepare management briefings, SOC reviews and remediation plans from the active organization’s stored data. Archive a report to preserve its facts, share it within authorized roles and record a review.</p></div><span className={`rounded-full border px-3 py-1 text-xs font-medium ${source === "simulation" ? "border-amber-300 text-amber-700" : "border-blue-200 text-blue-700"}`}>{source === "simulation" ? "Synthetic training data" : "Imported Security data"}</span></div>
      <div className="mt-5 flex flex-wrap gap-2">{([['builder','Build report',FileText],['history','Report history',ClipboardList],['schedules','Schedules',CalendarClock]] as const).map(([key,title,Icon]) => <Button key={key} size="sm" variant={tab === key ? "default" : "outline"} onClick={() => setTab(key)}><Icon className="mr-2 h-4 w-4" />{title}</Button>)}</div></section>
    {(catalog.error || definitions.error || history.error || schedules.error) && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{(catalog.error || definitions.error || history.error || schedules.error)?.message}</p>}
    {tab === "builder" && <div className="grid gap-5 xl:grid-cols-[minmax(260px,0.8fr)_minmax(400px,1.7fr)]"><div className="space-y-2">{catalog.data?.templates.map(item => <button key={item.key} onClick={() => { setTemplate(item.key); setName(item.title); setPayload(null); setSelectedRun(null); }} className={`w-full rounded-xl border p-4 text-left transition-colors ${template === item.key ? "border-blue-500 bg-blue-500/5" : "bg-card hover:bg-muted/50"}`}><h3 className="text-sm font-semibold">{item.title}</h3><p className="mt-1 text-[11px] font-medium text-blue-600">{item.audience}</p><p className="mt-2 text-xs leading-relaxed text-muted-foreground">{item.description}</p></button>)}{catalog.data?.templates.length === 0 && <p className="text-sm text-muted-foreground">Your role needs the source permissions for a report template.</p>}</div>
      <div className="space-y-5"><section className="space-y-4 rounded-xl border bg-card p-5"><div className="flex items-center justify-between"><h3 className="font-semibold">Report scope</h3><span className="text-xs text-muted-foreground">Active organization only</span></div><label className="block text-xs font-medium">Report title<Input className="mt-1" value={name} maxLength={160} onChange={event => setName(event.target.value)} /></label><div className="grid gap-3 sm:grid-cols-2"><label className="text-xs font-medium">Rolling period<select className={`${select} mt-1 w-full`} value={days} onChange={event => setDays(event.target.value)}>{[1,7,14,30,90].map(value => <option key={value} value={value}>Last {value} day{value === 1 ? "" : "s"}</option>)}</select></label><label className="flex items-center gap-2 self-end pb-2 text-xs"><input type="checkbox" disabled={!can("share_securityreport")} checked={shared} onChange={event => setShared(event.target.checked)} />Share within permitted organization roles</label></div>
        {!["governance", "training"].includes(template) && <div className="grid gap-3 sm:grid-cols-3"><Input aria-label="Report agent ID" placeholder="Agent ID (optional)" value={agent} onChange={event => setAgent(event.target.value)} /><Input aria-label="Report department" placeholder="Department (exact)" value={department} onChange={event => setDepartment(event.target.value)} /><Input aria-label="Report endpoint group" placeholder="Endpoint group (exact)" value={group} onChange={event => setGroup(event.target.value)} /></div>}
        <p className="text-xs leading-relaxed text-muted-foreground">Activity metrics compare equal rolling periods. Current exposure, inventory, case workload and control reviews reflect stored state at generation. Coverage and freshness are included in every report.</p><div className="flex flex-wrap gap-2"><Button variant="outline" disabled={busy || !name.trim()} onClick={() => mutation.mutate({ kind: "preview" })}>{busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Preview</Button>{can("add_securityreportrun") && <Button disabled={busy || !name.trim()} onClick={() => mutation.mutate({ kind: "generate" })}><FileText className="mr-2 h-4 w-4" />Generate and archive</Button>}{can("add_securityreport") && <Button variant="outline" disabled={busy || !name.trim()} onClick={() => mutation.mutate({ kind: "save" })}><Save className="mr-2 h-4 w-4" />Save definition</Button>}</div></section>
        <section className="rounded-xl border bg-card p-5"><h3 className="mb-3 text-sm font-semibold">Saved definitions</h3><div className="space-y-2">{definitions.data?.results.map(item => <div key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-muted/40 p-3"><div><p className="text-sm font-medium">{item.name}</p><p className="text-xs text-muted-foreground">{item.period_days} days · {item.author} · {item.shared ? "Shared with permitted roles" : "Private"}</p></div><div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => { setTemplate(item.template); setName(item.name); setDays(String(item.period_days)); setAgent(item.filters.agent_id ?? ""); setDepartment(item.filters.department ?? ""); setGroup(item.filters.group ?? ""); setShared(item.shared); setReportId(item.id); setPayload(null); setSelectedRun(null); }}>Load</Button>{can("add_securityreportrun") && <Button size="sm" disabled={busy} onClick={() => mutation.mutate({ kind: "generate", id: item.id })}>Generate</Button>}</div></div>)}{!definitions.data?.results.length && <p className="text-xs text-muted-foreground">Save a definition to reuse its scope or schedule it.</p>}</div></section></div></div>}
    {tab === "history" && <section className="overflow-hidden rounded-xl border bg-card"><ERPDataTable rows={history.data?.results ?? []} columns={historyColumns} loading={history.isLoading} emptyState="No archived reports in this source and role scope." /><div className="flex items-center justify-between border-t p-3 text-xs"><span>{history.data?.count ?? 0} reports</span><div className="flex gap-2"><Button size="sm" variant="outline" disabled={historyPage === 1} onClick={() => setHistoryPage(value => value-1)}>Previous</Button><Button size="sm" variant="outline" disabled={historyPage*25 >= (history.data?.count ?? 0)} onClick={() => setHistoryPage(value => value+1)}>Next</Button></div></div></section>}
    {tab === "schedules" && <div className="space-y-4"><section className="space-y-4 rounded-xl border bg-card p-5"><h3 className="font-semibold">Recurring report snapshots</h3><p className="text-xs text-muted-foreground">Scheduled reports appear in report history. Each run rechecks its owner’s organization and source permissions. Missed runs are combined into the next available snapshot.</p>{can("add_securityreportschedule") && <><div className="grid gap-3 sm:grid-cols-3"><select aria-label="Scheduled report definition" className={select} value={reportId} onChange={event => setReportId(event.target.value)}><option value="">Choose an owned report definition</option>{definitions.data?.results.map(item => <option key={item.id} value={item.id}>{item.name} · {item.author}</option>)}</select><select aria-label="Report schedule cadence" className={select} value={cadence} onChange={event => setCadence(event.target.value)}>{["daily","weekly","monthly"].map(value => <option key={value}>{value}</option>)}</select><Input aria-label="Report schedule timezone" value={zone} onChange={event => setZone(event.target.value)} /></div><div className="flex flex-wrap items-end gap-3"><label className="text-xs">Hour (local)<Input className="mt-1 w-24" type="number" min={0} max={23} value={hour} onChange={event => setHour(event.target.value)} /></label>{cadence === "weekly" && <label className="text-xs">Weekday<select className={`${select} ml-2`} value={weekday} onChange={event => setWeekday(event.target.value)}>{["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"].map((value,index) => <option key={value} value={index}>{value}</option>)}</select></label>}{cadence === "monthly" && <label className="text-xs">Day of month<Input className="mt-1 w-24" type="number" min={1} max={28} value={monthday} onChange={event => setMonthday(event.target.value)} /></label>}<Button disabled={busy || !reportId} onClick={() => mutation.mutate({ kind: "schedule" })}>Create schedule</Button></div></>}</section><section className="overflow-hidden rounded-xl border bg-card"><ERPDataTable rows={schedules.data?.results ?? []} columns={scheduleColumns} loading={schedules.isLoading} emptyState="No report schedules for this source." /></section></div>}
    {payload && <section className="space-y-5 rounded-xl border bg-card p-5"><div className="flex flex-wrap items-start justify-between gap-3"><div><span className="text-[11px] uppercase tracking-wider text-blue-600">{selectedRun ? "Archived report snapshot" : "Preview · not archived"}</span><h2 className="mt-1 text-xl font-semibold">{securityLabel(payload.title)}</h2><p className="mt-2 text-xs text-muted-foreground">{payload.organization.name} · {when(payload.period.start)} – {when(payload.period.end)} EAT</p></div>{selectedRun?.status === "ready" && can("export_securityreport") && <div className="flex flex-wrap gap-2">{["pdf","xlsx","csv"].map(format => <Button size="sm" key={format} variant="outline" disabled={Boolean(exporting)} onClick={() => download(format)}><Download className="mr-2 h-4 w-4" />{exporting === format ? "Preparing…" : format === "xlsx" ? "Excel" : format.toUpperCase()}</Button>)}</div>}</div>
      <div className="space-y-2 rounded-lg bg-blue-500/5 p-4">{payload.summary.map((text,index) => <p key={index} className="text-sm leading-relaxed">{securityLabel(text)}</p>)}</div><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{payload.metrics.map(item => <div key={item.key} className="rounded-lg border p-3"><p className="text-xs text-muted-foreground">{item.label}</p><p className="mt-1 text-2xl font-semibold tabular-nums">{item.value.toLocaleString()}</p><p className="mt-2 text-[11px] text-muted-foreground">{item.previous === null ? item.scope : `Previous ${item.previous.toLocaleString()} · change ${(item.change ?? 0) > 0 ? "+" : ""}${item.change?.toLocaleString()}`}</p></div>)}</div>
      <div className="rounded-lg border bg-muted/30 p-4"><h3 className="mb-3 text-sm font-semibold">Collection confidence</h3><div className="grid gap-x-6 gap-y-3 text-xs sm:grid-cols-2 xl:grid-cols-3">{Object.entries(payload.coverage).map(([key,value]) => <div key={key}><p className="text-muted-foreground">{key.replaceAll("_", " ")}</p><p className="mt-1 font-medium">{value === null || value === "" ? "Not available" : key.endsWith("_at") || key.includes("snapshot") || key.includes("checkpoint") || key === "last_alert_import" ? when(String(value)) : String(value)}</p></div>)}</div></div>
      {payload.trend.length > 0 && <div className="h-56 rounded-lg border p-4"><ResponsiveContainer width="100%" height="100%"><AreaChart data={payload.trend}><CartesianGrid strokeDasharray="3 3" opacity={0.2} /><XAxis dataKey="date" tick={{fontSize:10}} /><YAxis tick={{fontSize:10}} /><Tooltip /><Area dataKey="observations" stroke="#2864b4" fill="#2864b4" fillOpacity={0.12} /></AreaChart></ResponsiveContainer></div>}
      <div className="flex flex-wrap items-center gap-3"><label className="text-xs font-medium">Report section<select className={`${select} ml-2`} value={sectionKey} onChange={event => setSectionKey(event.target.value)}><option value="metrics">Key measures</option>{payload.sections.map(item => <option key={item.key} value={item.key}>{item.title}</option>)}</select></label><p className="text-xs text-muted-foreground">CSV downloads the selected section. Excel and PDF include the archived report.</p></div>
      {sectionKey !== "metrics" && (() => { const section = payload.sections.find(item => item.key === sectionKey); if (!section) return null; const rows = section.rows.map((row,index) => ({ id: String(index), cells: row })); const columns: ERPTableColumn<(typeof rows)[number]>[] = section.columns.map((title,index) => ({ key: String(index), label: title, render: row => String(row.cells[index] ?? "—") })); return <div className="overflow-hidden rounded-lg border"><div className="flex justify-between gap-3 border-b p-3 text-xs"><span>{section.included} of {section.total.toLocaleString()} rows · {section.explanation}</span>{section.link && <button className="text-blue-600" onClick={() => workspace?.open(section.link)}>Open live register →</button>}</div><ERPDataTable rows={rows} columns={columns} emptyState="No matching rows in this snapshot." /></div>; })()}
      <details className="rounded-lg border p-4 text-xs"><summary className="cursor-pointer font-semibold">Scope and evidence limitations</summary><ul className="mt-3 list-disc space-y-2 pl-4 text-muted-foreground">{payload.limitations.map((text,index) => <li key={index}>{securityLabel(text)}</li>)}</ul>{selectedRun?.digest && <p className="mt-3 break-all font-mono">Snapshot SHA256: {selectedRun.digest}</p>}</details>
      {selectedRun && <div className="space-y-3 border-t pt-4"><h3 className="flex items-center gap-2 text-sm font-semibold"><CheckCircle2 className="h-4 w-4" />Report review history</h3>{selectedRun.reviews?.map(review => <div key={review.id} className="rounded-lg bg-muted/40 p-3 text-xs"><p className="font-medium">{review.author_name} · {review.decision.replaceAll("_", " ")} · {when(review.created_at)}</p><p className="mt-2 whitespace-pre-wrap">{review.note}</p></div>)}{!selectedRun.reviews?.length && <p className="text-xs text-muted-foreground">No review decision recorded.</p>}{can("add_securityreportreview") && <div className="space-y-3"><select aria-label="Report review decision" className={select} value={decision} onChange={event => setDecision(event.target.value)}><option value="reviewed">Reviewed</option><option value="changes_requested">Changes requested</option></select><textarea aria-label="Report review note" className="min-h-24 w-full rounded-md border bg-background p-3 text-sm" maxLength={4000} placeholder="Record the review decision and required follow-up…" value={reviewNote} onChange={event => setReviewNote(event.target.value)} /><Button size="sm" disabled={busy || !reviewNote.trim()} onClick={() => mutation.mutate({ kind: "review" })}>Record review</Button></div>}</div>}
    </section>}
  </div>;
}
