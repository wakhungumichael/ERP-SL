import { useWorkspaceTab } from "@/context/workspace-context";
import { useEffect, useState, useRef } from "react";
import { RepositoryToolbar } from "./repository-toolbar";
import { BatchCapture } from "./batch-capture";
import { ScanDocument } from "./scan";
import { CaptureProfilePicker } from "./capture-profile-picker";
import { FilePlanExplorer, QuickInspector } from "./explorer";
import { RecordFilePreview } from "./file-preview";
import { PanelLeft, MoreHorizontal } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  ErrorSummary,
  FileFeedback,
  SearchChoice,
  compatibleMetadata,
  useDebounced,
  useUnsavedWarning,
} from "./experience";
import { useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Clock3,
  FileCheck2,
  FolderOpen,
  Inbox,
  Plus,
  Search,
  ShieldCheck,
} from "lucide-react";
import { ERPListingScope } from "@/components/erp/listing/listing-scope";
import {
  ERPDataTable,
  type ERPTableColumn,
} from "@/components/erp/listing/data-table";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Link, useLocation, useSearch } from "wouter";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import { hasPermission } from "@/lib/permissions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import {
  Config,
  Field,
  MetadataInputs,
  FieldError,
  Pick,
  RecordDocument,
  RecordStatus,
  date,
  classificationDataClass,
  classificationLabel,
  standardRequirements,
  downloadRecord,
  labelClass,
  readable,
  recordsApi,
  useRecords,
} from "./shared";

