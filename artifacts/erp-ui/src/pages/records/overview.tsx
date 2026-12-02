import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { RefreshCw } from "lucide-react";
import { ERPDataTable } from "@/components/erp/listing/data-table";
import { ERPListingScope, useListingScope } from "@/components/erp/listing/listing-scope";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DropdownMenu, DropdownMenuContent, DropdownMenuCheckboxItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { QuickInspector } from "./explorer";
import { useDebounced } from "./experience";
import { type RecordDocument, RecordStatus, date, useRecords } from "./shared";
import WorkspaceHome from "./workspace-home";

type QueueDocument = RecordDocument & { active_hold_summary?: { reason: string; count: number } | null };
type HistoryEvent = { id: number; document_id: number; reference: string; title: string; action: string; created_at: string };
type Page<T> = { count: number; results: T[] };
const queues = ["due", "pending", "holds", "history"];

export default function RecordsOverview({ governance = false }: { governance?: boolean }) {
  return governance ? <ERPListingScope><RecordsGovernance /></ERPListingScope> : <WorkspaceHome />;
}

function GovernanceToolbar({ search, onSearch, refresh }: { search: string; onSearch: (value: string) => void; refresh: () => void }) {
  const scope = useListingScope();
  const id = useId();
  useLayoutEffect(() => { scope?.toolbar(id, true); return () => scope?.toolbar(id, false); }, [id, scope?.toolbar]);
  const table = scope?.primary;
  return <div className="records-repository-toolbar" role="toolbar" aria-label="Disposition and holds controls">
    <div className="records-repository-search"><Input aria-label="Search work queue" placeholder="Search reference or title…" value={search} onChange={(e) => onSearch(e.target.value)} /></div>
    <DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline" aria-label="Choose displayed columns">Columns</Button></DropdownMenuTrigger><DropdownMenuContent align="start">{table?.columns.map((label, index) => label && label !== "Actions" ? <DropdownMenuCheckboxItem key={index} checked={!table.hiddenColumns.includes(index)} disabled={!table.hiddenColumns.includes(index) && table.columns.filter((name, i) => name && name !== "Actions" && !table.hiddenColumns.includes(i)).length === 1} onSelect={(event) => event.preventDefault()} onCheckedChange={() => table.toggleColumn(index)}>{label}</DropdownMenuCheckboxItem> : null)}</DropdownMenuContent></DropdownMenu>
    <Button variant="outline" onClick={refresh} aria-label="Refresh queue"><RefreshCw size={16} aria-hidden="true" /> Refresh</Button>
  </div>;
}

