import { useWorkspaceTab } from "@/context/workspace-context";
import { useEffect, useState } from "react";
import { recentHistoryKey, rememberDocument } from "./recent-history";
import {
  ErrorSummary,
  FileFeedback,
  SearchChoice,
  compatibleMetadata,
  useUnsavedWarning,
  useDirtyForm,
} from "./experience";
import { PDFPreviewDialog } from "@/components/documents/pdf-preview-dialog";
import { SignatureRequestDialog } from "@/components/documents/digital-signatures";
import { VersionComparison } from "./version-comparison";
import {
  DocumentFields,
  DocumentPager,
  DocumentSection,
  documentValue,
} from "./document-panels";
import { DocumentHistory } from "./document-history";
import { FileChecks } from "./file-checks";
import { RecordFilePreview } from "./file-preview";
import { OfficeEditor } from "./office-editor";
import { OnlyOfficeEditor } from "./onlyoffice-editor";
import { TextEditor } from "./text-editor";
import { MoreHorizontal } from "lucide-react";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { Link, useSearch, useLocation } from "wouter";
import { useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import { hasPermission } from "@/lib/permissions";
import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { WorkflowForwardButton } from "@/components/workflow/workflow-forward-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Config,
  Field,
  MetadataInputs,
  FieldError,
  Pick,
  RecordDocument,
  RecordStatus,
  classificationDataClass,
  classificationLabel,
  recordClassificationLabel,
  standardRequirements,
  date,
  downloadRecord,
  labelClass,
  readable,
  recordsApi,
  useRecords,
} from "./shared";