type Register = {
  count: number;
  next: string | null;
  previous: string | null;
  results: RecordDocument[];
  facets: Record<string, Array<Record<string, string | number>>>;
  summary: Record<string, number>;
};
function registryState(document: RecordDocument) {
  if (document.registry?.completed_at) return "completed";
  if (
    document.registry?.due_date &&
    document.registry.due_date < new Date().toLocaleDateString("en-CA")
  )
    return "overdue";
  return document.registry?.assigned_to ||
    document.registry?.assigned_department
    ? "assigned"
    : "pending";
}
export default function RecordsWorkspace({
  registry = false,
}: {
  registry?: boolean;
}) {
  const isActive = useWorkspaceTab()?.active !== false;
  const { token, user } = useAuth();
  const { toast } = useToast();
  const client = useQueryClient();
  const routeSearch = useSearch();
  const [pageSize, setPageSize] = useState(() =>
    Math.min(
      100,
      Math.max(
        1,
        Number(new URLSearchParams(routeSearch).get("page_size")) || 25,
      ),
    ),
  );
  const [selectedIds, setSelectedIds] = useState<Array<number | string>>([]);
  const [saveOpen, setSaveOpen] = useState(false);
  const preferenceKey = `records-layout:${user?.id}:${user?.organization_id}:${registry ? "registry" : "repository"}`;
  const treePreferenceKey = `${preferenceKey}${registry ? ":explorer-v2" : ""}`;
  const [treeOpen, setTreeOpen] = useState(() => {
    try {
      const value = localStorage.getItem(treePreferenceKey);
      return value === null
        ? !registry && window.matchMedia("(min-width: 1024px)").matches
        : value === "true";
    } catch {
      return true;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(treePreferenceKey, String(treeOpen));
    } catch {}
  }, [treePreferenceKey, treeOpen]);
  const [inspectId, setInspectId] = useState<number | null>(null);
  const [, navigate] = useLocation();
  const initialParams = new URLSearchParams(routeSearch);
  const [filters, setFilters] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      [...initialParams].filter(
        ([key]) => !["page", "page_size"].includes(key),
      ),
    ),
  );
  const [page, setPage] = useState(() =>
    Math.max(1, Number(initialParams.get("page")) || 1),
  );
  const [formError, setFormError] = useState<unknown>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const debouncedFilters = useDebounced(filters);
  const seenSearch = useRef(routeSearch);
  const pendingSearch = useRef<string | null>(null);
  useEffect(() => {
    if (!isActive) return;
    if (routeSearch !== seenSearch.current) {
      seenSearch.current = routeSearch;
      if (routeSearch !== pendingSearch.current) {
        const incoming = new URLSearchParams(routeSearch);
        setFilters(
          Object.fromEntries(
            [...incoming].filter(
              ([key]) => !["page", "page_size"].includes(key),
            ),
          ),
        );
        setPage(Math.max(1, Number(incoming.get("page")) || 1));
        setPageSize(
          Math.min(100, Math.max(1, Number(incoming.get("page_size")) || 25)),
        );
        pendingSearch.current = null;
        return;
      }
      pendingSearch.current = null;
    }
    const params = new URLSearchParams(
      Object.fromEntries(
        Object.entries(filters).filter(([, value]) => !!value),
      ),
    );
    params.set("page", String(page));
    params.set("page_size", String(pageSize));
    if (routeSearch === params.toString()) return;
    pendingSearch.current = params.toString();
    navigate(`${registry ? "/records/registry" : "/records"}?${params}`, {
      replace: true,
    });
  }, [filters, page, pageSize, registry, navigate, isActive, routeSearch]);
  const returnPath = `${registry ? "/records/registry" : "/records"}?${new URLSearchParams({ ...filters, page: String(page), page_size: String(pageSize) })}`;
  const documentPath = (id: number) =>
    `/records/${id}?return=${encodeURIComponent(returnPath)}`;
  const [saveName, setSaveName] = useState("");
  const [open, setOpen] = useState(
    () => initialParams.get("capture") === "upload",
  );
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({
    title: "",
    confidentiality: "internal",
  });
  const [metadata, setMetadata] = useState<Record<string, unknown>>({});
  const [file, setFile] = useState<File | null>(null);
  const [createText, setCreateText] = useState(false);
  const [textContent, setTextContent] = useState("");
  const canClose = useUnsavedWarning(
    open &&
      (JSON.stringify(draft) !==
        JSON.stringify({ title: "", confidentiality: "internal" }) ||
        !!file ||
        !!textContent ||
        Object.keys(metadata).length > 0),
  );
  const [metadataFilter, setMetadataFilter] = useState("");
  const config = useRecords<Config>(
    `configuration/?exclude=classifications${draft.classification ? `&classification=${draft.classification}` : ""}`,
  );
  const effectiveClass =
    draft.data_class ||
    classificationDataClass(config.data, draft.classification);
  const fields = useRecords<Field[]>(
    `templates/${effectiveClass}/`,
    !!effectiveClass,
  );
  const results = useRecords<Register>(
    `documents/?${new URLSearchParams({ ...debouncedFilters, ...(registry ? { registry: "true" } : {}), page: String(page), page_size: String(pageSize) })}`,
  );
  const location = useRecords<{ path?: Array<{ id: number; name: string }> }>(
    `file-plan/?selected=${filters.classification || ""}`,
    !!filters.classification,
  );
  const saved =
    useRecords<
      Array<{ id: number; name: string; filters: Record<string, string> }>
    >("saved-searches/");
  const setFilter = (key: string, value: string) => {
    setPage(1);
    setFilters((old) => ({ ...old, [key]: value }));
  };
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setFormError(null);
    setProgress(0);
    try {
      const payload = {
        ...draft,
        role_restricted: draft.role_restricted === "true",
        direction:
          draft.direction ||
          (registry ? filters.direction || "incoming" : undefined),
        metadata,
        keywords: (draft.keywords || "")
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean),
        data_class: draft.data_class ? Number(draft.data_class) : null,
        classification: draft.classification
          ? Number(draft.classification)
          : null,
        branch: draft.branch ? Number(draft.branch) : null,
        custodian: draft.custodian ? Number(draft.custodian) : null,
        retention_schedule: draft.retention_schedule
          ? Number(draft.retention_schedule)
          : null,
        document_date: draft.document_date || null,
        received_date: draft.received_date || null,
        review_date: draft.review_date || null,
      };
      const form = new FormData();
      form.set("data", JSON.stringify(payload));
      if (createText) {
        if (!textContent.trim()) throw new Error("Enter the document text before saving.");
        if (new TextEncoder().encode(textContent).length > 2 * 1024 * 1024) throw new Error("Text must be 2 MiB or smaller.");
        const name = (draft.title.trim().replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").slice(0, 200) || "document") + ".txt";
        form.set("file", new File([textContent], name, { type: "text/plain;charset=utf-8" }));
      } else if (file) form.set("file", file);
      const document = await recordsApi<RecordDocument>(
        token,
        "documents/",
        "POST",
        form,
        setProgress,
      );
      setOpen(false);
      setDraft({ title: "", confidentiality: "internal" });
      setMetadata({});
      setFile(null);
      setTextContent("");
      setCreateText(false);
      await client.invalidateQueries({ queryKey: ["records"] });
      navigate(documentPath(document.id));
    } catch (error) {
      setFormError(error);
      toast({
        title: "Document capture failed",
        description: (error as Error).message,
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  }
  const requirements = standardRequirements(config.data, effectiveClass);
  useEffect(() => {
    if (fields.data) setMetadata((old) => compatibleMetadata(fields.data, old));
  }, [fields.data]);
  const rows = results.data?.results || [];
  const summary = results.data?.summary || {};
  const count = results.data?.count || 0;
  const activeFilters = Object.values(filters).filter(Boolean).length;
  const currentView = registry
    ? filters.overdue === "true"
      ? "overdue"
      : filters.pending === "true"
        ? "pending"
        : filters.completed === "true"
          ? "completed"
          : "all"
    : filters.record_status || (filters.mine === "true" ? "mine" : "all");
  const changeView = (value: string) => {
    setPage(1);
    setFilters((old) =>
      registry
        ? {
            ...old,
            pending: value === "pending" ? "true" : "",
            overdue: value === "overdue" ? "true" : "",
            completed: value === "completed" ? "true" : "",
          }
        : {
            ...old,
            mine: value === "mine" ? "true" : "",
            record_status: ["all", "mine"].includes(value) ? "" : value,
          },
    );
  };
  const columns: ERPTableColumn<RecordDocument>[] = registry
    ? [
        {
          key: "reference",
          label: "Reference",
          sortKey: "reference",
          cellClassName: "records-registry-reference",
          render: (d) => (
            <Link
              href={documentPath(d.id)}
              onClick={(event) => event.stopPropagation()}
            >
              {d.reference}
            </Link>
          ),
        },
        {
          key: "subject",
          label: "Subject",
          sortKey: "title",
          cellClassName: "records-registry-subject",
          render: (d) => (
            <Link
              href={documentPath(d.id)}
              onClick={(event) => event.stopPropagation()}
            >
              {d.title}
            </Link>
          ),
        },
        {
          key: "department",
          label: "Assigned to",
          render: (d) => (
            <div>
              {d.registry?.assigned_to_name ||
                d.registry?.assigned_department ||
                d.department ||
                "Unassigned"}
              {d.registry?.assigned_to_name &&
                (d.registry.assigned_department || d.department) && (
                  <p className="text-xs text-muted-foreground">
                    {d.registry.assigned_department || d.department}
                  </p>
                )}
            </div>
          ),
        },
        {
          key: "due",
          label: "Due date",
          sortKey: "registry__due_date",
          render: (d) => (
            <span
              className={
                registryState(d) === "overdue" ? "text-destructive" : ""
              }
            >
              {d.registry?.due_date
                ? new Intl.DateTimeFormat("en-GB", {
                    day: "numeric",
                    month: "short",
                  }).format(new Date(`${d.registry.due_date}T00:00:00`))
                : "Not set"}
            </span>
          ),
        },
        {
          key: "response",
          label: "Status",
          render: (d) => (
            <span
              className={`records-registry-state records-registry-state-${registryState(d)}`}
            >
              {readable(registryState(d))}
            </span>
          ),
        },
        {
          key: "direction",
          label: "Direction",
          render: (d) => (
            <RecordStatus value={d.registry?.direction || "unregistered"} />
          ),
        },
        {
          key: "record",
          label: "Record status",
          render: (d) => <RecordStatus value={d.record_status} />,
        },
      ]
    : [
        {
          key: "document",
          label: "Document name",
          sortKey: "title",
          cellClassName: "records-repository-name",
          render: (d) => (
            <div className="records-repository-file">
              <span
                className="records-repository-file-icon"
                aria-hidden="true"
              />
              <div className="min-w-0">
                <Link
                  href={documentPath(d.id)}
                  onClick={(event) => event.stopPropagation()}
                >
                  {d.title}
                </Link>
                <p>
                  {d.current_file_name?.includes(".")
                    ? d.current_file_name.split(".").pop()?.toUpperCase()
                    : "File"}{" "}
                  · v{d.current_version}.0
                </p>
              </div>
            </div>
          ),
        },
        {
          key: "reference",
          label: "Reference",
          sortKey: "reference",
          render: (d) => (
            <span className="records-repository-reference">{d.reference}</span>
          ),
        },
        {
          key: "status",
          label: "Record status",
          sortKey: "record_status",
          render: (d) => (
            <span
              className={`records-repository-status records-repository-status-${d.record_status}`}
            >
              {d.record_status === "record"
                ? "Official"
                : readable(d.record_status)}
            </span>
          ),
        },
        {
          key: "modified",
          label: "Modified",
          sortKey: "updated_at",
          render: (d) => (
            <time dateTime={d.updated_at} title={date(d.updated_at)}>
              {d.updated_at
                ? new Intl.DateTimeFormat("en-GB", {
                    day: "numeric",
                    month: "short",
                  }).format(new Date(d.updated_at))
                : "—"}
            </time>
          ),
        },
        {
          key: "classification",
          label: "Department / class",
          render: (d) => (
            <div>
              {d.department || "Unassigned"}
              <p className="text-xs text-muted-foreground">
                {d.data_class_name || d.classification_code || "No data class"}
              </p>
            </div>
          ),
        },
        {
          key: "workflow",
          label: "Approval status",
          render: (d) => d.workflow_status === "draft" ? <span className="text-sm text-muted-foreground">Not submitted</span> : <RecordStatus value={d.workflow_status} />,
        },
        {
          key: "version",
          label: "Version",
          render: (d) => `v${d.current_version}`,
        },
        {
          key: "protection",
          label: "Protection",
          render: (d) => (
            <div className="flex flex-wrap gap-1">
              <RecordStatus value={d.confidentiality} />
              {d.legal_hold && <Badge variant="destructive">Legal hold</Badge>}
            </div>
          ),
        },
      ];
  const metrics = registry
    ? [
        {
          label: "Correspondence",
          value: count,
          detail: "In the current search",
          icon: <Inbox className="h-4 w-4" />,
        },
        {
          label: "Pending response",
          value: summary.pending || 0,
          detail: "Awaiting action",
          icon: <Clock3 className="h-4 w-4" />,
        },
        {
          label: "Overdue",
          value: summary.overdue || 0,
          detail: "Past the response date",
          icon: <Clock3 className="h-4 w-4" />,
        },
        {
          label: "Completed",
          value: summary.completed || 0,
          detail: "Response closed",
          icon: <FileCheck2 className="h-4 w-4" />,
        },
      ]
    : [
        {
          label: "Documents",
          value: count,
          detail: "In the current search",
          icon: <FolderOpen className="h-4 w-4" />,
        },
        {
          label: "Awaiting approval",
          value: summary.in_review || 0,
          detail: "Reviews in progress",
          icon: <Clock3 className="h-4 w-4" />,
        },
        {
          label: "Declared / archived",
          value: summary.official || 0,
          detail: "Declared or archived",
          icon: <Archive className="h-4 w-4" />,
        },
        {
          label: "Legal holds",
          value: summary.on_hold || 0,
          detail: "Protected from disposition",
          icon: <ShieldCheck className="h-4 w-4" />,
        },
      ];
  // Selection belongs to the displayed page, including filter/sort changes.
  const rowIds = rows.map((row) => row.id).join(",");
  useEffect(
    () => setSelectedIds([]),
    [rowIds, page, pageSize, debouncedFilters],
  );
  const savedViews = (
    <>
      <h3 className="font-semibold">Saved views</h3>
      {(saved.data || []).map((item) => (
        <div key={item.id} className="flex items-center justify-between gap-2">
          <Button
            variant="ghost"
            className="min-w-0 justify-start truncate"
            onClick={() => {
              setFilters(item.filters);
              setPage(1);
            }}
          >
            {item.name}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Delete saved view ${item.name}`}
            onClick={async () => {
              try {
                await recordsApi(token, `saved-searches/${item.id}/`, "DELETE");
                await saved.refetch();
              } catch (error) {
                toast({
                  title: "Search could not be removed",
                  description: (error as Error).message,
                  variant: "destructive",
                });
              }
            }}
          >
            Delete
          </Button>
        </div>
      ))}
      {!saved.data?.length && (
        <p className="text-sm text-muted-foreground">No saved views yet.</p>
      )}
      <Button variant="outline" onClick={() => setSaveOpen(true)}>
        Save current view
      </Button>
    </>
  );
  const Toolbar = RepositoryToolbar;
  const exportPage = async () => {
    if (registry) {
      try {
        await downloadRecord(
          token,
          `/api/records/reports/registry/?${new URLSearchParams({ ...filters, download: "csv" })}`,
          "correspondence-register.csv",
        );
      } catch (error) {
        toast({
          title: "Export failed",
          description: (error as Error).message,
          variant: "destructive",
        });
      }
      return;
    }
    const values = selectedIds.length
      ? rows.filter((row) => selectedIds.includes(row.id))
      : rows;
    // Treat user-provided cells as text in spreadsheet applications.
    const cell = (value: unknown) =>
      '"' +
      String(value ?? "")
        .replace(/^[=+@\-\t\r]/, "'$&")
        .replace(/"/g, '""') +
      '"';
    const csv = [
      ["Document name", "Reference", "Status", "Modified"],
      ...values.map((d) => [
        d.title,
        d.reference,
        d.record_status,
        d.updated_at,
      ]),
    ]
      .map((row) => row.map(cell).join(","))
      .join("\r\n");
    const url = URL.createObjectURL(
      new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "documents.csv";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const viewTabs = (
    <Tabs
      value={currentView}
      onValueChange={changeView}
      className={!registry ? "records-repository-tabs" : undefined}
    >
      <TabsList className="h-auto max-w-full flex-wrap justify-start">
        {(registry
          ? [
              ["all", "All statuses"],
              ["pending", "Pending"],
              ["overdue", "Overdue"],
              ["completed", "Completed"],
            ]
          : [
              ["all", "All documents"],
              ["mine", "My documents"],
              ["draft", "Drafts"],
              ["record", "Official records"],
              ["archived", "Archived"],
            ]
        ).map(([value, label]) => (
          <TabsTrigger key={value} value={value}>
            {label}
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  );
  return (
    <ERPListingScope>
      <div
        className={`records-workspace records-repository min-w-0 space-y-4 ${registry ? `records-registry ${treeOpen ? "records-registry-exploring" : ""}` : ""}`}
      >
        <ERPWorkspacePage
          title={registry ? "Digital registry" : "Documents"}
          primaryAction={
            hasPermission(user, "SL_Records.add_document") ? (
              <div className="records-repository-capture-actions">
                <ScanDocument />
                <BatchCapture />
                <Button
                  className="records-repository-add"
                  aria-label={
                    registry ? "Register correspondence" : "Add document"
                  }
                  onClick={() => setOpen(true)}
                >
                  <Plus className="mr-2 h-4 w-4" />
                  {registry ? "Register correspondence" : "Add document"}
                </Button>
              </div>
            ) : undefined
          }
        >
          {registry && (
            <Tabs
              className="records-repository-tabs"
              value={filters.direction || "all"}
              onValueChange={(value) =>
                setFilter("direction", value === "all" ? "" : value)
              }
            >
              <TabsList className="h-auto flex-wrap">
                {[
                  ["all", "All correspondence"],
                  ["incoming", "Incoming"],
                  ["outgoing", "Outgoing"],
                  ["internal", "Internal"],
                ].map(([value, label]) => (
                  <TabsTrigger value={value} key={value}>
                    {label}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          )}
          {!registry && viewTabs}
          <div className="records-repository-workbench">
            <Toolbar
              label={
                registry ? "Digital registry controls" : "Repository controls"
              }
              exportLabel={registry ? "Export register" : "Export"}
              allowExport={registry ? true : undefined}
              statusSlot={
                registry ? (
                  <Pick label="Correspondence status" hideLabel optional={false} value={currentView}
                    onChange={changeView} choices={[
                      { value: "all", label: "All statuses" }, { value: "pending", label: "Pending" },
                      { value: "overdue", label: "Overdue" }, { value: "completed", label: "Completed" },
                    ]} />
                ) : undefined
              }
              savedViews={savedViews}
              onSaveSearch={() => setSaveOpen(true)}
              onExport={exportPage}
              selectedCount={selectedIds.length}
              searchSlot={
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                  <Input
                    className="h-9 pl-9"
                    aria-label={
                      registry ? "Search correspondence" : "Search documents"
                    }
                    placeholder={
                      registry
                        ? "Search reference or subject..."
                        : "Search documents..."
                    }
                    value={filters.q || ""}
                    onChange={(e) => setFilter("q", e.target.value)}
                  />
                </div>
              }
              filterSlot={
                <>
                  <div className="records-filter-header flex items-center justify-between">
                    <h3 className="font-semibold">
                      {registry ? "Correspondence filters" : "Document filters"}
                    </h3>
                    <div className="flex items-center gap-2">
                      <Badge variant="secondary">{activeFilters} active</Badge>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setFilters({});
                          setMetadataFilter("");
                          setPage(1);
                        }}
                      >
                        Clear filters
                      </Button>
                    </div>
                  </div>
                  {registry && (
                    <div className="records-filter-shortcuts border-b pb-3">
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={treeOpen}
                          onChange={(event) =>
                            setTreeOpen(event.target.checked)
                          }
                        />
                        Show file-plan explorer
                      </label>
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={!!filters.mine}
                          onChange={(event) => {
                            setFilters((old) => ({
                              ...old,
                              mine: event.target.checked ? "true" : "",
                              record_status: event.target.checked
                                ? "draft"
                                : "",
                            }));
                            setPage(1);
                          }}
                        />
                        My drafts
                      </label>
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={!!filters.assigned_to_me}
                          onChange={(event) =>
                            setFilter(
                              "assigned_to_me",
                              event.target.checked ? "true" : "",
                            )
                          }
                        />
                        Assigned correspondence
                      </label>
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={!!filters.review_due}
                          onChange={(event) =>
                            setFilter(
                              "review_due",
                              event.target.checked ? "true" : "",
                            )
                          }
                        />
                        Records due for review
                      </label>
                      <details className="text-sm">
                        <summary>Search summary</summary>
                        <dl className="mt-2 grid grid-cols-2 gap-2">
                          {metrics.map(({ label, value }) => (
                            <div key={label}>
                              <dt className="text-xs text-muted-foreground">
                                {label}
                              </dt>
                              <dd className="font-semibold">{value}</dd>
                            </div>
                          ))}
                        </dl>
                      </details>
                    </div>
                  )}
                  <div className="records-filter-fields">
                  <Pick
                    label="Saved search"
                    value=""
                    onChange={(value) => {
                      const search = saved.data?.find(
                        (item) => item.id === Number(value),
                      );
                      if (search) {
                        setFilters(search.filters);
                        setPage(1);
                      }
                    }}
                    choices={(saved.data || []).map((item) => ({
                      value: item.id,
                      label: item.name,
                    }))}
                  />
                  <Pick
                    label="Department"
                    value={filters.department}
                    onChange={(value) => setFilter("department", value)}
                    choices={(results.data?.facets.department || [])
                      .filter((item) => item.department)
                      .map((item) => ({
                        value: String(item.department),
                        label: String(item.department),
                      }))}
                  />
                  <Pick
                    label="Document template"
                    value={filters.data_class}
                    onChange={(value) => setFilter("data_class", value)}
                    choices={(config.data?.["data-classes"] || []).map(
                      (item) => ({ value: item.id, label: item.name }),
                    )}
                  />
                  <Pick
                    label="Approval status"
                    value={filters.workflow_status}
                    onChange={(value) => setFilter("workflow_status", value)}
                    choices={[
                      "draft",
                      "in_progress",
                      "approved",
                      "rejected",
                      "published",
                    ].map((value) => ({ value, label: readable(value) }))}
                  />
                  <SearchChoice
                    label="File plan location"
                    kind="classification"
                    source="file-plan"
                    value={filters.classification || ""}
                    onChange={(value) => setFilter("classification", value)}
                  />
                  {["project", "task", "milestone", "issue"].map((kind) => (
                    <SearchChoice
                      key={kind}
                      kind={kind}
                      label={readable(kind)}
                      value={filters[kind]}
                      onChange={(value) => setFilter(kind, value)}
                    />
                  ))}
                  <Pick
                    label="Date basis"
                    optional={false}
                    value={filters.date_basis || "created_at"}
                    onChange={(value) => setFilter("date_basis", value)}
                    choices={[
                      "created_at",
                      "document_date",
                      "received_date",
                      "registered_at",
                      "review_date",
                      "retention_due",
                    ].map((value) => ({ value, label: readable(value) }))}
                  />
                  <Pick
                    label="Record status"
                    value={filters.record_status}
                    onChange={(value) => setFilter("record_status", value)}
                    choices={[
                      "draft",
                      "registered",
                      "record",
                      "archived",
                      "disposition_pending",
                      "disposed",
                    ].map((value) => ({ value, label: readable(value) }))}
                  />
                  <Pick
                    label="Confidentiality"
                    value={filters.confidentiality}
                    onChange={(value) => setFilter("confidentiality", value)}
                    choices={["internal", "confidential", "restricted"].map(
                      (value) => ({ value, label: readable(value) }),
                    )}
                  />
                  <div className="records-filter-date-range grid grid-cols-2 gap-3">
                    {[
                      ["date_from", "From"],
                      ["date_to", "To"],
                    ].map(([key, label]) => (
                      <label key={key} className={labelClass}>
                        {label}
                        <Input
                          type="date"
                          value={filters[key] || ""}
                          onChange={(e) => setFilter(key, e.target.value)}
                        />
                      </label>
                    ))}
                  </div>
                  <Pick
                    label="Sort by"
                    value={
                      filters.ordering ||
                      (filters.q ? "relevance" : "-created_at")
                    }
                    optional={false}
                    onChange={(value) => setFilter("ordering", value)}
                    choices={[
                      { value: "relevance", label: "Search relevance" },
                      { value: "-created_at", label: "Newest first" },
                      { value: "created_at", label: "Oldest first" },
                      { value: "reference", label: "Reference" },
                      { value: "title", label: "Title" },
                    ]}
                  />
                  <Pick
                    label="Metadata attribute"
                    value={metadataFilter}
                    onChange={setMetadataFilter}
                    choices={(config.data?.descriptors || []).map((item) => ({
                      value: item.code || "",
                      label: item.name,
                    }))}
                  />
                  {metadataFilter && (
                    <label className={labelClass}>
                      Metadata value
                      <Input
                        value={filters[`metadata.${metadataFilter}`] || ""}
                        onChange={(e) =>
                          setFilter(
                            `metadata.${metadataFilter}`,
                            e.target.value,
                          )
                        }
                      />
                    </label>
                  )}
                  {registry && (
                    <Pick
                      label="Direction"
                      value={filters.direction}
                      onChange={(value) => setFilter("direction", value)}
                      choices={["incoming", "outgoing", "internal"].map(
                        (value) => ({ value, label: readable(value) }),
                      )}
                    />
                  )}
                  </div>
                </>
              }
            />
            {results.isError && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-muted/30 p-4 text-sm"
              >
                <span>{results.error.message}</span>
                <Button variant="outline" onClick={() => results.refetch()}>
                  Try again
                </Button>
              </div>
            )}
            <div className="records-repository-grid flex min-h-0 min-w-0 flex-col gap-4 lg:flex-row">
              {treeOpen && (
                <FilePlanExplorer
                  presentation={registry ? "default" : "repository"}
                  close={() => setTreeOpen(false)}
                  selected={filters.classification}
                  choose={(value) => {
                    setFilters((old) => ({
                      ...old,
                      classification: value,
                      include_descendants: value ? "true" : "",
                    }));
                    setPage(1);
                  }}
                />
              )}
              <div className="min-w-0 flex-1">
                <ERPPanel
                  className="records-repository-results"
                  title={
                    <span className="records-repository-path">
                      {!treeOpen && (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label="Expand file plan"
                          onClick={() => setTreeOpen(true)}
                        >
                          <PanelLeft size={16} />
                        </Button>
                      )}
                      {filters.classification
                        ? location.isLoading
                          ? "Loading location..."
                          : location.data?.path
                              ?.map((node) => node.name)
                              .join(" / ") || "Location unavailable"
                        : registry
                          ? "All correspondence"
                          : "All documents"}
                    </span>
                  }
                  actions={
                    <span
                      className={`text-xs text-muted-foreground ${!registry ? "hidden" : ""}`}
                    >
                      {count}{" "}
                      {registry
                        ? count === 1
                          ? "entry"
                          : "entries"
                        : count === 1
                          ? "document"
                          : "documents"}
                    </span>
                  }
                >
                  <ERPDataTable
                    server
                    columns={columns}
                    ordering={filters.ordering || "-created_at"}
                    onOrdering={(value) => setFilter("ordering", value)}
                    preferenceKey={`${preferenceKey}:columns${registry ? ":registry-v2" : ":reference-v3"}`}
                    label={registry ? "Correspondence register" : "Documents"}
                    hiddenByDefault={
                      registry
                        ? ["direction", "record"]
                        : [
                            "classification",
                            "version",
                            "protection",
                          ]
                    }
                    selectedIds={registry ? undefined : selectedIds}
                    onToggleSelected={
                      registry
                        ? undefined
                        : (id, checked) =>
                            setSelectedIds((old) =>
                              checked
                                ? [...old.filter((item) => item !== id), id]
                                : old.filter((item) => item !== id),
                            )
                    }
                    onToggleSelectAllPage={
                      registry
                        ? undefined
                        : (checked) =>
                            setSelectedIds(
                              checked ? rows.map((row) => row.id) : [],
                            )
                    }
                    bounded
                    rows={rows}
                    onRowClick={(document) => setInspectId(document.id)}
                    loading={results.isLoading}
                    loadingLabel={registry ? "Loading correspondence..." : "Loading documents…"}
                    rowActions={(document) => (
                      <div className="flex items-center justify-end gap-1">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon"
                              aria-label={`More actions ${document.reference}`}
                            >
                              <MoreHorizontal className="h-4 w-4" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            {
                              <>
                                <DropdownMenuItem
                                  onSelect={() =>
                                    navigate(documentPath(document.id))
                                  }
                                >
                                  Open document
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  onSelect={() => setInspectId(document.id)}
                                >
                                  Quick preview
                                </DropdownMenuItem>
                              </>
                            }
                            {registry && (
                              <DropdownMenuItem
                                onSelect={() =>
                                  navigate(
                                    `${documentPath(document.id)}&tab=registry`,
                                  )
                                }
                              >
                                Correspondence details
                              </DropdownMenuItem>
                            )}
                            {[
                              ["versions", "Version history"],
                              ["history", "Audit history"],
                              ["protection", "Access & holds"],
                            ].map(([tab, label]) => (
                              <DropdownMenuItem
                                key={tab}
                                onSelect={() =>
                                  navigate(
                                    `${documentPath(document.id)}&tab=${tab}`,
                                  )
                                }
                              >
                                {label}
                              </DropdownMenuItem>
                            ))}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </div>
                    )}
                    emptyState={
                      <div className="space-y-2">
                        <FolderOpen className="mx-auto h-8 w-8 text-muted-foreground/60" />
                        <p className="font-medium text-foreground">
                          {registry ? "No correspondence found" : "No documents found"}
                        </p>
                        <p>
                          {registry ? "Try another search or register correspondence." : "Try another search or capture your first document."}
                        </p>
                      </div>
                    }
                  />
                </ERPPanel>
              </div>
            </div>
            {
              <ListingPagination
                presentation={registry ? "correspondence" : "documents"}
                page={page}
                pageSize={pageSize}
                totalCount={count}
                onPage={setPage}
                onPageSize={setPageSize}
                wrap
              />
            }
          </div>
          {
            <div className="records-repository-footer">
              <span>
                {String(user?.organization_name || user?.tenant_name || "")}
              </span>
              <span>Powered by Yourtech Solutions Limited</span>
            </div>
          }
          <div className="flex flex-wrap gap-2">
            {Object.entries(filters)
              .filter(([, value]) => value)
              .filter(
                ([key]) =>
                  ![
                    "record_status",
                    "pending",
                    "overdue",
                    "completed",
                    "mine",
                    "assigned_to_me",
                    "review_due",
                    "include_descendants",
                    "classification",
                    "q",
                    "ordering",
                    "capture",
                    "direction",
                  ].includes(key),
              )
              .map(([key, value]) => (
                <Button
                  key={key}
                  size="sm"
                  variant="secondary"
                  aria-label={`Remove ${readable(key)} filter`}
                  onClick={() => setFilter(key, "")}
                >
                  {readable(key)}: {value} (remove)
                </Button>
              ))}
          </div>
          <QuickInspector
            id={inspectId}
            open={!!inspectId && isActive}
            close={() => setInspectId(null)}
            documentPath={documentPath}
          />
          <Dialog open={saveOpen && isActive} onOpenChange={setSaveOpen}>
            <DialogContent className="max-w-md">
              <DialogHeader>
                <DialogTitle>Save current search</DialogTitle>
              </DialogHeader>
              <form
                className="space-y-4"
                onSubmit={async (e) => {
                  e.preventDefault();
                  try {
                    await recordsApi(token, "saved-searches/", "POST", {
                      name: saveName,
                      filters: {
                        ...filters,
                        ...(registry ? { registry: "true" } : {}),
                      },
                    });
                    await saved.refetch();
                    setSaveName("");
                    setSaveOpen(false);
                    toast({ title: "Search saved" });
                  } catch (error) {
                    toast({
                      title: "Search could not be saved",
                      description: (error as Error).message,
                      variant: "destructive",
                    });
                  }
                }}
              >
                <label className={labelClass}>
                  Search name
                  <Input
                    required
                    aria-label="Saved search name"
                    value={saveName}
                    onChange={(e) => setSaveName(e.target.value)}
                    placeholder="e.g. Contracts awaiting review"
                  />
                </label>
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setSaveOpen(false)}
                  >
                    Cancel
                  </Button>
                  <Button disabled={!saveName.trim()}>Save search</Button>
                </div>
              </form>
            </DialogContent>
          </Dialog>
          <Dialog
            dirtyTracking="caller"
            open={open && isActive}
            onOpenChange={(value) => {
              if (value || (!busy && canClose())) setOpen(value);
            }}
          >
            <DialogContent
              className="max-h-[90vh] max-w-6xl overflow-y-auto"
              onOpenAutoFocus={(event) => {
                event.preventDefault();
                (event.currentTarget as HTMLElement)
                  .querySelector<HTMLInputElement>('input[name="title"]')
                  ?.focus();
              }}
            >
              <DialogHeader>
                <DialogTitle>
                  {registry ? "Register correspondence" : "Add document"}
                </DialogTitle>
              </DialogHeader>
              <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
                <div className="min-w-0 lg:sticky lg:top-0 lg:self-start">
                  {createText ? (
                    <label className={labelClass}>Document text
                      <Textarea aria-label="Document text" className="min-h-[24rem]" value={textContent} onChange={(e) => setTextContent(e.target.value)} />
                    </label>
                  ) : <RecordFilePreview file={file} name={file?.name || ""} />}
                  {!createText && <p className="mt-2 text-xs text-muted-foreground">
                    Inspect the original while entering details. OCR indexing
                    starts after upload; extracted fields are not automatically
                    accepted.
                  </p>}
                </div>
                <form
                  onSubmit={create}
                  className="grid min-w-0 gap-4 md:grid-cols-2"
                >
                  <div className="md:col-span-2">
                    <ErrorSummary error={formError} />
                    <p className="text-sm text-muted-foreground">
                      Save a draft now, then register when the file and required
                      details are complete. * Required before registration.
                    </p>
                  </div>
                  <div className="md:col-span-2">
                    <CaptureProfilePicker
                      value={draft.capture_profile}
                      onChange={(profile) => {
                        if (
                          Object.keys(metadata).length &&
                          !window.confirm(
                            "Apply this capture profile? Its filing defaults may change the template. Only compatible metadata is retained.",
                          )
                        )
                          return;
                        setDraft((old) =>
                          profile
                            ? {
                                ...old,
                                capture_profile: String(profile.id),
                                branch: profile.branch
                                  ? String(profile.branch)
                                  : old.branch || "",
                                data_class: String(profile.data_class || ""),
                                classification: String(
                                  profile.classification || "",
                                ),
                                department: profile.department,
                                confidentiality: old.role_restricted === "true" ? "restricted" : profile.confidentiality,
                                direction: profile.direction,
                              }
                            : { ...old, capture_profile: "" },
                        );
                      }}
                    />
                  </div>
                  <label className={labelClass}>
                    Title *
                    <Input
                      name="title"
                      required
                      value={draft.title}
                      onChange={(event) =>
                        setDraft((old) => ({
                          ...old,
                          title: event.target.value,
                        }))
                      }
                    />
                  </label>
                  <Pick
                    label="Document template"
                    value={draft.data_class}
                    onChange={(v) => {
                      if (
                        Object.keys(metadata).length &&
                        !window.confirm(
                          "Change the template? Shared field values will be kept; fields absent from the new template will be removed.",
                        )
                      )
                        return;
                      setDraft((d) => ({ ...d, data_class: v }));
                    }}
                    choices={(config.data?.["data-classes"] || []).map((c) => ({
                      value: c.id,
                      label: c.name,
                    }))}
                  />
                  <Pick
                    label="Correspondence register"
                    optional={!registry}
                    value={
                      draft.direction ||
                      (registry ? filters.direction || "incoming" : "")
                    }
                    onChange={(v) => setDraft((d) => ({ ...d, direction: v }))}
                    choices={["incoming", "outgoing", "internal"].map((v) => ({
                      value: v,
                      label: readable(v),
                    }))}
                  />
                  <SearchChoice
                    kind="classification"
                    label="File plan location"
                    value={draft.classification}
                    onChange={(v) => {
                      if (
                        Object.keys(metadata).length &&
                        !window.confirm(
                          "Change the file plan location? If its template changes, only shared field values will be kept.",
                        )
                      )
                        return;
                      setDraft((d) => ({ ...d, classification: v }));
                    }}
                  />
                  <Pick
                    label="Confidentiality"
                    optional={false}
                    value={draft.confidentiality}
                    onChange={(v) =>
                      setDraft((d) => ({ ...d, confidentiality: v }))
                    }
                    choices={(draft.role_restricted === "true" ? ["restricted"] : ["internal", "confidential", "restricted"]).map(
                      (v) => ({
                        value: v,
                        label: readable(v),
                      }),
                    )}
                  />
                  <label className="flex items-start gap-2 text-sm md:col-span-2">
                    <input type="checkbox" checked={draft.role_restricted === "true"} onChange={(e) => setDraft((d) => ({ ...d, role_restricted: String(e.target.checked), ...(e.target.checked ? { confidentiality: "restricted" } : {}) }))} />
                    <span><strong>Limit to roles with classified document permission</strong><br /><span className="text-muted-foreground">Only a user whose selected role has this permission can upload or view this document. Assign the permission to the CEO role or another authorized role in role management.</span></span>
                  </label>
                  <Pick
                    label="Branch"
                    value={draft.branch}
                    onChange={(v) => setDraft((d) => ({ ...d, branch: v }))}
                    choices={(config.data?.branches || []).map((c) => ({
                      value: c.id,
                      label: c.name,
                    }))}
                  />
                  <SearchChoice
                    kind="user"
                    label={`Custodian${requirements.custodian ? " *" : ""}`}
                    value={draft.custodian}
                    onChange={(value) =>
                      setDraft((d) => ({ ...d, custodian: value }))
                    }
                  />
                  <Pick
                    label={`Retention schedule${requirements.retention_schedule ? " *" : ""}`}
                    value={draft.retention_schedule}
                    onChange={(value) =>
                      setDraft((d) => ({ ...d, retention_schedule: value }))
                    }
                    choices={(config.data?.["retention-schedules"] || []).map(
                      (item) => ({ value: item.id, label: item.name }),
                    )}
                  />
                  <details
                    className="rounded-lg border p-3 md:col-span-2"
                    open={
                      !!draft.direction ||
                      Object.values(requirements).some(Boolean)
                    }
                  >
                    <summary className="cursor-pointer font-medium">
                      Document details{" "}
                      {Object.values(requirements).some(Boolean)
                        ? "(includes required details)"
                        : "(optional for this draft)"}
                    </summary>
                    <div className="mt-3 grid gap-3 md:grid-cols-2">
                      {[
                        ["document_type", "Document type"],
                        ["department", "Department"],
                        ["subject", "Subject"],
                        ["originator", "Author / originator"],
                        ["keywords", "Keywords (comma separated)"],
                        ["business_function", "Business function"],
                        ["description", "Description"],
                        ...[
                          ["sender", "Sender"],
                          ["recipient", "Recipient"],
                          ["received_date", "Received date"],
                        ].filter(
                          ([key]) => !!draft.direction || requirements[key],
                        ),
                        ["document_date", "Document date"],
                        ["review_date", "Review date"],
                      ].map(([key, label]) => (
                        <label key={key} className={labelClass}>
                          {label}
                          {requirements[key] ? " *" : ""}
                          <Input
                            name={key}
                            type={key.endsWith("_date") ? "date" : "text"}
                            required={key === "title"}
                            value={draft[key] || ""}
                            onChange={(e) =>
                              setDraft((d) => ({ ...d, [key]: e.target.value }))
                            }
                          />
                          <FieldError error={formError} name={key} />
                        </label>
                      ))}
                    </div>
                  </details>
                  <MetadataInputs
                    fields={fields.data || []}
                    values={metadata}
                    onChange={setMetadata}
                    error={formError}
                  />
                  <div className="md:col-span-2 flex flex-wrap gap-2">
                    <Button type="button" variant={!createText ? "default" : "outline"} onClick={() => setCreateText(false)}>Upload file</Button>
                    <Button type="button" variant={createText ? "default" : "outline"} onClick={() => setCreateText(true)}>Create text document</Button>
                  </div>
                  {!createText && <label className={labelClass}>
                    File
                    <Input
                      name="file"
                      type="file"
                      onChange={(e) => setFile(e.target.files?.[0] || null)}
                    />
                  </label>}
                  {!createText && <FileFeedback file={file} progress={busy ? progress : null} />}
                  <p className="self-center text-sm text-muted-foreground">
                    A unique reference is allocated on capture. Required
                    metadata must be complete before registration.
                  </p>
                  <div className="flex flex-wrap justify-end gap-2 border-t pt-4 md:col-span-2">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => {
                        if (!busy && canClose()) setOpen(false);
                      }}
                    >
                      Cancel
                    </Button>
                    <Button
                      disabled={
                        busy ||
                        fields.isFetching ||
                        (!createText && !!file && (!file.size || file.size > 20 * 1024 * 1024))
                      }
                    >
                      {busy ? "Saving draft..." : "Save draft"}
                    </Button>
                  </div>
                </form>
              </div>
            </DialogContent>
          </Dialog>
        </ERPWorkspacePage>
      </div>
    </ERPListingScope>
  );
}