function RecordsGovernance() {
  const active = useWorkspaceTab()?.active !== false;
  const { user } = useAuth();
  const routeSearch = useSearch();
  const [location, navigate] = useLocation();
  const initial = new URLSearchParams(routeSearch);
  const [tab, setTab] = useState(queues.includes(initial.get("queue") || "") ? initial.get("queue")! : "due");
  const [page, setPage] = useState(Math.max(1, Number(initial.get("page")) || 1));
  const [pageSize, setPageSize] = useState(Number(initial.get("page_size")) || 25);
  const [search, setSearch] = useState(initial.get("q") || "");
  const [ordering, setOrdering] = useState(initial.get("ordering") || "-created_at");
  const [inspect, setInspect] = useState<number | null>(null);
  const q = useDebounced(search);
  const destination = `/records/governance?${new URLSearchParams({ queue: tab, page: String(page), page_size: String(pageSize), ordering, q: search })}`;
  const seenSearch = useRef(routeSearch);
  const pendingSearch = useRef<string | null>(null);
  useEffect(() => {
    if (!active) return;
    if (routeSearch !== seenSearch.current) {
      seenSearch.current = routeSearch;
      if (routeSearch !== pendingSearch.current) {
        const incoming = new URLSearchParams(routeSearch);
        setTab(queues.includes(incoming.get("queue") || "") ? incoming.get("queue")! : "due");
        setPage(Math.max(1, Number(incoming.get("page")) || 1));
        setSearch(incoming.get("q") || "");
        setPageSize(Number(incoming.get("page_size")) || 25);
        setOrdering(incoming.get("ordering") || "-created_at");
        pendingSearch.current = null;
        return;
      }
      pendingSearch.current = null;
    }
    if (`${location}?${routeSearch}` !== destination) {
      pendingSearch.current = destination.split("?")[1];
      navigate(destination, { replace: true });
    }
  }, [active, destination, navigate, location, routeSearch]);
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize), ...(q ? { q } : {}) });
  const documents = useRecords<Page<QueueDocument>>(`documents/?${params}&governance=${tab}&ordering=${encodeURIComponent(ordering)}`, tab !== "history");
  const history = useRecords<Page<HistoryEvent>>(`governance/history/?${params}`, tab === "history");
  const result = tab === "history" ? history : documents;
  const documentPath = (id: number) => `/records/${id}?return=${encodeURIComponent(destination)}`;
  const columns = [
    { key: "reference", label: "Reference", sortKey: "reference", render: (d: QueueDocument) => <Link className="records-repository-reference hover:underline" href={documentPath(d.id)}>{d.reference}</Link> },
    { key: "document", label: tab === "holds" ? "Title" : "Document", sortKey: "title", render: (d: QueueDocument) => <Link className="font-medium hover:underline" href={documentPath(d.id)}>{d.title}</Link> },
    ...(tab === "holds" ? [
      { key: "reason", label: "Hold reason", render: (d: QueueDocument) => <span className="records-governance-reason">{d.active_hold_summary?.reason || "Not recorded"}{(d.active_hold_summary?.count || 0) > 1 && <small> +{d.active_hold_summary!.count - 1} more</small>}</span> },
      { key: "status", label: "Status", render: () => <span className="records-governance-active">Active</span> },
    ] : [
      { key: "classification", label: "Classification", render: (d: QueueDocument) => d.classification_code || d.data_class_name || "Not set" },
      { key: "due", label: "Due", sortKey: "retention_due", render: (d: QueueDocument) => date(d.retention_due) },
      { key: "status", label: "Status", sortKey: "record_status", render: (d: QueueDocument) => <div className="flex flex-wrap gap-1"><RecordStatus value={d.record_status} />{d.legal_hold && <RecordStatus value="legal_hold" />}</div> },
    ]),
  ];
  return <div className={`records-workspace records-repository records-governance ${tab === "history" ? "records-governance-history" : ""} min-w-0 space-y-4`}>
    <ERPWorkspacePage title="Disposition & holds" primaryAction={<Button asChild variant="outline"><Link href="/records">Open repository</Link></Button>}>
      <details className="rounded-md border px-3 py-2 text-sm"><summary className="cursor-pointer font-medium">How retention, holds and disposition work</summary><div className="mt-2 space-y-1 text-muted-foreground"><p><strong>Retention due:</strong> Review records when their retention period expires; this is not automatic deletion.</p><p><strong>Archive:</strong> Keep an official record in the repository. Archiving does not transfer it to an external archive.</p><p><strong>Legal hold:</strong> Preserve a record while the hold is active; disposition is blocked until all holds are released.</p><p><strong>Disposition:</strong> An eligible request requires approval by a different authorized officer. Approval blocks retrieval but does not physically destroy stored files.</p></div></details>
      <Tabs value={tab} onValueChange={(value) => { setTab(value); setPage(1); }} className="records-repository-tabs">
        <TabsList aria-label="Disposition and holds views"><TabsTrigger value="due">Retention due</TabsTrigger><TabsTrigger value="pending">Awaiting second officer</TabsTrigger><TabsTrigger value="holds">Active legal holds</TabsTrigger><TabsTrigger value="history">Archive & disposition history</TabsTrigger></TabsList>
      </Tabs>
      <div className="records-repository-workbench">
        <GovernanceToolbar search={search} onSearch={(value) => { setSearch(value); setPage(1); }} refresh={() => { void result.refetch(); }} />
        {result.isError && <div role="alert" className="flex flex-wrap items-center gap-3 p-4 text-sm">{result.error.message}<Button variant="outline" onClick={() => result.refetch()}>Retry queue</Button></div>}
        {tab === "history" ? <ERPDataTable server bounded label="Archive and disposition history" rows={history.data?.results || []} loading={history.isLoading} preferenceKey={`records-governance-history:${user?.id}:${user?.organization_id}`} columns={[
          { key: "reference", label: "Reference", render: (e: HistoryEvent) => <Link className="records-repository-reference hover:underline" href={`${documentPath(e.document_id)}&tab=history`}>{e.reference}</Link> },
          { key: "title", label: "Title", render: (e: HistoryEvent) => <Link className="font-medium hover:underline" href={`${documentPath(e.document_id)}&tab=history`}>{e.title}</Link> },
          { key: "action", label: "Action", render: (e: HistoryEvent) => e.action === "archive" ? "Archived" : "Disposition approved" },
          { key: "date", label: "Date", render: (e: HistoryEvent) => date(e.created_at) },
        ]} emptyState="No archive or disposition activity matches this search." /> : <ERPDataTable server bounded label={tab === "holds" ? "Active legal holds" : tab === "pending" ? "Disposition requests" : "Retention due"} ordering={ordering} onOrdering={(value) => { setOrdering(value); setPage(1); }} preferenceKey={`records-governance-v2:${tab}:${user?.id}:${user?.organization_id}`} rows={documents.data?.results || []} loading={documents.isLoading} columns={columns} onRowClick={(d) => setInspect(d.id)} rowActions={(d) => <div className="flex justify-end gap-1"><Button variant="ghost" onClick={() => setInspect(d.id)} aria-label={`Inspect ${d.reference}`}>Inspect</Button><Button asChild variant="ghost"><Link href={`${documentPath(d.id)}&tab=${tab === "holds" ? "protection" : "readiness"}`}>{tab === "holds" ? "Manage holds" : "Review"}</Link></Button></div>} emptyState={tab === "holds" ? "No active legal holds match this search." : tab === "pending" ? "No disposition requests are awaiting a second officer." : "No records are due for retention review."} />}
        <ListingPagination page={page} pageSize={pageSize} totalCount={result.data?.count || 0} onPage={setPage} onPageSize={(value) => { setPageSize(value); setPage(1); }} wrap />
      </div>
      <QuickInspector id={inspect} open={!!inspect && active} close={() => setInspect(null)} documentPath={documentPath} />
    </ERPWorkspacePage>
  </div>;
}