export default function RecordDetail({ id }: { id: string }) {
  const isActive = useWorkspaceTab()?.active !== false;
  const { token, user } = useAuth();
  const search = useSearch();
  const [location, navigate] = useLocation();
  const params = new URLSearchParams(search);
  const returnCandidate = params.get("return") || "/records";
  const returnPath =
    /^\/records(?:\/(?:registry|home|governance|browse))?(?:\?|$)/.test(
      returnCandidate,
    )
      ? returnCandidate
      : "/records";
  const [activeTab, setActiveTab] = useState(
    [
      "additional",
      "readiness",
      "metadata",
      "versions",
      "registry",
      "links",
      "protection",
      "history",
    ].includes(params.get("tab") || "")
      ? params.get("tab")!
      : "metadata",
  );
  const setTab = (tab: string) => {
    setActiveTab(tab);
    const next = new URLSearchParams(search);
    next.set("tab", tab);
    navigate(`${location}?${next}`, { replace: true });
  };
  useEffect(() => {
    const requested = new URLSearchParams(search).get("tab") || "metadata";
    if (
      [
        "additional",
        "readiness",
        "metadata",
        "versions",
        "registry",
        "links",
        "protection",
        "history",
      ].includes(requested)
    )
      setActiveTab(requested);
  }, [search]);
  const [formError, setFormError] = useState<unknown>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const { toast } = useToast();
  const client = useQueryClient();
  const query = useRecords<RecordDocument>(`documents/${id}/?exclude_events=true&recent_versions=true`);
  const [versionCursors, setVersionCursors] = useState<string[]>([""]);
  const [versionPage, setVersionPage] = useState(0);
  useEffect(() => { setVersionCursors([""]); setVersionPage(0); }, [id]);
  const versionCursor = versionCursors[versionPage];
  const versionParams = new URLSearchParams({ page_size: "5", ...(versionCursor ? { cursor: versionCursor } : {}) });
  const versionHistory = useRecords<{ results: RecordDocument["versions"]; has_more: boolean; next_cursor: string | null }>(
    `documents/${id}/history/versions/?${versionParams}`, activeTab === "versions",
  );
  const recentKey = recentHistoryKey(user);
  useEffect(() => {
    if (isActive && query.data?.id) rememberDocument(recentKey, query.data.id);
  }, [isActive, query.data?.id, recentKey]);
  const config = useRecords<Config>("configuration/");
  const [action, setAction] = useState("");
  const [actionsOpen, setActionsOpen] = useState(false);
  const [signingOpen, setSigningOpen] = useState(false);
  const [sectionsOpen, setSectionsOpen] = useState(false);
  const [comparisonOpen, setComparisonOpen] = useState(false);
  const [officeOpen, setOfficeOpen] = useState(false);
  const [selfHostedOfficeOpen, setSelfHostedOfficeOpen] = useState(false);
  const [textEditorOpen, setTextEditorOpen] = useState(false);
  const selfHostedOffice = useRecords<{ editing_available: boolean }>("onlyoffice/availability/");
  const [preview, setPreview] = useState<
    RecordDocument["versions"][number] | null
  >(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [signed, setSigned] = useState(false);
  const [targetUser, setTargetUser] = useState("");
  const [explainUser, setExplainUser] = useState("");
  const accessExplanation = useRecords<{
    user: string;
    can_view: boolean;
    can_edit: boolean;
    bases: string[];
    note?: string;
  }>(`documents/${id}/access-explanation/?user=${explainUser}`, !!explainUser);
  const [editAccess, setEditAccess] = useState(false);
  const [holdId, setHoldId] = useState("");
  const [editRevision, setEditRevision] = useState(0);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [metadata, setMetadata] = useState<Record<string, unknown>>({});
  const [registry, setRegistry] = useState<Record<string, string>>({
    direction: "incoming",
    action: "route",
  });
  const [link, setLink] = useState<Record<string, string>>({});
  const dirty = useDirtyForm(action, {
    edit,
    metadata,
    registry,
    link,
    reason,
    file: file ? [file.name, file.size, file.lastModified] : null,
    signed,
    targetUser,
    editAccess,
    holdId,
  });
  const canClose = useUnsavedWarning(dirty);

  const effectiveClass =
    edit.data_class ||
    classificationDataClass(config.data, edit.classification);
  const selectedTemplate = useRecords<Field[]>(
    `templates/${effectiveClass}/`,
    action === "edit" && !!effectiveClass,
  );
  const d = query.data;
  const refresh = () => client.invalidateQueries({ queryKey: ["records"] });
  function openAction(value: string, source = d) {
    setActionsOpen(false);
    const d = source;
    setReason("");
    setFormError(null);
    setAction(value);
    setFile(null);
    setSigned(false);
    if (d && value === "edit") {
      setEditRevision(d.revision);
      const fields = [
        "title",
        "description",
        "department",
        "business_function",
        "subject",
        "document_type",
        "originator",
        "sender",
        "recipient",
        "document_date",
        "received_date",
        "review_date",
        "data_class",
        "classification",
        "confidentiality",
        "role_restricted",
        "branch",
        "owner",
        "custodian",
        "retention_schedule",
        "parent",
      ] as const;
      setEdit(
        Object.fromEntries(
          fields.map((key) => [key, d[key] == null ? "" : String(d[key])]),
        ),
      );
      setEdit((previous) => ({
        ...previous,
        keywords: d.keywords.join(", "),
        related_documents: d.related_documents.join(", "),
      }));
      setMetadata(d.metadata);
    }
    if (value === "registry" && d?.registry)
      setRegistry(
        Object.fromEntries(
          Object.entries(d.registry)
            .filter(([k]) =>
              [
                "direction",
                "assigned_to",
                "assigned_department",
                "due_date",
                "response_document",
                "dispatch_method",
                "dispatch_reference",
              ].includes(k),
            )
            .map(([k, v]) => [k, v == null ? "" : String(v)]),
        ),
      );
  }
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!d) return;
    setBusy(true);
    setFormError(null);
    setProgress(0);
    try {
      const base = `documents/${id}/`;
      if (action === "version") {
        if (!file) throw new Error("Choose a file.");
        const form = new FormData();
        form.set("file", file);
        form.set("change_reason", reason);
        form.set("is_signed", String(signed));
        await recordsApi(token, `${base}versions/`, "POST", form, setProgress);
      } else if (action === "edit") {
        const payload: Record<string, unknown> = {
          ...edit,
          metadata,
          reason,
          revision: editRevision,
        };
        payload.role_restricted = edit.role_restricted === "true";
        for (const key of [
          "data_class",
          "classification",
          "branch",
          "custodian",
          "retention_schedule",
          "parent",
        ])
          payload[key] = edit[key] ? Number(edit[key]) : null;
        for (const key of ["document_date", "received_date", "review_date"])
          payload[key] = edit[key] || null;
        payload.owner = Number(edit.owner);
        payload.keywords = (edit.keywords || "")
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean);
        const relatedIds = (edit.related_documents || "")
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean);
        if (relatedIds.some((v) => !/^\d+$/.test(v)))
          throw new Error("Enter related document IDs separated by commas.");
        payload.related_documents = relatedIds.map(Number);
        await recordsApi(token, base, "PATCH", payload);
      } else if (action === "registry") {
        await recordsApi(token, `${base}registry/`, "POST", {
          ...registry,
          action: registry.action || "route",
          assigned_to: registry.assigned_to
            ? Number(registry.assigned_to)
            : null,
          due_date: registry.due_date || null,
          response_document: registry.response_document
            ? Number(registry.response_document)
            : null,
          reason,
        });
      } else if (action === "link") {
        const payload: Record<string, unknown> = {
          purpose: link.purpose || "",
        };
        for (const key of ["project", "task", "milestone", "issue"])
          if (link[key]) payload[key] = Number(link[key]);
        await recordsApi(token, `${base}links/`, "POST", payload);
      } else
        await recordsApi(token, `${base}actions/${action}/`, "POST", {
          reason,
          user_id: targetUser ? Number(targetUser) : undefined,
          can_edit: editAccess,
          hold_id: holdId ? Number(holdId) : undefined,
        });
      setAction("");
      await refresh();
      toast({ title: `${actionLabels[action] || readable(action)} completed` });
    } catch (error) {
      setFormError(error);
      toast({
        title: "Action could not be completed",
        description: (error as Error).message,
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (selectedTemplate.data && action === "edit")
      setMetadata((old) => compatibleMetadata(selectedTemplate.data, old));
  }, [selectedTemplate.data, action]);
  useEffect(() => {
    if (!isActive || !d || String(d.id) !== String(id)) return;
    const next = new URLSearchParams(search);
    const requested = next.get("action");
    if (requested !== "edit" && requested !== "hold") return;
    next.delete("action");
    navigate(`${location}${next.toString() ? `?${next}` : ""}`, { replace: true });
    if (requested === "edit" && d.can_edit && ["draft", "registered"].includes(d.record_status) && d.workflow_status !== "in_progress") openAction("edit", d);
    if (requested === "hold" && d.record_status !== "disposed" && hasPermission(user, "SL_Records.manage_legal_hold")) openAction("hold", d);
  }, [id, isActive, d, search, location, navigate, user]);
  const actionLabels: Record<string, string> = {
    edit: "Save document details",
    version: "Upload new version",
    register: "Register document",
    publish: "Publish internally",
    declare: "Declare official record",
    archive: "Archive record",
    checkout: "Check out document",
    checkin: "Check in document",
    "request-disposition": "Request disposition",
    "approve-disposition": "Approve disposition",
    "grant-access": "Grant access",
    "revoke-access": "Revoke access",
    hold: "Place legal hold",
    "release-hold": "Release legal hold",
    link: "Link work item",
    registry:
      registry.action === "dispatch"
        ? "Record dispatch"
        : registry.action === "complete"
          ? "Complete correspondence"
          : "Assign correspondence",
  };
  const editRequirements = standardRequirements(config.data, effectiveClass);
  if (query.isLoading)
    return (
      <div className="space-y-4 p-6" aria-label="Loading document">
        <div className="h-10 w-2/3 animate-pulse rounded-lg bg-muted" />
        <div className="h-40 animate-pulse rounded-xl bg-muted" />
      </div>
    );
  if (!d)
    return (
      <p role="alert" className="text-destructive">
        {query.error?.message || "Document not found."}
      </p>
    );
  const mutable =
    ["draft", "registered"].includes(d.record_status) &&
    d.workflow_status !== "in_progress";
  const choices = (key: string) =>
    (config.data?.[key] || []).map((c) => ({
      value: c.id,
      label: c.code ? `${c.code} - ${c.name}` : c.name,
    }));
  const userChoices = (config.data?.users || []).map((u) => ({
    value: u.user_id,
    label: u.user__username,
  }));
  const currentFile = d.versions.find(
    (version) => version.number === d.current_version,
  );
  const blockers = Object.entries(
    d.record_status === "draft"
      ? d.readiness?.registration || {}
      : d.readiness?.submission || {},
  );
  const showBlockers = mutable && blockers.length > 0;
  return (
    <div className="records-workspace records-document min-w-0">
      <header className="records-document-heading">
        <ERPPageTitle backHref={returnPath} title={d.title}>{d.title}</ERPPageTitle>
        <div className="records-document-heading-actions">
          <Popover open={actionsOpen} onOpenChange={setActionsOpen}>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                size="sm"
                className="records-document-actions-trigger"
                aria-label="More document actions"
                title="More document actions"
              >
                <MoreHorizontal aria-hidden="true" />
                Actions
              </Button>
            </PopoverTrigger>
            <PopoverContent
              align="end"
              className="records-document-action-popover max-h-[75vh] overflow-y-auto"
              onOpenAutoFocus={(event) => {
                if (!actionsOpen) event.preventDefault();
              }}
              onClick={(event) => {
                if ((event.target as HTMLElement).closest("button,a"))
                  setActionsOpen(false);
              }}
            >
              <fieldset
                disabled={busy || query.isFetching}
                aria-label="Document actions"
                className="records-document-action-list"
              >
                <fieldset
                  disabled={busy || query.isFetching}
                  className="records-document-primary"
                  aria-label="Primary document action"
                >
                  {d.workflow_status === "in_progress" &&
                    hasPermission(user, "Platform_Core.approve_workflow") && (
                      <Button asChild>
                        <Link
                          href={
                            d.review_id
                              ? `/workflows/approvals?item=${d.review_id}`
                              : "/workflows/approvals"
                          }
                        >
                          Open approval inbox
                        </Link>
                      </Button>
                    )}
                  {d.can_edit &&
                    d.record_status === "draft" &&
                    hasPermission(user, "SL_Records.register_document") && (
                      <Button onClick={() => openAction("register")}>Register</Button>
                    )}
                  {d.can_edit && d.record_status === "registered" && (
                    <>
                      {d.workflow_status === "approved" && (
                        <Button
                          variant="outline"
                          onClick={() => openAction("publish")}
                        >
                          Publish internally
                        </Button>
                      )}
                      {["approved", "published"].includes(d.workflow_status) &&
                        hasPermission(user, "SL_Records.declare_document") && (
                          <Button onClick={() => openAction("declare")}>
                            Declare official record
                          </Button>
                        )}
                    </>
                  )}
                </fieldset>
                <Button asChild variant="outline">
                  <Link href={returnPath}>Back to results</Link>
                </Button>
                {d.can_edit && mutable && (
                  <Button variant="outline" onClick={() => openAction("version")}>Upload new version</Button>
                )}
                {currentFile && d.record_status !== "disposed" && /\.pdf$/i.test(currentFile.original_name) && (
                  <Button variant="outline" onClick={() => setPreview(currentFile)}>Open full PDF viewer</Button>
                )}
                {d.can_edit && mutable && !d.legal_hold && !d.checked_out_by && currentFile && /\.pdf$/i.test(currentFile.original_name) && hasPermission(user, "Platform_Core.request_digital_signature") && <Button variant="outline" onClick={() => setSigningOpen(true)}>Request digital signature</Button>}
                {hasPermission(user, "Platform_Core.request_digital_signature") || hasPermission(user, "Platform_Core.apply_digital_signature") ? <Button asChild variant="outline"><Link href="/platform/signatures">Signature requests</Link></Button> : null}
                {d.can_edit && mutable && !d.legal_hold && !d.checked_out_by && currentFile && /\.txt$/i.test(currentFile.original_name) && (
                  <Button variant="outline" onClick={() => setTextEditorOpen(true)}>Edit text</Button>
                )}
                {d.can_edit && currentFile && /\.(docx|xlsx|pptx|csv)$/i.test(currentFile.original_name) && mutable && !d.legal_hold && selfHostedOffice.data?.editing_available && <Button variant="outline" onClick={() => setSelfHostedOfficeOpen(true)}>Edit document</Button>}
                {d.can_edit && currentFile && /\.(docx|xlsx|pptx)$/i.test(currentFile.original_name) && (
                  <>
                    <Button variant="outline" onClick={() => setOfficeOpen(true)}>
                      {mutable && !d.legal_hold ? `Edit in Microsoft 365 (${/\.docx$/i.test(currentFile.original_name) ? "Word" : /\.xlsx$/i.test(currentFile.original_name) ? "Excel" : "PowerPoint"})` : "Manage Microsoft 365 session"}
                    </Button>
                  </>
                )}
                {d.can_edit && mutable && (
                  <>
                    <div className="contents">
                      <Button
                        variant="outline"
                        onClick={() => openAction("edit")}
                      >
                        Edit details
                      </Button>

                      <Button
                        variant="outline"
                        onClick={() =>
                          openAction(d.checked_out_by ? "checkin" : "checkout")
                        }
                      >
                        {d.checked_out_by ? "Check in" : "Check out"}
                      </Button>
                      {(d.local_integrations?.projects !== false || d.local_integrations?.ticketing !== false) && <Button
                        variant="outline"
                        onClick={() => openAction("link")}
                      >
                        Link project context
                      </Button>}
                    </div>
                  </>
                )}
                {d.can_edit && d.record_status === "record" && (
                  <Button
                    variant="outline"
                    onClick={() => openAction("archive")}
                  >
                    Archive
                  </Button>
                )}
                {hasPermission(user, "SL_Records.dispose_document") &&
                  ["record", "archived", "disposition_pending"].includes(
                    d.record_status,
                  ) && (
                    <Button
                      variant="outline"
                      onClick={() =>
                        openAction(
                          d.record_status === "disposition_pending"
                            ? "approve-disposition"
                            : "request-disposition",
                        )
                      }
                      disabled={!!d.readiness?.disposition.length}
                      title={d.readiness?.disposition.join(" ")}
                    >
                      {d.record_status === "disposition_pending"
                        ? "Approve disposition"
                        : "Request disposition"}
                    </Button>
                  )}
                {currentFile && d.record_status !== "disposed" && (
                  <Button variant="outline" onClick={() => {
                    void downloadRecord(token, currentFile.download_url, currentFile.original_name).catch(() =>
                      toast({ title: "Download failed", variant: "destructive" }),
                    );
                  }}>
                    Download
                  </Button>
                )}
              </fieldset>
            </PopoverContent>
          </Popover>
        </div>
      </header>
      {d.can_edit && mutable && !d.legal_hold && currentFile && /\.(docx|xlsx|pptx|csv)$/i.test(currentFile.original_name) && (
        <OnlyOfficeEditor documentId={d.id} refresh={() => query.refetch()} open={selfHostedOfficeOpen} onOpenChange={setSelfHostedOfficeOpen} showTrigger={false} />
      )}
      {d.can_edit && mutable && !d.legal_hold && !d.checked_out_by && currentFile && /\.txt$/i.test(currentFile.original_name) && (
        <TextEditor documentId={d.id} refresh={() => query.refetch()} open={textEditorOpen} onOpenChange={setTextEditorOpen} showTrigger={false} />
      )}
      <div className="records-document-layout">
        <section className="records-document-viewer" aria-label="Current file">
          {d.record_status !== "disposed" && currentFile ? (
            isActive && (
              <RecordFilePreview
                url={currentFile.download_url}
                name={currentFile.original_name}
                presentation="document"
                showThumbnails
                canEdit={d.can_edit && mutable && !d.legal_hold}
                onEdited={refresh}
              />
            )
          ) : (
            <p className="p-6 text-sm text-muted-foreground">
              {d.record_status === "disposed"
                ? "Retrieval blocked after disposition."
                : "Upload a file to see its preview."}
            </p>
          )}
        </section>
        <section
          className="records-document-panel"
          aria-label="Document information"
        >
          <Tabs value={activeTab} onValueChange={setTab}>
            <TabsList className="records-document-tabs">
              <TabsTrigger value="metadata">Details</TabsTrigger>
              <TabsTrigger value="versions">Versions</TabsTrigger>
              <TabsTrigger value="history">History</TabsTrigger>
              <TabsTrigger value="protection">Access & holds</TabsTrigger>
              <Popover open={sectionsOpen} onOpenChange={setSectionsOpen}>
                <PopoverTrigger asChild>
                  <Button
                    variant="ghost"
                    className={
                      [
                        "registry",
                        "links",
                        "readiness",
                        "additional",
                      ].includes(activeTab)
                        ? "records-document-more active"
                        : "records-document-more"
                    }
                    aria-label="More document sections"
                  >
                    More
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-56 p-2">
                  <nav
                    aria-label="More document sections"
                    className="flex flex-col gap-1"
                  >
                    {[
                      ["additional", "Additional details"],
                      ["registry", "Correspondence"],
                      ["links", "Links"],
                      ["readiness", "Next steps"],
                    ].map(([value, label]) => (
                      <Button
                        key={value}
                        variant="ghost"
                        className="justify-start"
                        aria-current={activeTab === value ? "page" : undefined}
                        onClick={() => {
                          setTab(value);
                          setSectionsOpen(false);
                        }}
                      >
                        {label}
                      </Button>
                    ))}
                  </nav>
                </PopoverContent>
              </Popover>
            </TabsList>
            <TabsContent value="metadata" className="records-document-details">
              {d.can_edit && mutable && (
                <fieldset
                  disabled={busy || query.isFetching}
                  className="records-document-detail-actions"
                  aria-label="Document approval"
                >
                  <WorkflowForwardButton
                    key={`${id}-${d.current_version}-${d.workflow_status}`}
                    moduleSlug="records"
                    entityType="document"
                    entityId={Number(id)}
                    reference={d.reference}
                    title={d.title}
                    onForwarded={refresh}
                  />
                <Button
                  variant="outline"
                  className="records-document-edit"
                  onClick={() => openAction("edit")}
                >
                  Edit details
                </Button>
                </fieldset>
              )}
              {(showBlockers ||
                d.checked_out_by ||
                d.workflow_status === "in_progress" ||
                d.record_status === "disposed" ||
                d.record_status === "disposition_pending") && (
                <section
                  className="records-document-notice"
                  aria-label="Document controls"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    {d.checked_out_by && <Badge variant="outline">Checked out</Badge>}
                    {d.workflow_status === "in_progress" && (
                      <span>
                        Version {d.current_version} is in review. Details and files are
                        protected until review finishes.
                      </span>
                    )}
                    {d.record_status === "disposed" && (
                      <span>
                        Retrieval blocked after disposition. Original files and history
                        are retained.
                      </span>
                    )}
                    {d.record_status === "disposition_pending" && (
                      <span>
                        Disposition requires a distinct authorized second officer.
                      </span>
                    )}
                  </div>
                  {showBlockers && (
                    <div>
                      <p className="font-medium">
                        {d.record_status === "draft" ? "Registration" : "Approval"}{" "}
                        needs attention
                      </p>
                      <ul className="list-inside list-disc">
                        {blockers.map(([key, message]) => (
                          <li key={key}>
                            <button
                              type="button"
                              className="text-left underline"
                              onClick={() => {
                                if (key === "file_inspection") setTab("versions");
                                else if (d.can_edit && mutable)
                                  openAction(
                                    key === "file"
                                      ? "version"
                                      : key === "checkout"
                                        ? "checkin"
                                        : "edit",
                                  );
                              }}
                            >
                              {readable(key.replace("metadata.", ""))}: {message}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>
              )}
              <DocumentFields
                label="Key document details"
                pageSize={14}
                fields={Object.entries({
                  Title: d.title,
                  Reference: d.reference,
                  "Current version": `Version ${d.current_version}`,
                  "Legal hold": d.legal_hold ? "Active" : "None",
                  "Record status":
                    d.record_status === "record"
                      ? "Official record"
                      : readable(d.record_status),
                  Approval:
                    d.workflow_status === "draft"
                      ? "Not submitted"
                      : readable(d.workflow_status),
                  Department: d.department || "Not set",
                  Classification:
                    classificationLabel(config.data, d.classification || 0) ||
                    d.classification_code ||
                    d.data_class_name ||
                    "Not set",
                  "Retention due": date(d.retention_due),
                  Owner:
                    d.owner_name ||
                    d.access_summary?.owner ||
                    userChoices.find(
                      (choice) => String(choice.value) === String(d.owner),
                    )?.label ||
                    "Not set",
                  "Created on": date(d.created_at),
                  "Last updated": date(d.updated_at),
                  Confidentiality: readable(d.confidentiality),
                  "Access policy": d.role_restricted ? "Roles with classified document permission" : "Standard document access",
                })}
              />

            </TabsContent>
            <TabsContent
              value="additional"
              aria-labelledby={undefined}
              aria-label="Additional details"
            >
              <DocumentFields
                label="Additional details"
                fields={Object.entries({
                  Reference: d.reference,
                  Department: d.department,
                  "Business function": d.business_function,
                  Type: d.document_type,
                  Subject: d.subject,
                  Description: d.description,
                  Originator: d.originator,
                  Sender: d.sender,
                  Recipient: d.recipient,
                  "File plan location":
                    recordClassificationLabel(d),
                  "Document date": date(d.document_date),
                  "Received date": date(d.received_date),
                  Registered: date(d.registered_at),
                  Declared: date(d.declared_at),
                  "Review date": date(d.review_date),
                  "Retention due": date(d.retention_due),
                  Keywords: d.keywords.join(", "),
                  ...Object.fromEntries(
                    d.template.map((f) => [
                      f.name,
                      documentValue(d.metadata[f.code], f),
                    ]),
                  ),
                })}
              />
              {(d.parent || d.related_documents.length > 0) && (
                <DocumentSection
                  title="Related documents"
                  summary="Parent and related records"
                  label="View related documents"
                >
                  {" "}
                  <div className="space-y-2 border-t p-4 text-sm">
                    {d.parent && (
                      <p>
                        Parent document:{" "}
                        {d.parent_label ? (
                          <Link
                            className="text-primary underline"
                            href={`/records/${d.parent_label.id}`}
                          >
                            {d.parent_label.reference} - {d.parent_label.title}
                          </Link>
                        ) : (
                          "Unavailable in your current permissions"
                        )}
                      </p>
                    )}
                    {!!d.related_documents.length && (
                      <div>
                        Related documents:{" "}
                        {(d.related_document_labels || []).map((item) => (
                          <p key={item.id}>
                            <Link
                              className="text-primary underline"
                              href={`/records/${item.id}`}
                            >
                              {item.reference} - {item.title}
                            </Link>
                          </p>
                        ))}
                        {d.related_documents.length >
                          (d.related_document_labels?.length || 0) && (
                          <p>
                            Some related documents are unavailable in your
                            current access scope.
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                </DocumentSection>
              )}
            </TabsContent>
            <TabsContent
              value="readiness"
              aria-labelledby={undefined}
              aria-label="Next steps"
            >
              <DocumentSection
                title="Next steps"
                label="View next steps"
                summary={
                  d.workflow_status === "in_progress"
                    ? "Approval is in progress. Editing is protected until the review finishes."
                    : d.record_status === "draft"
                      ? "Complete the required details and register this document."
                      : d.record_status === "disposed"
                        ? "This record can no longer be downloaded."
                        : "Review the document status, remaining actions and retention requirements."
                }
              >
                {" "}
                <ERPPanel title="Next step">
                  <div className="space-y-3 p-4 text-sm">
                    {d.workflow_status === "in_progress" ? (
                      <p>
                        Version {d.current_version} is in review. Details and
                        files are protected until review finishes.
                      </p>
                    ) : ["record", "archived"].includes(d.record_status) ? (
                      <p>
                        This official record is protected. Review its retention
                        policy and holds before records actions.
                      </p>
                    ) : d.record_status === "disposed" ? (
                      <p>
                        Disposition is complete. Downloads are blocked; original
                        files and history are retained.
                      </p>
                    ) : (
                      <>
                        <p>
                          {d.record_status === "draft"
                            ? Object.keys(d.readiness?.registration || {})
                                .length
                              ? "Complete the required details and file, then register the document."
                              : "The file and required details are ready. Register the document next."
                            : ["approved", "published"].includes(
                                  d.workflow_status,
                                )
                              ? "The approved document is ready for an authorized officer to declare as an official record."
                              : "The document is registered. Complete any blockers below, then submit for approval."}
                        </p>
                        {Object.entries(d.readiness?.submission || {}).length >
                        0 ? (
                          <ul className="list-inside list-disc">
                            {Object.entries(d.readiness?.submission || {}).map(
                              ([key, message]) => (
                                <li key={key}>
                                  <button
                                    type="button"
                                    className="text-left underline"
                                    onClick={() => {
                                      if (key === "file_inspection") {
                                        setTab("versions");
                                        return;
                                      }
                                      if (d.can_edit && mutable)
                                        openAction(
                                          key === "file"
                                            ? "version"
                                            : key === "checkout"
                                              ? "checkin"
                                              : "edit",
                                        );
                                    }}
                                  >
                                    {readable(key.replace("metadata.", ""))}:{" "}
                                    {message}
                                  </button>
                                </li>
                              ),
                            )}
                          </ul>
                        ) : (
                          <p>Required details and file are complete.</p>
                        )}
                      </>
                    )}
                    {d.versions[0] && d.record_status !== "disposed" && (
                      <div className="flex flex-wrap items-center gap-2">
                        <span>
                          Current file: {d.versions[0].original_name} (v
                          {d.versions[0].number})
                        </span>
                        {d.versions[0].original_name
                          .toLowerCase()
                          .endsWith(".pdf") ? (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setPreview(d.versions[0])}
                          >
                            Preview current file
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setTab("versions")}
                          >
                            Open file versions
                          </Button>
                        )}
                      </div>
                    )}
                    {hasPermission(user, "SL_Records.dispose_document") &&
                      (d.can_edit ||
                        d.record_status === "disposition_pending") &&
                      ["record", "archived", "disposition_pending"].includes(
                        d.record_status,
                      ) && (
                        <div>
                          <p className="font-medium">
                            Disposition requirements
                          </p>
                          <p>
                            Requested by:{" "}
                            {d.readiness?.disposition_requested_by ||
                              "Not requested"}
                          </p>
                          {d.readiness?.disposition.map((message, i) => (
                            <p key={i}>{message}</p>
                          ))}
                          {!d.readiness?.disposition.length && (
                            <p>
                              Policy, expiry and hold checks are satisfied. Two
                              distinct authorized officers are required.
                            </p>
                          )}
                        </div>
                      )}
                  </div>
                </ERPPanel>
              </DocumentSection>
            </TabsContent>
            <TabsContent value="versions" className="records-document-versions space-y-3">
              <div className="records-version-toolbar">
              {d.record_status !== "disposed" && (
                <Button
                  variant="outline"
                  onClick={async () => {
                    try {
                      await downloadRecord(
                        token,
                        `/api/records/documents/${id}/preservation-package/`,
                        `record-${id}-preservation.zip`,
                      );
                    } catch (error) {
                      toast({
                        title: "Package export failed",
                        description: (error as Error).message,
                        variant: "destructive",
                      });
                    }
                  }}
                >
                  Download record package
                </Button>
              )}

              {d.current_version > 1 && d.record_status !== "disposed" && (
                <Button variant="outline" size="sm" onClick={() => setComparisonOpen(true)}>Compare versions</Button>
              )}
              <Dialog open={comparisonOpen && isActive} onOpenChange={setComparisonOpen}>
                <DialogContent className="max-w-6xl">
                  <DialogHeader><DialogTitle>Version comparison</DialogTitle></DialogHeader>
                  {comparisonOpen && <VersionComparison document={d} onReviewChecks={() => { setComparisonOpen(false); setTab("versions"); }} />}
                </DialogContent>
              </Dialog>

              </div>
              {versionHistory.isLoading && <p role="status">Loading versions…</p>}
              {versionHistory.isError && <div role="alert"><p>{versionHistory.error.message}</p><Button variant="outline" size="sm" onClick={() => { setVersionCursors([""]); if (versionPage === 0) void versionHistory.refetch(); else setVersionPage(0); }}>Start again</Button></div>}
              {versionHistory.data && versionHistory.data.results.length > 0 && <DocumentPager
                key={versionPage}
                label="Versions"
                pageSize={1}
                items={(versionHistory.data?.results || []).map((v) => (
                  <DocumentSection
                    key={v.id}
                    title={`Version ${v.number}${v.number === d.current_version ? " (current)" : ""}`}
                    summary={`${v.original_name} · ${v.uploaded_by_name} · ${date(v.uploaded_at)}`}
                    label="View version details"
                    actions={
                      <div className="flex flex-wrap gap-2">
                        {v.original_name.toLowerCase().endsWith(".pdf") && (
                          <Button
                            variant="outline"
                            disabled={d.record_status === "disposed"}
                            onClick={() => setPreview(v)}
                          >
                            Preview PDF
                          </Button>
                        )}
                        <Button
                          variant="outline"
                          disabled={d.record_status === "disposed"}
                          onClick={async () => {
                            try {
                              await downloadRecord(
                                token,
                                v.download_url,
                                v.original_name,
                              );
                            } catch (e) {
                              toast({
                                title: "Download failed",
                                description: (e as Error).message,
                                variant: "destructive",
                              });
                            }
                          }}
                        >
                          Download
                        </Button>
                      </div>
                    }
                  >
                    <div
                      key={v.id}
                      className="records-version-details min-w-0 space-y-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0 break-words font-medium">
                          Version {v.number}: {v.original_name}{" "}
                          {v.is_signed && (
                            <Badge>Signed copy (signature not verified)</Badge>
                          )}{" "}
                          {v.superseded && (
                            <Badge variant="secondary">Earlier version</Badge>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {v.original_name.toLowerCase().endsWith(".pdf") && (
                            <Button
                              variant="outline"
                              disabled={d.record_status === "disposed"}
                              onClick={() => setPreview(v)}
                            >
                              Preview PDF
                            </Button>
                          )}
                          <Button
                            variant="outline"
                            disabled={d.record_status === "disposed"}
                            onClick={async () => {
                              try {
                                await downloadRecord(
                                  token,
                                  v.download_url,
                                  v.original_name,
                                );
                              } catch (e) {
                                toast({
                                  title: "Download failed",
                                  description: (e as Error).message,
                                  variant: "destructive",
                                });
                              }
                            }}
                          >
                            Download
                          </Button>
                        </div>
                      </div>
                      <p>{v.change_reason}</p>
                      <p className="text-sm text-muted-foreground">
                        {v.uploaded_by_name} · {date(v.uploaded_at)} ·{" "}
                        {readable(v.approval_status)} -{" "}
                        {v.extraction_status === "complete"
                          ? "Text searchable"
                          : v.extraction_status === "partial"
                            ? "Some pages are searchable"
                            : v.extraction_status === "pending"
                              ? "Preparing text search"
                              : v.extraction_status === "ocr_disabled"
                                ? "Text search is turned off"
                                : v.extraction_status === "unsupported"
                                  ? "Text search is not available for this file type"
                                  : "Text search preparation could not finish"}
                      </p>
                      {v.capture_settings?.profile_name && (
                        <details>
                        <summary className="text-xs">Capture information</summary>
                        <p className="text-xs text-muted-foreground">
                          Capture profile: {v.capture_settings.profile_name} ·
                          Text recognition{" "}
                          {v.capture_settings.ocr_enabled
                            ? v.capture_settings.ocr_language
                            : "disabled"}{" "}
                          · Up to {v.capture_settings.max_pages} pages
                        </p>
                        </details>
                      )}
                      {["failed", "partial"].includes(v.extraction_status) &&
                        d.can_edit &&
                        d.record_status !== "disposed" && (
                          <Button
                            variant="outline"
                            onClick={async () => {
                              try {
                                await recordsApi(
                                  token,
                                  `documents/${id}/actions/retry-extraction/`,
                                  "POST",
                                  { reason: "Retry failed text extraction" },
                                );
                                await refresh();
                                toast({
                                  title: "Text recognition requested",
                                  description:
                                    "Text recognition will run again in the background. You can still download the file.",
                                });
                              } catch (error) {
                                toast({
                                  title: "Retry failed",
                                  description: (error as Error).message,
                                  variant: "destructive",
                                });
                              }
                            }}
                          >
                            Retry text recognition
                          </Button>
                        )}
                      <div className="space-y-1 text-sm">
                        <FileChecks version={v} />
                        {d.can_edit &&
                          hasPermission(user, "SL_Records.change_document") &&
                          d.record_status !== "disposed" && (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={async () => {
                                try {
                                  await recordsApi(
                                    token,
                                    `documents/${id}/actions/retry-extraction/`,
                                    "POST",
                                    {
                                      reason:
                                        "Check file safety and refresh searchable text",
                                      version: v.number,
                                    },
                                  );
                                  await refresh();
                                  toast({
                                    title: "File checks requested",
                                    description:
                                      "The checks will run in the background. Return here to see the results and check time.",
                                  });
                                } catch (error) {
                                  toast({
                                    title: "File checks could not be requested",
                                    description: (error as Error).message,
                                    variant: "destructive",
                                  });
                                }
                              }}
                            >
                              Run file checks
                            </Button>
                          )}
                      </div>
                      <details className="text-xs">
                        <summary>Additional file information</summary>
                        <p>File reference used to confirm the saved contents are unchanged:</p>
                        <code className="break-all">{v.sha256}</code>
                      </details>
                    </div>
                  </DocumentSection>
                ))}
              />}
              {versionHistory.data && (versionPage > 0 || versionHistory.data.has_more) && <nav className="records-history-pagination" aria-label="Version batches"><span>Batch {versionPage + 1}</span><Button variant="outline" size="sm" disabled={versionPage === 0 || versionHistory.isFetching} onClick={() => setVersionPage(versionPage - 1)}>Previous versions</Button><Button variant="outline" size="sm" disabled={!versionHistory.data.has_more || !versionHistory.data.next_cursor || versionHistory.isFetching} onClick={() => { const next = versionHistory.data?.next_cursor; if (next) { setVersionCursors(current => [...current.slice(0, versionPage + 1), next]); setVersionPage(versionPage + 1); } }}>Older versions</Button></nav>}
              {versionHistory.data && !versionHistory.data.results.length && versionPage === 0 && (
                <p>
                  Upload the first version before registering this document.
                </p>
              )}
            </TabsContent>
            <TabsContent
              value="registry"
              className="space-y-4"
              aria-labelledby={undefined}
              aria-label="Correspondence"
            >
              <div className="rounded-xl border p-5">
                {d.registry ? (
                  <DocumentFields
                    label="Correspondence details"
                    fields={Object.entries({
                      "Correspondence type": readable(d.registry.direction),
                      "Assigned officer":
                        d.registry.assigned_to_name || "Unassigned",
                      "Assigned department":
                        d.registry.assigned_department || "Not set",
                      "Response due": date(d.registry.due_date),
                      "Dispatch date": date(d.registry.dispatched_at),
                      "Completion date": date(d.registry.completed_at),
                      "Response document":
                        d.registry.response_document_label || "Not linked",
                      "Dispatch method":
                        d.registry.dispatch_method || "Not set",
                      "Dispatch reference":
                        d.registry.dispatch_reference || "Not set",
                    })}
                  />
                ) : (
                  <p>
                    This document has not been entered in a correspondence
                    register.
                  </p>
                )}
              </div>
              {d.can_edit &&
                mutable &&
                hasPermission(user, "SL_Records.register_document") && (
                  <div className="flex flex-wrap gap-2">
                    {[
                      "route",
                      ...(d.registry?.direction === "outgoing"
                        ? ["dispatch"]
                        : []),
                      "complete",
                    ].map((value) => (
                      <Button
                        key={value}
                        variant="outline"
                        onClick={() => {
                          openAction("registry");
                          setRegistry((old) => ({ ...old, action: value }));
                        }}
                      >
                        {value === "route"
                          ? "Assign correspondence"
                          : value === "dispatch"
                            ? "Record dispatch"
                            : "Complete correspondence"}
                      </Button>
                    ))}
                  </div>
                )}
            </TabsContent>
            <TabsContent
              value="links"
              className="space-y-3"
              aria-labelledby={undefined}
              aria-label="Links"
            >
              <DocumentPager
                label="Linked work"
                items={d.links.map((l) => (
                  <DocumentSection
                    key={l.id}
                    title={
                      l.project_label ||
                      l.task_label ||
                      l.milestone_label ||
                      l.issue_label ||
                      "Linked work"
                    }
                    summary={
                      l.purpose || "A project, task or related work item."
                    }
                    label="View linked item"
                  >
                    <div
                      key={l.id}
                      className="flex flex-wrap gap-3 rounded-xl border p-4"
                    >
                      {l.project_id && (
                        <Link
                          className="text-primary underline"
                          href={`/projects/${l.project_id}`}
                        >
                          {l.project_label || "Project"}
                        </Link>
                      )}
                      {l.task_id && (
                        <Link
                          className="text-primary underline"
                          href={`/projects/tasks/${l.task_id}`}
                        >
                          {l.task_label || "Task"}
                        </Link>
                      )}
                      {l.milestone_id && (
                        <span>{l.milestone_label || "Milestone"}</span>
                      )}
                      {l.issue_id && <span>{l.issue_label || "Issue"}</span>}
                      <span>{l.purpose}</span>
                      {d.can_edit && mutable && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            if (
                              !window.confirm(
                                "Remove this association? The repository document and all files will be retained.",
                              )
                            )
                              return;
                            try {
                              await recordsApi(
                                token,
                                `documents/${id}/links/${l.id}/`,
                                "DELETE",
                              );
                              await refresh();
                            } catch (error) {
                              toast({
                                title: "Link could not be removed",
                                description: (error as Error).message,
                                variant: "destructive",
                              });
                            }
                          }}
                        >
                          Unlink
                        </Button>
                      )}
                    </div>
                  </DocumentSection>
                ))}
              />
              {!d.links.length && (
                <p>No project, task, milestone or issue links.</p>
              )}
            </TabsContent>
            <TabsContent
              value="protection"
              className="space-y-4"
              aria-labelledby={undefined}
              aria-label="Access & holds"
            ><DocumentSection title="Access & holds" label="Manage access & holds" summary={`${d.legal_hold ? "A legal hold is active. " : ""}Review who can use this document and manage legal holds.`}>
              {hasPermission(user, "SL_Records.dispose_document") && (
                <Button
                  variant="outline"
                  onClick={async () => {
                    try {
                      await downloadRecord(
                        token,
                        `/api/records/documents/${id}/disposition-report/`,
                        `record-${id}-disposition-evidence.json`,
                      );
                    } catch (error) {
                      toast({
                        title: "Evidence export failed",
                        description: (error as Error).message,
                        variant: "destructive",
                      });
                    }
                  }}
                >
                  Download disposition record
                </Button>
              )}

              {hasPermission(user, "SL_Records.manage_document_access") && (
                <DocumentSection
                  title="Check a person's access"
                  summary="Find out whether a person can view or edit this document."
                  label="Check access"
                >
                  {" "}
                  <div className="space-y-3 rounded-lg border p-4">
                    <h3 className="font-semibold">
                      Why can this person access this document?
                    </h3>
                    <SearchChoice
                      kind="user"
                      label="Organization user"
                      value={explainUser}
                      onChange={setExplainUser}
                    />
                    {accessExplanation.isError && (
                      <p role="alert">{accessExplanation.error.message}</p>
                    )}
                    {accessExplanation.data && (
                      <div className="text-sm">
                        <p>
                          {accessExplanation.data.user}:{" "}
                          {accessExplanation.data.can_view
                            ? "Can view"
                            : "Cannot view"}
                          ;{" "}
                          {accessExplanation.data.can_edit
                            ? "editor access"
                            : "no editor access"}
                          .
                        </p>
                        <ul className="list-inside list-disc">
                          {accessExplanation.data.bases.map((basis, index) => (
                            <li key={index}>{basis}</li>
                          ))}
                        </ul>
                        <p>{accessExplanation.data.note}</p>
                      </div>
                    )}
                  </div>
                </DocumentSection>
              )}

              {d.access_summary && (
                <DocumentSection
                  title="Who can access this document"
                  summary={`Owner: ${d.access_summary.owner}. Custodian: ${d.access_summary.custodian || "Not assigned"}.`}
                  label="View access details"
                >
                  {" "}
                  <div className="rounded-lg border p-4 text-sm">
                    <h3 className="font-semibold">How access is granted</h3>
                    <p>
                      Owner: {d.access_summary.owner}. Custodian:{" "}
                      {d.access_summary.custodian || "Not assigned"}.
                    </p>
                    <p>
                      {d.confidentiality === "internal"
                        ? d.access_summary.sharing
                        : "Only people with permission can view confidential or restricted documents."}
                    </p>
                    <p>{d.access_summary.note}</p>
                  </div>
                </DocumentSection>
              )}
              <div className="flex flex-wrap gap-2">
                {hasPermission(user, "SL_Records.manage_legal_hold") &&
                  d.record_status !== "disposed" && (
                    <>
                      <Button
                        variant="outline"
                        onClick={() => openAction("hold")}
                      >
                        Place legal hold
                      </Button>
                      {d.legal_hold && (
                        <Button
                          variant="outline"
                          onClick={() => openAction("release-hold")}
                        >
                          Release legal hold
                        </Button>
                      )}
                    </>
                  )}
                {hasPermission(user, "SL_Records.manage_document_access") && (
                  <>
                    <Button
                      variant="outline"
                      onClick={() => openAction("grant-access")}
                    >
                      Grant access
                    </Button>
                    <Button
                      variant="outline"
                      onClick={() => openAction("revoke-access")}
                    >
                      Revoke access
                    </Button>
                  </>
                )}
              </div>
              <DocumentPager
                label="Legal holds"
                empty="No legal holds have been recorded."
                items={d.holds.map((h) => (
                  <DocumentSection
                    key={h.id}
                    title={
                      h.released_at
                        ? "Released legal hold"
                        : "Active legal hold"
                    }
                    summary={h.reason}
                    label="View hold details"
                  >
                    <div key={h.id} className="rounded-lg border p-4">
                      <p>{h.reason}</p>
                      <p className="text-sm text-muted-foreground">
                        Placed {date(h.placed_at)} ·{" "}
                        {h.released_at
                          ? `Released ${date(h.released_at)}`
                          : "Active"}
                      </p>
                    </div>
                  </DocumentSection>
                ))}
              />
              <DocumentPager
                label="People with access"
                pageSize={3}
                empty="No individual access grants have been recorded."
                items={d.access.map((a) => (
                  <p key={a.id}>
                    {userChoices.find((u) => u.value === a.user_id)?.label ||
                      a.user__username ||
                      "Former organization member"}
                    : {a.can_edit ? "Editor" : "Reader"}
                  </p>
                ))}
              />
</DocumentSection>            </TabsContent>
            <TabsContent value="history">
              <DocumentHistory
                key={id}
                document={d}
                onReviewChecks={() => setTab("versions")}
                isActive={isActive && activeTab === "history"}
                canViewRecord={
                  hasPermission(user, "Platform_Core.view_tenant_audit_logs") ||
                  hasPermission(user, "Platform_Core.view_global_audit_logs")
                }
              />
            </TabsContent>
          </Tabs>
        </section>
      </div>
      {d.can_edit &&
        currentFile &&
        /\.(docx|xlsx|pptx)$/i.test(currentFile.original_name) && (
          <OfficeEditor
            documentId={d.id}
            fileName={currentFile.original_name}
            canStart={mutable && !d.legal_hold}
            refresh={() => query.refetch()}
            open={officeOpen}
            onOpenChange={setOfficeOpen}
            hideTrigger
          />
        )}
      <PDFPreviewDialog
        title={preview?.original_name || "Document"}
        url={preview?.download_url || ""}
        token={token}
        open={!!preview && isActive}
        onOpenChange={(open) => {
          if (!open) setPreview(null);
        }}
        onDownload={() => {
          if (preview)
            void downloadRecord(
              token,
              preview.download_url,
              preview.original_name,
            ).catch((error) =>
              toast({
                title: "Download failed",
                description: (error as Error).message,
                variant: "destructive",
              }),
            );
        }}
      />
      <SignatureRequestDialog open={signingOpen && isActive} onOpenChange={setSigningOpen} title={d.title} recordId={d.id} version={d.current_version} onRequested={() => query.refetch()}/>
      <Dialog
        dirtyTracking="caller"
        open={!!action && isActive}
        onOpenChange={(value) => {
          if (!value && !busy && canClose()) setAction("");
        }}
      >
        <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {actionLabels[action] || readable(action)}
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={submit} className="space-y-4">
            {action === "archive" && <p className="text-sm text-muted-foreground">Archiving keeps this official record for reference and retention. It does not compress, delete or move the original file, and it does not free storage space.</p>}
            <ErrorSummary
              error={formError}
              onField={(key) => {
                if (key === "file_inspection") {
                  setAction("");
                  setTab("versions");
                } else if (action !== "edit")
                  openAction(key === "file" ? "version" : "edit");
              }}
            />
            {action === "edit" &&
              formError instanceof Error &&
              /changed|reload/i.test(formError.message) && (
                <div className="rounded-lg border p-3 text-sm">
                  <p>
                    Your unsaved entries are still in this form. Review or copy
                    them before replacing them with the latest document.
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={async () => {
                      if (
                        !window.confirm(
                          "Replace these unsaved entries with the latest saved document?",
                        )
                      )
                        return;
                      const latest = await query.refetch();
                      if (latest.data) openAction("edit", latest.data);
                    }}
                  >
                    Load latest saved details
                  </Button>
                </div>
              )}
            {action === "version" && (
              <>
                <label className={labelClass}>
                  New file
                  <Input
                    required
                    type="file"
                    name="file"
                    onChange={(e) => setFile(e.target.files?.[0] || null)}
                  />
                </label>
                <FileFeedback file={file} progress={busy ? progress : null} />
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={signed}
                    onChange={(e) => setSigned(e.target.checked)}
                  />
                  This is an uploaded signed copy (signature not verified)
                </label>
                <p className="text-sm text-muted-foreground">
                  Earlier files remain available in version history. A new
                  version requires approval again.
                </p>
              </>
            )}
            {action === "edit" && (
              <div className="grid gap-4 md:grid-cols-2">
                {[
                  "title",
                  "description",
                  "department",
                  "business_function",
                  "document_type",
                  "subject",
                  "originator",
                  "sender",
                  "recipient",
                  "document_date",
                  "received_date",
                  "review_date",
                ].map((key) => (
                  <label className={labelClass} key={key}>
                    {readable(key)}
                    {editRequirements[key] ? " *" : ""}
                    <Input
                      name={key}
                      required={key === "title"}
                      type={key.endsWith("date") ? "date" : "text"}
                      value={edit[key] || ""}
                      onChange={(e) =>
                        setEdit((v) => ({ ...v, [key]: e.target.value }))
                      }
                    />
                    <FieldError error={formError} name={key} />
                  </label>
                ))}
                <label className={labelClass}>
                  Keywords (comma separated)
                  <Input
                    value={edit.keywords || ""}
                    onChange={(e) =>
                      setEdit((v) => ({ ...v, keywords: e.target.value }))
                    }
                  />
                </label>
                <div className="space-y-2">
                  <SearchChoice
                    kind="document"
                    label="Add related document"
                    exclude={id}
                    onChange={(value) => {
                      if (value)
                        setEdit((old) => ({
                          ...old,
                          related_documents: [
                            ...new Set([
                              ...(old.related_documents || "")
                                .split(",")
                                .map((v) => v.trim())
                                .filter(Boolean),
                              value,
                            ]),
                          ].join(","),
                        }));
                    }}
                  />
                  {(edit.related_documents || "")
                    .split(",")
                    .map((v) => v.trim())
                    .filter(Boolean)
                    .map((value) => (
                      <div
                        key={value}
                        className="flex items-center justify-between gap-2 text-sm"
                      >
                        <SearchChoice
                          kind="document"
                          label="Related document"
                          value={value}
                          onChange={(next) =>
                            setEdit((old) => ({
                              ...old,
                              related_documents: (old.related_documents || "")
                                .split(",")
                                .map((v) => v.trim())
                                .map((v) => (v === value ? next : v))
                                .filter(Boolean)
                                .join(","),
                            }))
                          }
                        />
                      </div>
                    ))}
                </div>
                {hasPermission(
                  user,
                  "SL_Records.manage_record_configuration",
                ) && (
                  <>
                    <Pick
                      label="Data class"
                      value={edit.data_class}
                      onChange={(v) => {
                        if (
                          Object.keys(metadata).length &&
                          !window.confirm(
                            "Change the template? Only shared metadata fields will be kept.",
                          )
                        )
                          return;
                        setEdit((d) => ({ ...d, data_class: v }));
                      }}
                      choices={choices("data-classes")}
                    />
                    <Pick
                      label="Classification"
                      value={edit.classification}
                      onChange={(v) =>
                        setEdit((d) => ({ ...d, classification: v }))
                      }
                      choices={choices("classifications")}
                    />
                  </>
                )}
                <Pick
                  label="Confidentiality"
                  optional={false}
                  value={edit.confidentiality}
                  onChange={(v) =>
                    setEdit((d) => ({ ...d, confidentiality: v }))
                  }
                  choices={(edit.role_restricted === "true" ? ["restricted"] : ["internal", "confidential", "restricted"]).map(
                    (v) => ({ value: v, label: readable(v) }),
                  )}
                />
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" checked={edit.role_restricted === "true"} onChange={(e) => setEdit((d) => ({ ...d, role_restricted: String(e.target.checked), ...(e.target.checked ? { confidentiality: "restricted" } : {}) }))} />
                  <span><strong>Limit to roles with classified document permission</strong><br /><span className="text-muted-foreground">The selected role must have the classified document permission, including for administrators.</span></span>
                </label>
                <Pick
                  label="Branch"
                  value={edit.branch}
                  onChange={(v) => setEdit((d) => ({ ...d, branch: v }))}
                  choices={choices("branches")}
                />
                <Pick
                  label="Owner"
                  optional={false}
                  value={edit.owner}
                  onChange={(v) => setEdit((d) => ({ ...d, owner: v }))}
                  choices={userChoices}
                />
                <Pick
                  label="Custodian"
                  value={edit.custodian}
                  onChange={(v) => setEdit((d) => ({ ...d, custodian: v }))}
                  choices={userChoices}
                />
                <Pick
                  label="Retention schedule"
                  value={edit.retention_schedule}
                  onChange={(v) =>
                    setEdit((d) => ({ ...d, retention_schedule: v }))
                  }
                  choices={choices("retention-schedules")}
                />
                <SearchChoice
                  kind="document"
                  label="Parent document"
                  exclude={id}
                  value={edit.parent}
                  onChange={(value) =>
                    setEdit((old) => ({ ...old, parent: value }))
                  }
                />
                <MetadataInputs
                  fields={effectiveClass ? selectedTemplate.data || [] : []}
                  values={metadata}
                  onChange={setMetadata}
                  error={formError}
                />
              </div>
            )}
            {action === "registry" && (
              <div className="grid gap-4 md:grid-cols-2">
                <p className="text-sm text-muted-foreground md:col-span-2">
                  Assignment notifies an officer. Dispatch records delivery
                  evidence and does not send the file. Completion closes the
                  response work. These do not register or declare the document.
                </p>
                <Pick
                  label="Register"
                  optional={false}
                  value={registry.direction}
                  onChange={(v) => setRegistry((d) => ({ ...d, direction: v }))}
                  choices={["incoming", "outgoing", "internal"].map((v) => ({
                    value: v,
                    label: readable(v),
                  }))}
                />
                <Pick
                  label="Action"
                  optional={false}
                  value={registry.action || "route"}
                  onChange={(v) => setRegistry((d) => ({ ...d, action: v }))}
                  choices={["route", "dispatch", "complete"].map((v) => ({
                    value: v,
                    label: readable(v),
                  }))}
                />
                <Pick
                  label="Assigned officer"
                  value={registry.assigned_to}
                  onChange={(v) =>
                    setRegistry((d) => ({ ...d, assigned_to: v }))
                  }
                  choices={userChoices}
                />
                <label className={labelClass}>
                  Assigned department
                  <Input
                    value={registry.assigned_department || ""}
                    onChange={(e) =>
                      setRegistry((d) => ({
                        ...d,
                        assigned_department: e.target.value,
                      }))
                    }
                  />
                </label>
                {registry.action === "dispatch" && (
                  <>
                    <label className={labelClass}>
                      Dispatch method
                      <Input
                        name="dispatch_method"
                        placeholder="Email, courier, hand delivery..."
                        value={registry.dispatch_method || ""}
                        onChange={(event) =>
                          setRegistry((old) => ({
                            ...old,
                            dispatch_method: event.target.value,
                          }))
                        }
                      />
                    </label>
                    <label className={labelClass}>
                      Dispatch evidence / tracking reference
                      <Input
                        name="dispatch_reference"
                        value={registry.dispatch_reference || ""}
                        onChange={(event) =>
                          setRegistry((old) => ({
                            ...old,
                            dispatch_reference: event.target.value,
                          }))
                        }
                      />
                    </label>
                  </>
                )}
                {registry.action === "complete" && (
                  <SearchChoice
                    kind="document"
                    label="Response document (optional)"
                    exclude={id}
                    value={registry.response_document}
                    onChange={(value) =>
                      setRegistry((old) => ({
                        ...old,
                        response_document: value,
                      }))
                    }
                  />
                )}
                <label className={labelClass}>
                  Response due
                  <Input
                    type="date"
                    value={registry.due_date || ""}
                    onChange={(e) =>
                      setRegistry((d) => ({ ...d, due_date: e.target.value }))
                    }
                  />
                </label>
              </div>
            )}
            {action === "link" && (
              <div className="grid gap-4 md:grid-cols-2">
                <SearchChoice
                  kind="project"
                  label="Project"
                  value={link.project}
                  onChange={(value) =>
                    setLink((old) => ({
                      ...old,
                      project: value,
                      task: "",
                      milestone: "",
                    }))
                  }
                />
                <SearchChoice
                  kind="task"
                  label="Task"
                  value={link.task}
                  project={link.project}
                  onChange={(value) =>
                    setLink((old) => ({ ...old, task: value }))
                  }
                />
                <SearchChoice
                  kind="milestone"
                  label="Milestone"
                  value={link.milestone}
                  project={link.project}
                  onChange={(value) =>
                    setLink((old) => ({ ...old, milestone: value }))
                  }
                />
                <SearchChoice
                  kind="issue"
                  label="Issue"
                  value={link.issue}
                  onChange={(value) =>
                    setLink((old) => ({ ...old, issue: value }))
                  }
                />
                <label className={labelClass}>
                  Purpose / deliverable
                  <Input
                    value={link.purpose || ""}
                    onChange={(e) =>
                      setLink((d) => ({ ...d, purpose: e.target.value }))
                    }
                  />
                </label>
              </div>
            )}
            {["grant-access", "revoke-access"].includes(action) && (
              <>
                <Pick
                  label="Organization user"
                  value={targetUser}
                  onChange={setTargetUser}
                  choices={
                    action === "revoke-access"
                      ? d.access.map((grant) => ({
                          value: grant.user_id,
                          label:
                            grant.user__username ||
                            userChoices.find(
                              (item) => item.value === grant.user_id,
                            )?.label ||
                            "Former organization member",
                        }))
                      : userChoices
                  }
                />
                {action === "grant-access" && (
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={editAccess}
                      onChange={(e) => setEditAccess(e.target.checked)}
                    />
                    Allow editing with the records editor permission
                  </label>
                )}
              </>
            )}
            {action === "release-hold" && (
              <Pick
                label="Active legal hold"
                value={holdId}
                onChange={setHoldId}
                choices={d.holds
                  .filter((h) => !h.released_at)
                  .map((h) => ({ value: h.id, label: h.reason }))}
              />
            )}
            {action === "publish" && (
              <p className="rounded-lg border p-3 text-sm">
                This marks the approved version as published internally. It does
                not publish the file to the internet.
              </p>
            )}
            {action === "declare" && (
              <p>
                Declaration locks version {d.current_version}, its metadata and
                the recorded retention policy as an official record.
              </p>
            )}
            {action.includes("disposition") && (
              <p>
                Downloads will be blocked after approval. Physical file
                destruction is not performed. Disposition requires an expired
                retention schedule, no active legal hold, and approval from a
                different authorized officer.
              </p>
            )}
            <label className={labelClass}>
              Reason / change description
              <Textarea
                required
                name="reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <div className="flex flex-wrap justify-end gap-2 border-t pt-4">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  if (!busy && canClose()) setAction("");
                }}
              >
                Cancel
              </Button>
              <Button
                disabled={
                  busy ||
                  (action === "edit" && selectedTemplate.isFetching) ||
                  (action === "version" &&
                    !!file &&
                    (!file.size || file.size > 20 * 1024 * 1024))
                }
              >
                {busy ? "Saving..." : actionLabels[action] || "Save changes"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
