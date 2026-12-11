import { useEffect, useState } from "react";
import { Link } from "wouter";
import { Download, ExternalLink, Info, MoreHorizontal, LockKeyhole, Pencil, ShieldCheck } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { hasPermission } from "@/lib/permissions";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { WorkflowForwardButton } from "@/components/workflow/workflow-forward-button";
import { SignatureRequestDialog } from "@/components/documents/digital-signatures";
import { RecordFilePreview } from "./file-preview";
import { activityTitle } from "./document-history";
import { RecordStatus, date, downloadRecord, recordClassificationLabel, readable, useRecords, type RecordDocument } from "./shared";

export { FilePlanExplorer } from "./file-plan";

export function QuickInspector({ id, open, close, documentPath }: {
  id: number | null; open: boolean; close: () => void; documentPath: (id: number) => string;
}) {
  const { token, user } = useAuth();
  const query = useRecords<RecordDocument>(`documents/${id}/?summary=true`, !!id && open);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("preview");
  const [actionsOpen, setActionsOpen] = useState(false);
  const [signingOpen, setSigningOpen] = useState(false);
  useEffect(() => { setSigningOpen(false); }, [id, open]);
  useEffect(() => { setTab("preview"); setError(""); setActionsOpen(false); }, [id, open]);
  const d = query.data;
  const version = d?.versions.find(v => v.number === d.current_version);
  const available = !!version && d?.record_status !== "disposed";
  const mutable = !!d && ["draft", "registered"].includes(d.record_status) && d.workflow_status !== "in_progress";
  const detailLink = (suffix: string) => `${documentPath(d!.id)}&${suffix}`;
  const related = d?.related_document_labels || [];
  const workflowEvents = d?.events.filter(event => event.action.startsWith("workflow_")) || [];

  return <Sheet open={open} onOpenChange={value => { if (!value) close(); }}>
    <SheetContent className="records-inspector-shell flex w-full flex-col overflow-y-auto sm:max-w-xl">
      {query.isLoading && <p role="status" className="animate-pulse py-8">Loading document…</p>}
      {query.isError && <div role="alert" className="space-y-3 text-sm"><p>{query.error.message}</p><Button variant="outline" onClick={() => query.refetch()}>Retry</Button></div>}
      {d && <div className="records-inspector-workspace">
          <SheetHeader className="records-inspector-heading">
            <SheetTitle>Quick inspector</SheetTitle>
            <SheetDescription className="sr-only">Preview and take action on a single document.</SheetDescription>
            <Popover open={actionsOpen} onOpenChange={setActionsOpen}>
              <PopoverTrigger asChild>
                <Button variant="outline" size="sm" className="records-document-actions-trigger" aria-label="Inspector actions"><MoreHorizontal aria-hidden="true" />Actions</Button>
              </PopoverTrigger>
              <PopoverContent align="end" className="records-inspector-action-popover max-h-[75vh] overflow-y-auto" onClick={event => { if ((event.target as HTMLElement).closest("button,a")) setActionsOpen(false); }}>
                <div className="records-inspector-action-list">
              {available && d.can_edit && mutable && !d.legal_hold && !d.checked_out_by && /\.pdf$/i.test(version!.original_name) && hasPermission(user, "Platform_Core.request_digital_signature") && <Button variant="outline" onClick={() => setSigningOpen(true)}>Request digital signature</Button>}
              {available && <Button variant="outline" onClick={async () => { setError(""); try { await downloadRecord(token, version!.download_url, version!.original_name); } catch (e) { setError((e as Error).message); } }}><Download size={16} aria-hidden="true" />Download document</Button>}

            <Button asChild><a href={documentPath(d.id)} target="_blank" rel="noreferrer"><ExternalLink size={16} aria-hidden="true" />Open in new window</a></Button>
            <Button asChild variant="outline"><Link href={documentPath(d.id)} onClick={close}>Open document</Link></Button>
            {d.can_edit && mutable && <Button asChild variant="outline"><Link href={detailLink("action=edit")} onClick={close}><Pencil size={16} aria-hidden="true" />Edit details</Link></Button>}

            {d.review_id && hasPermission(user, "Platform_Core.approve_workflow") && <Button asChild variant="outline"><Link href={`/workflows/approvals?item=${d.review_id}`} onClick={close}><ShieldCheck size={16} aria-hidden="true" />Review submitted version</Link></Button>}
            {hasPermission(user, "SL_Records.manage_legal_hold") && d.record_status !== "disposed" && <Button asChild variant="outline"><Link href={detailLink("action=hold")} onClick={close}><LockKeyhole size={16} aria-hidden="true" />Place legal hold</Link></Button>}

                </div>
              </PopoverContent>
            </Popover>
          </SheetHeader>
          {error && <p role="alert" className="px-4 text-sm text-destructive">{error}</p>}
          <Tabs value={tab} onValueChange={setTab} className="records-inspector-tabs">
            <TabsList aria-label="Quick inspector sections"><TabsTrigger value="preview">Preview</TabsTrigger><TabsTrigger value="details">Details</TabsTrigger><TabsTrigger value="versions">Versions</TabsTrigger><TabsTrigger value="approval">Approval trail</TabsTrigger><TabsTrigger value="related">Related records</TabsTrigger><TabsTrigger value="holds">Legal holds</TabsTrigger></TabsList>
            <div className="records-inspector-layout">
              <main className="records-inspector-main">
            <TabsContent value="preview" className="records-inspector-preview">{available ? <RecordFilePreview url={version!.download_url} name={version!.original_name} presentation="document" canEdit={d.can_edit && mutable && !d.legal_hold} onEdited={() => query.refetch()} /> : <p className="p-5 text-sm">{d.record_status === "disposed" ? "Retrieval is blocked after disposition." : "No file uploaded yet."}</p>}</TabsContent>
            <TabsContent value="details" className="records-inspector-tab-content"><dl className="records-inspector-details"><div><dt>Title</dt><dd>{d.title}</dd></div><div><dt>Reference</dt><dd>{d.reference}</dd></div><div><dt>Current version</dt><dd>Version {d.current_version}</dd></div><div><dt>Uploaded on</dt><dd>{date(version?.uploaded_at)}</dd></div><div><dt>Legal hold</dt><dd>{d.legal_hold ? "Active" : "None"}</dd></div><div><dt>Department</dt><dd>{d.department || "Not set"}</dd></div><div><dt>Confidentiality</dt><dd>{readable(d.confidentiality)}</dd></div><div><dt>File plan</dt><dd>{recordClassificationLabel(d)}</dd></div><div><dt>Description</dt><dd>{d.description || "Not set"}</dd></div></dl><Button asChild variant="outline"><Link href={detailLink("tab=metadata")} onClick={close}>View full details</Link></Button></TabsContent>
            <TabsContent value="versions" className="records-inspector-tab-content"><h3>Recent versions</h3>{d.versions.length ? <ul className="records-inspector-list">{d.versions.map(v => <li key={v.id}><span><strong>Version {v.number}.0</strong> · {v.original_name}<small>{date(v.uploaded_at)} · {v.uploaded_by_name || "Unknown"}</small></span><RecordStatus value={v.approval_status} /></li>)}</ul> : <p>No versions uploaded.</p>}<Button asChild variant="outline"><Link href={detailLink("tab=versions")} onClick={close}>View version history</Link></Button></TabsContent>
            <TabsContent value="approval" className="records-inspector-tab-content"><h3>Approval trail</h3><p>Current approval: {d.workflow_status === "draft" ? "Not submitted" : readable(d.workflow_status)}{d.workflow_stage ? ` · ${d.workflow_stage}` : ""}</p>{workflowEvents.length ? <ul className="records-inspector-list">{workflowEvents.slice(0, 5).map(event => <li key={event.id}><span><strong>{activityTitle(event.action)}</strong><small>{date(event.created_at)} · {event.actor__username}</small></span></li>)}</ul> : <p>No approval activity recorded.</p>}{d.review_id && hasPermission(user, "Platform_Core.approve_workflow") && <Button asChild variant="outline"><Link href={`/workflows/approvals?item=${d.review_id}`} onClick={close}>Review submitted version</Link></Button>}<Button asChild variant="outline"><Link href={detailLink("tab=history")} onClick={close}>View full activity</Link></Button></TabsContent>
            <TabsContent value="related" className="records-inspector-tab-content"><h3>Recent related records</h3>{related.length ? <ul className="records-inspector-list">{related.map(record => <li key={record.id}><Link className="text-primary underline" href={documentPath(record.id)} onClick={close}>{record.reference} · {record.title}</Link></li>)}</ul> : <p>No accessible related documents.</p>}<Button asChild variant="outline"><Link href={detailLink("tab=metadata")} onClick={close}>View related records</Link></Button></TabsContent>
            <TabsContent value="holds" className="records-inspector-tab-content"><h3>Recent legal holds</h3>{d.holds.length ? <ul className="records-inspector-list">{d.holds.map(hold => <li key={hold.id}><span><strong>{hold.released_at ? "Released" : "Active"}</strong> · {hold.reason}<small>Placed {date(hold.placed_at)}{hold.released_at ? ` · Released ${date(hold.released_at)}` : ""}</small></span></li>)}</ul> : <p>No legal holds recorded.</p>}<Button asChild variant="outline"><Link href={detailLink("tab=protection")} onClick={close}>View access & holds</Link></Button></TabsContent>
              </main>
        <aside className="records-inspector-sidebar" aria-label="Document information and actions">
          <section className="records-inspector-panel"><h2><Info size={17} aria-hidden="true" />Record information</h2><dl><div><dt>Title</dt><dd>{d.title}</dd></div><div><dt>Reference</dt><dd>{d.reference}</dd></div><div><dt>Current version</dt><dd>Version {d.current_version}</dd></div><div><dt>Uploaded on</dt><dd>{date(version?.uploaded_at)}</dd></div><div><dt>Legal hold</dt><dd>{d.legal_hold ? "Active" : "None"}</dd></div><div><dt>Confidentiality</dt><dd>{readable(d.confidentiality)}</dd></div><div><dt>Record type</dt><dd>{d.document_type || d.data_class_name || "Not set"}</dd></div><div><dt>Record status</dt><dd><RecordStatus value={d.record_status} /></dd></div><div><dt>Approval</dt><dd>{d.workflow_status === "draft" ? "Not submitted" : <RecordStatus value={d.workflow_status} />}</dd></div><div><dt>Owner</dt><dd>{d.owner_name || d.access_summary?.owner || "Not set"}</dd></div><div><dt>Retention due</dt><dd>{date(d.retention_due)}</dd></div><div><dt>Classification</dt><dd>{recordClassificationLabel(d)}</dd></div></dl><div className="records-inspector-workflow">{d.can_edit && mutable && <div className="records-document-detail-actions"><Button asChild variant="outline" size="sm"><Link href={detailLink("action=edit")} onClick={close}>Edit details</Link></Button><WorkflowForwardButton key={`${d.id}-${d.current_version}-${d.workflow_status}`} moduleSlug="records" entityType="document" entityId={d.id} reference={d.reference} title={d.title} onForwarded={() => { void query.refetch(); }} /></div>}</div><Link className="records-inspector-more" href={detailLink("tab=metadata")} onClick={close}>More details ›</Link></section>

        </aside>
            </div>
          </Tabs>
      </div>}
    {d && <SignatureRequestDialog open={signingOpen} onOpenChange={setSigningOpen} title={d.title} recordId={d.id} version={d.current_version} onRequested={() => query.refetch()}/>}
    </SheetContent>
  </Sheet>;
}
