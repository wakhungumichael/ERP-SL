import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, ShieldCheck } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { ERPDataTable, type ERPTableColumn } from "@/components/erp/listing/data-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";
import { apiErrorFromResponse } from "@/lib/api-errors";

type Control = { id: string; code: string; title: string; framework: string; status: string; owner: number | null;
  owner_name: string; review_due: string | null; evidence: string; updated_at: string;
  notes: { id: string; text: string; author_name: string; created_at: string; from_status: string; to_status: string }[] };
const empty = { code: "", title: "", framework: "Organization security baseline", status: "not_assessed", owner: "", review_due: "", evidence: "", note: "" };
const statuses = ["not_assessed", "in_progress", "effective", "gap", "not_applicable"];
const select = "h-9 w-full rounded-md border bg-background px-2 text-sm";

export default function SiemGovernance({ source }: { source: string }) {
  const { token, user, role } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const scope = [token, user?.organization_id, user?.active_membership_id, user?.active_role_group_name, source];
  const scopeKey = JSON.stringify(scope), currentScope = useRef(scopeKey);
  currentScope.current = scopeKey;
  const client = useQueryClient();
  const { toast } = useToast();
  const can = (permission: string) => role === "tenant_admin" || role === "superadmin" || (Array.isArray(user?.permissions) && user.permissions.includes(`SL_SIEM.${permission}`));
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [opened, setOpened] = useState(false);
  const [selected, setSelected] = useState<Control | null>(null);
  const [form, setForm] = useState(empty);
  useEffect(() => { const timer = setTimeout(() => { setQuery(search); setPage(1); }, 300); return () => clearTimeout(timer); }, [search]);
  useEffect(() => { setOpened(false); setSelected(null); setForm({ ...empty, framework: `${String(user?.organization_name ?? "Organization")} security baseline` }); setPage(1); setSearch(""); setQuery(""); }, [...scope]);
  const request = async <T,>(path: string, body?: unknown, method = "POST", signal?: AbortSignal): Promise<T> => {
    const response = await fetch(`/api/siem/governance/${path}${path.includes("?") ? "&" : "?"}source=${source}`, {
      signal, method: body ? method : "GET", headers: { Authorization: `Token ${token}`, "Content-Type": "application/json" },
      ...(body ? { body: JSON.stringify(body) } : {}) });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const controls = useQuery({ queryKey: ["siem", "controls", ...scope, query, page], enabled: Boolean(token && active),
    queryFn: ({ signal }) => request<{ count: number; results: Control[] }>(`controls/?search=${encodeURIComponent(query)}&page=${page}`, undefined, "GET", signal) });
  const members = useQuery({ queryKey: ["siem", "control-members", ...scope], enabled: Boolean(token && active && (can("add_securitycontrol") || can("change_securitycontrol"))),
    queryFn: ({ signal }) => request<{ results: { user_id: number; user__username: string }[] }>("members/", undefined, "GET", signal) });
  const save = useMutation({ mutationFn: () => request<Control>(selected ? `controls/${selected.id}/` : "controls/", {
    ...form, owner: form.owner ? Number(form.owner) : null, review_due: form.review_due || null,
  }, selected ? "PATCH" : "POST"), onMutate: () => ({ scopeKey: currentScope.current }), onSuccess: async (_data, _variables, context) => {
    if (context?.scopeKey !== currentScope.current) return;
    setOpened(false); setSelected(null); await client.invalidateQueries({ queryKey: ["siem", "controls"] });
    toast({ title: "Control review saved", description: "The review decision and evidence are recorded in the organization audit trail." });
  }, onError: (error: Error) => toast({ title: "Control review needs attention", description: error.message, variant: "destructive" }) });
  const open = (control: Control | null) => { setSelected(control); setForm(control ? { code: control.code, title: control.title,
    framework: control.framework, status: control.status, owner: control.owner ? String(control.owner) : "",
    review_due: control.review_due ?? "", evidence: control.evidence, note: "" } : { ...empty, framework: `${String(user?.organization_name ?? "Organization")} security baseline` }); setOpened(true); };
  const columns: ERPTableColumn<Control>[] = [
    { key: "code", label: "Control", render: row => <button className="font-semibold text-blue-600" onClick={() => open(row)}>{row.code}</button> },
    { key: "title", label: "Review area", render: row => <><p className="font-medium">{row.title}</p><p className="mt-1 text-xs text-muted-foreground">{row.framework}</p></> },
    { key: "status", label: "Recorded status", render: row => <span className={`rounded border px-2 py-1 text-xs ${row.status === "gap" ? "border-red-200 text-red-700" : row.status === "effective" ? "border-emerald-200 text-emerald-700" : "text-muted-foreground"}`}>{row.status.replaceAll("_", " ")}</span> },
    { key: "owner", label: "Owner", render: row => row.owner_name },
    { key: "review", label: "Review due", render: row => row.review_due || "Not set" },
    { key: "updated", label: "Updated", render: row => new Date(row.updated_at).toLocaleDateString("en-KE", { timeZone: "Africa/Nairobi" }) },
  ];
  const editable = selected ? can("change_securitycontrol") : can("add_securitycontrol");
  return <div className="space-y-4"><section className="rounded-xl border bg-card p-5"><div className="flex flex-wrap justify-between gap-3"><div><div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-blue-600"><ShieldCheck className="h-4 w-4" />Control assurance</div><h2 className="text-xl font-semibold">Document ownership, evidence and review decisions</h2><p className="mt-2 max-w-3xl text-sm text-muted-foreground">Maintain your organization’s control register and use the assurance report for management review. Statuses are documented human assessments; monitoring observations alone do not establish compliance.</p></div>{can("add_securitycontrol") && <Button size="sm" onClick={() => open(null)}><Plus className="mr-2 h-4 w-4" />Add control</Button>}</div></section>
    <div className="relative max-w-md"><Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" /><Input className="pl-9" aria-label="Search control register" placeholder="Search control, title or framework…" value={search} onChange={event => setSearch(event.target.value)} /></div>
    {controls.error && <p role="alert" className="text-sm text-destructive">{controls.error.message}</p>}<section className="overflow-hidden rounded-xl border bg-card"><ERPDataTable rows={controls.data?.results ?? []} columns={columns} loading={controls.isLoading} emptyState="No control reviews are documented in this source. Add an organization control and record its evidence." /><div className="flex justify-between border-t p-3 text-xs"><span>{controls.data?.count ?? 0} controls</span><div className="flex gap-2"><Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(value => value-1)}>Previous</Button><Button size="sm" variant="outline" disabled={page*25 >= (controls.data?.count ?? 0)} onClick={() => setPage(value => value+1)}>Next</Button></div></div></section>
    <Dialog open={opened} onOpenChange={setOpened}><DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto"><DialogHeader><DialogTitle>{selected ? `${selected.code} · Control review` : "Add organization control"}</DialogTitle><DialogDescription>Record the accountable owner, review evidence and next review date.</DialogDescription></DialogHeader><div className="space-y-4"><div className="grid gap-3 sm:grid-cols-2"><label className="text-xs">Control code<Input className="mt-1" disabled={!editable || Boolean(selected)} value={form.code} maxLength={60} onChange={event => setForm(value => ({ ...value, code: event.target.value }))} /></label><label className="text-xs">Review area<Input className="mt-1" disabled={!editable} value={form.title} maxLength={200} onChange={event => setForm(value => ({ ...value, title: event.target.value }))} /></label></div><label className="block text-xs">Framework or internal baseline<Input className="mt-1" disabled={!editable} value={form.framework} maxLength={100} onChange={event => setForm(value => ({ ...value, framework: event.target.value }))} /></label><div className="grid gap-3 sm:grid-cols-3"><label className="text-xs">Recorded status<select className={`${select} mt-1`} disabled={!editable} value={form.status} onChange={event => setForm(value => ({ ...value, status: event.target.value }))}>{statuses.map(value => <option key={value} value={value}>{value.replaceAll("_", " ")}</option>)}</select></label><label className="text-xs">Owner<select className={`${select} mt-1`} disabled={!editable} value={form.owner} onChange={event => setForm(value => ({ ...value, owner: event.target.value }))}><option value="">Unassigned</option>{members.data?.results.map(member => <option key={member.user_id} value={member.user_id}>{member.user__username}</option>)}</select></label><label className="text-xs">Review due<Input className="mt-1" disabled={!editable} type="date" value={form.review_due} onChange={event => setForm(value => ({ ...value, review_due: event.target.value }))} /></label></div><label className="block text-xs">Evidence and references<textarea className="mt-1 min-h-28 w-full rounded-md border bg-background p-3 text-sm" disabled={!editable} maxLength={8000} value={form.evidence} onChange={event => setForm(value => ({ ...value, evidence: event.target.value }))} /></label>{editable && <><label className="block text-xs">Review note<textarea className="mt-1 min-h-24 w-full rounded-md border bg-background p-3 text-sm" maxLength={4000} value={form.note} onChange={event => setForm(value => ({ ...value, note: event.target.value }))} /></label><Button disabled={save.isPending || !form.code.trim() || !form.title.trim() || !form.note.trim()} onClick={() => save.mutate()}>Save reviewed state</Button></>}
      {selected && <div className="space-y-3 border-t pt-4"><h3 className="text-sm font-semibold">Review history</h3>{selected.notes.map(note => <div key={note.id} className="rounded-lg bg-muted/40 p-3 text-xs"><p className="font-medium">{note.author_name} · {new Date(note.created_at).toLocaleString("en-KE", { timeZone: "Africa/Nairobi" })}</p><p className="mt-2 whitespace-pre-wrap">{note.text}</p><p className="mt-2 text-muted-foreground">{note.from_status || "new record"} → {note.to_status}</p></div>)}</div>}</div></DialogContent></Dialog>
  </div>;
}
