import { useEffect, useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import { RecordStatus, date, useRecords, type RecordDocument } from "./shared";

type BrowsePage = { results: RecordDocument[]; has_more: boolean; next_cursor: string | null };
const TRAIL_KEY = 'records-browse-cursor-trail-v1';

/** A bounded, newest-first view for collections where exact totals are expensive. */
export default function RecordsBrowse() {
  const search = useSearch();
  const [, navigate] = useLocation();
  const params = new URLSearchParams(search);
  const query = params.get("q") || "";
  const status = params.get("record_status") || "";
  const cursor = params.get("cursor") || "";
  const [trail, setTrail] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(TRAIL_KEY) || 'null');
      return saved?.query === query && saved?.status === status && saved?.cursor === cursor && Array.isArray(saved?.trail)
        ? saved.trail.filter((entry: unknown): entry is string => typeof entry === 'string').slice(-100)
        : [];
    } catch { return []; }
  });
  const [draft, setDraft] = useState(query);
  useEffect(() => setDraft(query), [query]);
  const apiParams = new URLSearchParams({ page_size: "25" });
  if (query) apiParams.set("q", query);
  if (status) apiParams.set("record_status", status);
  if (cursor) apiParams.set("cursor", cursor);
  const results = useRecords<BrowsePage>(`documents/browse/?${apiParams}`);

  function go(nextQuery: string, nextStatus: string, nextCursor = "", nextTrail: string[] = []) {
    const safeTrail = nextTrail.slice(-100);
    setTrail(safeTrail);
    try { sessionStorage.setItem(TRAIL_KEY, JSON.stringify({ query: nextQuery, status: nextStatus, cursor: nextCursor, trail: safeTrail })); } catch { /* Storage may be disabled. */ }
    const next = new URLSearchParams();
    if (nextQuery) next.set("q", nextQuery);
    if (nextStatus) next.set("record_status", nextStatus);
    if (nextCursor) next.set("cursor", nextCursor);
    navigate(`/records/browse${next.size ? `?${next}` : ""}`);
  }
  const returnPath = `/records/browse${search ? `?${search}` : ""}`;

  return <ERPWorkspacePage title="Browse documents">
    <div className="space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">Newest documents first. Browse in small batches without waiting for a total count.</p>
        <Button asChild variant="outline"><Link href="/records">Full repository</Link></Button>
      </div>
      <form className="flex flex-wrap items-end gap-3" onSubmit={event => { event.preventDefault(); go(draft.trim(), status); }}>
        <label className="space-y-1 text-sm"><span>Search documents</span><Input value={draft} onChange={event => setDraft(event.target.value)} placeholder="Title, reference or text" /></label>
        <label className="space-y-1 text-sm"><span>Record status</span><select className="flex h-9 rounded-md border bg-background px-3" value={status} onChange={event => go(query, event.target.value)}>
          <option value="">All statuses</option><option value="draft">Draft</option><option value="registered">Registered</option><option value="record">Official record</option><option value="archived">Archived</option><option value="disposition_pending">Disposition pending</option><option value="disposed">Disposed</option>
        </select></label>
        <Button type="submit">Search</Button>
      </form>
      <p className="text-sm text-muted-foreground">Search includes document details and indexed file text. Scanned text becomes searchable after text recognition completes.</p>
      {results.isLoading && <p role="status">Loading documents…</p>}
      {results.isError && <div role="alert" className="space-y-2"><p>{results.error.message}</p><Button variant="outline" onClick={() => go(query, status)}>Start again</Button></div>}
      {results.data && <>
        <div className="overflow-x-auto rounded-md border"><table className="w-full text-left text-sm"><thead className="bg-muted"><tr><th className="p-3">Document</th><th className="p-3">Reference</th><th className="p-3">Status</th><th className="p-3">Created</th></tr></thead><tbody>
          {results.data.results.map(document => <tr className="border-t" key={document.id}><td className="p-3"><Link className="text-primary underline" href={`/records/${document.id}?return=${encodeURIComponent(returnPath)}`}>{document.title}</Link></td><td className="p-3">{document.reference}</td><td className="p-3"><RecordStatus value={document.record_status} /></td><td className="p-3">{date(document.created_at)}</td></tr>)}
        </tbody></table>{!results.data.results.length && <p className="p-4">No documents match these filters.</p>}</div>
        <div className="flex flex-wrap items-center gap-3"><span className="text-sm text-muted-foreground">Showing {results.data.results.length} documents</span><Button variant="outline" disabled={!trail.length || results.isFetching} onClick={() => go(query, status, trail[trail.length - 1], trail.slice(0, -1))}>Previous</Button><Button disabled={!results.data.has_more || !results.data.next_cursor || results.isFetching} onClick={() => go(query, status, results.data!.next_cursor || "", [...trail, cursor])}>Next</Button>{cursor && <Button variant="ghost" onClick={() => go(query, status)}>First page</Button>}</div>
      </>}
    </div>
  </ERPWorkspacePage>;
}
