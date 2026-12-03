import { CompactWorkspaceTabs, CompactWorkspaceToolbar, WorkspaceIconButton, WorkspaceTableTools, WorkspaceToolSeparator } from '@/components/erp/workspace/compact-workspace';
import { useWorkspaceTab } from "@/context/workspace-context";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useSearch } from "wouter";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { useDebounced } from "./experience";
import { Plus, Pencil, Settings2, FolderTree, Layers, ListChecks, FileClock, Hash, ScanLine, Plug, ArrowLeft, List } from "lucide-react";
import { ERPListingScope } from "@/components/erp/listing/listing-scope";
import { ERPDataTable } from "@/components/erp/listing/data-table";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { Link } from "wouter";
import { FilePlanExplorer } from "./file-plan";
import { useAuth } from "@/context/use-auth";
import { hasPermission } from "@/lib/permissions";
import { useToast } from "@/hooks/use-toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import {
  ErrorSummary,
  SearchChoice,
  useDirtyForm,
  useUnsavedWarning,
} from "./experience";
import {
  Config,
  Field as TemplateField,
  MetadataInputs,
  classificationLabel,
  standardRequirements,
  Pick,
  labelClass,
  readable,
  recordsApi,
  useRecords,
} from "./shared";

type Item = {
  id: number;
  name?: string;
  code?: string;
  [key: string]: unknown;
};
type Configuration = Record<string, Item[]>;
const classificationParents = (item: Record<string, unknown>) =>
  (Array.isArray(item.parents) ? item.parents : item.parent ? [item.parent] : []).map(Number);
function verifyClassificationParents(item: Item, expected: number[]) {
  const stored = classificationParents(item);
  if (stored.length !== expected.length || expected.some((parent) => !stored.includes(parent)))
    throw new Error("Your parent classifications were not all saved. Your selections have been kept; please try saving again.");
}
type Field = {
  key: string;
  label: string;
  type?: "number" | "boolean" | "select";
  source?: string;
  options?: string[];
};
const definitions: Record<string, Field[]> = {
  "data-classes": [
    { key: "name", label: "Name" },
    { key: "code", label: "Code" },
    { key: "parent", label: "Parent data class", source: "data-classes" },
    {
      key: "retention_schedule",
      label: "Default retention schedule",
      source: "retention-schedules",
    },
    { key: "description", label: "Description" },
    { key: "is_active", label: "Active", type: "boolean" },
  ],
  descriptors: [
    { key: "name", label: "Name" },
    { key: "code", label: "Permanent code" },
    {
      key: "field_type",
      label: "Field type",
      options: ["text", "number", "date", "currency", "boolean", "lookup"],
    },
    { key: "is_global", label: "Reusable global descriptor", type: "boolean" },
    { key: "parent", label: "Linked parent descriptor", source: "descriptors" },
    { key: "is_active", label: "Active", type: "boolean" },
  ],
  fields: [
    { key: "data_class", label: "Data class", source: "data-classes" },
    { key: "descriptor", label: "Descriptor", source: "descriptors" },
    {
      key: "required",
      label: "Mandatory before registration",
      type: "boolean",
    },
    { key: "position", label: "Display order", type: "number" },
  ],
  classifications: [
    { key: "name", label: "Name" },
    { key: "code", label: "Classification code" },
    {
      key: "level",
      label: "Hierarchy level",
      options: [
        "organization",
        "department",
        "function",
        "activity",
        "category",
        "type",
        "subcategory",
        "project",
      ],
    },
    {
      key: "parent",
      label: "Parent classification",
      source: "classifications",
    },
    {
      key: "data_class",
      label: "Default metadata class",
      source: "data-classes",
    },
  ],
  "retention-schedules": [
    { key: "name", label: "Name" },
    { key: "retention_days", label: "Retention (days)", type: "number" },
    {
      key: "trigger",
      label: "Retention begins at",
      options: ["declaration", "registration"],
    },
    {
      key: "final_action",
      label: "Final action",
      options: ["archive", "dispose"],
    },
    { key: "description", label: "Description" },
  ],
  numbering: [
    { key: "name", label: "Sequence name" },
    { key: "prefix", label: "Reference prefix" },
    { key: "department", label: "Department (blank for all)" },
    { key: "document_type", label: "Document type (blank for all)" },
    {
      key: "direction",
      label: "Correspondence direction",
      options: ["", "incoming", "outgoing", "internal"],
    },
    { key: "padding", label: "Sequence digits", type: "number" },
  ],
};
const sections: Array<{ kind?: string; href?: string; title: string; description: string; icon: typeof FolderTree }> = [
  { kind: "classifications", title: "File plan management", description: "Organize classifications", icon: FolderTree },
  { kind: "data-classes", title: "Data classes", description: "Manage document templates", icon: Layers },
  { kind: "descriptors", title: "Descriptors", description: "Define reusable metadata", icon: ListChecks },
  { kind: "fields", title: "Template fields", description: "Assign metadata to classes", icon: ListChecks },
  { kind: "retention-schedules", title: "Retention schedules", description: "Set retention policies", icon: FileClock },
  { kind: "numbering", title: "Numbering rules", description: "Manage reference sequences", icon: Hash },
  { href: "/records/capture", title: "Capture & OCR", description: "Configure scanning and OCR", icon: ScanLine },
  { href: "/records/integrations", title: "Integrations", description: "Manage connected systems", icon: Plug },
  { href: "/records/integrations?section=office", title: "Office editing", description: "Set change tracking defaults", icon: Settings2 },
];
const sectionTitle = (kind: string) => sections.find((section) => section.kind === kind)?.title || "Configurations";
export default function RecordsConfiguration() {
  const isActive = useWorkspaceTab()?.active !== false;
  const { user, token, role } = useAuth();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const query = useRecords<Configuration>(
    "configuration/?exclude=classifications",
  );
  const routeSearch = useSearch();
  const [, navigate] = useLocation();
  const params = new URLSearchParams(routeSearch);
  const [kind, setKind] = useState(() =>
    definitions[params.get("kind") || ""]
      ? params.get("kind")!
      : "landing",
  );
  const [page, setPage] = useState(() =>
    Math.max(1, Number(params.get("page")) || 1),
  );
  const [pageSize, setPageSize] = useState(() =>
    [10, 25, 50, 100].includes(Number(params.get("page_size")))
      ? Number(params.get("page_size"))
      : 25,
  );
  const [search, setSearch] = useState(params.get("q") || "");
  const [ordering, setOrdering] = useState(params.get("ordering") || "pk");
  const debouncedSearch = useDebounced(search);
  const entries = useRecords<{ count: number; results: Item[] }>(
    `configuration/${kind}/?${new URLSearchParams({ page: String(page), page_size: String(pageSize), q: debouncedSearch, ordering })}`,
    kind !== "landing",
  );
  const seenQuery = useRef(routeSearch);
  const pendingQuery = useRef<string | null>(null);
  useEffect(() => {
    if (!isActive) return;
    if (routeSearch !== seenQuery.current) {
      seenQuery.current = routeSearch;
      if (routeSearch !== pendingQuery.current) {
        const next = new URLSearchParams(routeSearch);
        setKind(
          definitions[next.get("kind") || ""]
            ? next.get("kind")!
            : "landing",
        );
        setPage(Math.max(1, Number(next.get("page")) || 1));
        setPageSize(
          [10, 25, 50, 100].includes(Number(next.get("page_size")))
            ? Number(next.get("page_size"))
            : 25,
        );
        setSearch(next.get("q") || "");
        setOrdering(next.get("ordering") || "pk");
        pendingQuery.current = null;
        return;
      }
      pendingQuery.current = null;
    }
    const target = kind === "landing" ? "" : new URLSearchParams({
      kind,
      page: String(page),
      page_size: String(pageSize),
      q: debouncedSearch,
      ordering,
    }).toString();
    if (routeSearch !== target) {
      pendingQuery.current = target;
      navigate(target ? `/records/configuration?${target}` : "/records/configuration", { replace: true });
    }
  }, [
    routeSearch,
    kind,
    page,
    pageSize,
    debouncedSearch,
    ordering,
    isActive,
    navigate,
  ]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const pendingClassificationId = useRef<number | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [options, setOptions] = useState<
    Array<{ value: string; label: string; parent_value?: string }>
  >([]);
  const [conditions, setConditions] = useState<
    Array<{
      code: string;
      value: string;
      original?: unknown;
      originalCode?: string;
    }>
  >([]);
  const [formError, setFormError] = useState<unknown>(null);
  const [previewClass, setPreviewClass] = useState("");
  const [showTree, setShowTree] = useState(true);
  useEffect(() => { if (kind === "classifications") setShowTree(true); }, [kind]);
  const [selectedClassification, setSelectedClassification] = useState("");
  const selectedNode = useRecords<Item>(`configuration/classifications/${selectedClassification}/`, kind === "classifications" && showTree && !!selectedClassification);
  const [previewValues, setPreviewValues] = useState<Record<string, unknown>>(
    {},
  );
  const preview = useRecords<TemplateField[]>(
    `templates/${previewClass}/`,
    !!previewClass,
  );
  const [rules, setRules] = useState<Record<string, string>>({});
  const dirty = useDirtyForm(open ? `${kind}-${editing || "new"}` : "", {
    draft,
    options,
    conditions,
    rules,
  });
  const canClose = useUnsavedWarning(dirty);

  if (!hasPermission(user, "SL_Records.manage_record_configuration"))
    return <p>You do not have permission to configure records.</p>;
  async function edit(item?: Item) {
    if (item && kind === "classifications") {
      setBusy(true);
      try {
        item = await recordsApi<Item>(token, `configuration/classifications/${item.id}/`);
      } catch (error) {
        toast({ title: "Classification could not be loaded", description: (error as Error).message, variant: "destructive" });
        return;
      } finally {
        setBusy(false);
      }
    }
    pendingClassificationId.current = null;
    setEditing(item?.id || null);
    setDraft(
      item
        ? { ...item }
        : {
            field_type: "text",
            is_active: true,
            prefix: "DOC",
            padding: 5,
            retention_days: 365,
            trigger: "declaration",
            final_action: "archive",
            level: "category",
            position: 0,
          },
    );
    setOptions((item?.options as typeof options) || []);
    setConditions(
      Object.entries((item?.condition || {}) as Record<string, unknown>).map(
        ([code, value]) => ({
          code,
          value: String(value),
          original: value,
          originalCode: code,
        }),
      ),
    );
    setFormError(null);
    setRules(
      Object.fromEntries(
        Object.entries((item?.validation || {}) as Record<string, unknown>).map(
          ([k, v]) => [k, String(v)],
        ),
      ),
    );
    setOpen(true);
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setBusy(true);
    try {
      const payload: Record<string, unknown> = {};
      for (const field of definitions[kind]) {
        if (kind === "classifications" && field.key === "parent") {
          payload.parents = draft.parents || (draft.parent ? [Number(draft.parent)] : []);
          continue;
        }
        const value = draft[field.key];
        payload[field.key] = field.source
          ? value
            ? Number(value)
            : null
          : field.type === "number"
            ? Number(value ?? 0)
            : field.type === "boolean"
              ? !!value
              : (value ?? "");
      }
      if (kind === "descriptors") {
        payload.options = options;
        payload.validation = Object.fromEntries(
          Object.entries(rules)
            .filter(([, v]) => v !== "")
            .map(([k, v]) => [k, Number(v)]),
        );
      }
      if (kind === "data-classes")
        payload.standard_requirements = draft.standard_requirements || {};
      if (kind === "fields") {
        if (
          new Set(conditions.map((item) => item.code)).size !==
          conditions.length
        )
          throw new Error("Use each condition field only once.");
        payload.condition = Object.fromEntries(
          conditions
            .filter((item) => item.code)
            .map((item) => {
              const descriptor = query.data?.descriptors.find(
                (d) => d.code === item.code,
              );
              if (
                descriptor?.field_type === "boolean" &&
                !["true", "false"].includes(item.value)
              )
                throw new Error("Boolean conditions must equal true or false.");
              const value =
                item.original !== undefined &&
                item.originalCode === item.code &&
                String(item.original) === item.value
                  ? item.original
                  : descriptor?.field_type === "boolean"
                    ? item.value === "true"
                    : ["number", "currency"].includes(
                          String(descriptor?.field_type),
                        )
                      ? Number(item.value)
                      : item.value;
              return [item.code, value];
            }),
        );
      }
      const targetId = editing || (kind === "classifications" ? pendingClassificationId.current : null);
      const saved = await recordsApi<Item>(
        token,
        `configuration/${kind}/${targetId ? `${targetId}/` : ""}`,
        targetId ? "PATCH" : "POST",
        payload,
      );
      if (kind === "classifications") {
        // A retry after a failed readback must update the entry already created.
        if (!targetId) pendingClassificationId.current = saved.id;
        const expected = (payload.parents as number[]).map(Number);
        verifyClassificationParents(saved, expected);
        const persisted = await recordsApi<Item>(token, `configuration/classifications/${saved.id}/`);
        verifyClassificationParents(persisted, expected);
        setDraft({ ...persisted });
      }
      await query.refetch();
      await entries.refetch();
      if (kind === "classifications") {
        await queryClient.invalidateQueries({ queryKey: ["records-file-plan"] });
        await queryClient.invalidateQueries({ queryKey: ["records"] });
        if (selectedClassification) await selectedNode.refetch();
      }
      setOpen(false);
      toast({ title: "Records configuration saved" });
    } catch (e) {
      setFormError(e);
      toast({
        title: "Configuration could not be saved",
        description: (e as Error).message,
        variant: "destructive",
      });
    } finally {
      setBusy(false);
    }
  }
  const displayValue = (field: Field, value: unknown) =>
    field.source
      ? query.data?.[field.source]?.find((i) => i.id === Number(value))?.name ||
        value ||
        "Not set"
      : typeof value === "boolean"
        ? value
          ? "Yes"
          : "No"
        : String(value ?? "");
  return (
    <ERPListingScope>
      <div className="records-workspace records-repository records-config min-w-0 space-y-4">
        <ERPWorkspacePage
          title={sectionTitle(kind)}
          tabs={<CompactWorkspaceTabs label="Configuration sections" value={kind} onChange={value => { const section = sections.find(item => item.kind === value); navigate(section?.href || '/records/configuration'+(value !== 'landing' ? '?kind='+value : '')); }} items={[{value:'landing',label:'Overview'},...sections.filter(item => item.kind).map(item => ({value:item.kind!,label:item.title}))]} />}

        >
          <CompactWorkspaceToolbar label="Configuration controls" actions={<WorkspaceTableTools columns={kind !== 'landing' && !(kind === 'classifications' && showTree)} allowExport={kind !== 'landing' && !(kind === 'classifications' && showTree) && (role === 'superadmin' || role === 'tenant_admin')} allowPrint={kind !== 'landing' && !(kind === 'classifications' && showTree) && (role === 'superadmin' || role === 'tenant_admin')} onRefresh={() => { void queryClient.invalidateQueries({type:'active'}); }} />}>
            {kind !== 'landing' && <WorkspaceIconButton label={kind === 'numbering' ? 'Add rule' : 'Add entry'} onClick={() => edit()}><Plus aria-hidden="true" /></WorkspaceIconButton>}
            {kind === 'classifications' && <WorkspaceIconButton label={showTree ? 'List view' : 'File plan view'} onClick={() => setShowTree(!showTree)}>{showTree ? <List aria-hidden="true" /> : <FolderTree aria-hidden="true" />}</WorkspaceIconButton>}
            {kind !== 'landing' && <WorkspaceToolSeparator />}
            {kind !== 'landing' && !(kind === 'classifications' && showTree) && <div className="compact-workspace-search"><Input aria-label="Search configuration" placeholder="Search configuration..." value={search} onChange={e => { setSearch(e.target.value); setPage(1); }} /></div>}
          </CompactWorkspaceToolbar>
          {kind === "landing" ? (
            <div className="records-config-cards" aria-label="Configuration areas">
              {sections.map(({ kind: key, href, title, description, icon: Icon }) => (
                <Link key={title} href={href || `/records/configuration?kind=${key}`} className="records-config-card">
                  <span className="records-config-card-icon"><Icon aria-hidden="true" /></span>
                  <span><strong>{title}</strong><small>{description}</small></span>
                </Link>
              ))}
            </div>
          ) : <>
          {kind === "classifications" && <>
            {showTree && <div className="records-config-tree-layout">
              <FilePlanExplorer selected={selectedClassification} choose={setSelectedClassification} presentation="configuration" />
              <section className="records-config-tree-summary" aria-label="Selected classification">
                {!selectedClassification ? <><h2>Classification details</h2><p>Select a classification in the file plan.</p></> : selectedNode.isLoading ? <><h2>Classification details</h2><p>Loading classification...</p></> : selectedNode.isError ? <><h2>Classification details</h2><p role="alert">Could not load classification. <button className="underline" onClick={() => selectedNode.refetch()}>Retry</button></p></> : selectedNode.data && <><div className="records-config-tree-summary-heading"><h2>{selectedNode.data.name}</h2><Button variant="outline" onClick={() => edit(selectedNode.data)}>Edit classification</Button></div><h3>Classification details</h3><dl><div><dt>Classification name</dt><dd>{selectedNode.data.name}</dd></div><div><dt>Classification code</dt><dd>{selectedNode.data.code || "Not set"}</dd></div><div><dt>Hierarchy level</dt><dd>{readable(String(selectedNode.data.level || ""))}</dd></div><div><dt>Parent classification</dt><dd>{Array.isArray(selectedNode.data.parent_labels) ? selectedNode.data.parent_labels.map((parent: {name: string}) => parent.name).join("; ") || "Not set" : String(selectedNode.data.parent_label || "Not set")}</dd></div><div><dt>Document template</dt><dd>{String(displayValue(definitions.classifications[4], selectedNode.data.data_class) || "Not set")}</dd></div></dl></>}
              </section>
            </div>}
          </>}
          {kind === "data-classes" && <details className="rounded-lg border p-4 text-sm">
            <summary className="font-semibold">
              Setup guide and template preview
            </summary>
            <p className="my-3">
              <a
                href="/help/edrms-operator-guide.html"
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                Open configuration and operator guide
              </a>
            </p>
            <Pick
              label="Preview document template"
              value={previewClass}
              onChange={(value) => {
                setPreviewClass(value);
                setPreviewValues({});
              }}
              choices={(query.data?.["data-classes"] || []).map((item) => ({
                value: item.id,
                label: String(item.name),
              }))}
            />
            {previewClass && (
              <div className="mt-3 space-y-3">
                <p className="font-medium">Required standard details</p>
                <p>
                  {Object.entries(
                    standardRequirements(
                      query.data as unknown as Config,
                      previewClass,
                    ),
                  )
                    .filter(([, required]) => required)
                    .map(([key]) => readable(key))
                    .join(", ") || "Title and file before registration"}
                </p>
                {preview.isError && <p role="alert">{preview.error.message}</p>}
                <div className="grid gap-3 sm:grid-cols-2">
                  <MetadataInputs
                    fields={preview.data || []}
                    values={previewValues}
                    onChange={setPreviewValues}
                  />
                </div>
                <ul className="space-y-1">
                  {(preview.data || []).map((field) => (
                    <li key={field.code}>
                      {field.name}:{" "}
                      {(field as TemplateField & { data_class?: number })
                        .data_class === Number(previewClass)
                        ? "Defined or overridden here"
                        : "Inherited"}
                      {field.required ? "; mandatory" : "; optional"}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </details>}
          {(kind !== "classifications" || !showTree) && <>
          {query.isError && (
            <p
              role="alert"
              className="rounded-xl border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive"
            >
              {query.error.message}
            </p>
          )}
          {entries.isError && (
            <p role="alert">
              {entries.error.message}{" "}
              <button className="underline" onClick={() => entries.refetch()}>
                Retry
              </button>
            </p>
          )}
          <ERPPanel
            title={sectionTitle(kind)}
            actions={
              <span className="text-xs text-muted-foreground">
                {entries.data?.count || 0} entries
              </span>
            }
          >
            <ERPDataTable
              server
              key={kind}
              bounded
              ordering={ordering}
              onOrdering={(value) => {
                setOrdering(value);
                setPage(1);
              }}
              preferenceKey={`records-config-columns:${user?.id}:${user?.organization_id}:${kind}`}
              columns={definitions[kind].slice(0, 4).map((field) => ({
                key: field.key,
                label: field.label,
                sortKey: [
                  "name",
                  "code",
                  "prefix",
                  "position",
                  "retention_days",
                ].includes(field.key)
                  ? field.key
                  : undefined,
                render: (item: Item) =>
                  field.key === "retention_schedule" &&
                  kind === "data-classes" ? (
                    <div className="records-config-retention"><Pick
                      label={`Default retention for ${item.name}`}
                      value={String(item.retention_schedule || "")}
                      onChange={async (value) => {
                        if (
                          !window.confirm(
                            "Change the template's default retention? Declared records keep their captured policy. Undeclared documents may use this default.",
                          )
                        )
                          return;
                        try {
                          await recordsApi(
                            token,
                            `configuration/data-classes/${item.id}/`,
                            "PATCH",
                            {
                              retention_schedule: value ? Number(value) : null,
                            },
                          );
                          await query.refetch();
                          await entries.refetch();
                          toast({ title: "Default retention updated" });
                        } catch (error) {
                          toast({
                            title: "Default could not be saved",
                            description: (error as Error).message,
                            variant: "destructive",
                          });
                        }
                      }}
                      choices={(query.data?.["retention-schedules"] || []).map(
                        (schedule) => ({
                          value: schedule.id,
                          label: String(schedule.name),
                        }),
                      )}
                    /></div>
                  ) : (
                    <span
                      className={
                        field.key === "code" ? "font-mono text-xs" : ""
                      }
                    >
                      {String(
                        field.key === "parent" && Array.isArray(item.parent_labels)
                          ? item.parent_labels.map((parent: { name: string }) => parent.name).join("; ") || "Not set"
                          : field.key === "parent" && item.parent_label ? item.parent_label
                          : displayValue(field, item[field.key]),
                      )}
                    </span>
                  ),
              }))}
              rows={entries.data?.results || []}
              loading={entries.isLoading}
              loadingLabel="Loading configuration…"
              rowActions={(item) => (
                <Button variant="ghost" size="sm" disabled={busy} onClick={() => edit(item)}>
                  <Pencil className="mr-2 h-3.5 w-3.5" />
                  Edit
                </Button>
              )}
              emptyState={
                <div className="space-y-2">
                  <Settings2 className="mx-auto h-7 w-7 text-muted-foreground/60" />
                  <p>
                    No entries yet. Add the first configuration entry to get
                    started.
                  </p>
                </div>
              }
            />
            <ListingPagination
              page={page}
              pageSize={pageSize}
              totalCount={entries.data?.count || 0}
              onPage={setPage}
              onPageSize={(value) => {
                setPageSize(value);
                setPage(1);
              }}
              wrap
            />
          </ERPPanel>
          </>}
          <Dialog
            dirtyTracking="caller"
            open={open && isActive}
            onOpenChange={(value) => {
              if (value || (!busy && canClose())) setOpen(value);
            }}
          >
            <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
              <DialogHeader>
                <DialogTitle>
                  {editing ? "Edit" : "Add"} {readable(kind)}
                </DialogTitle>
              </DialogHeader>
              <form onSubmit={save} className="space-y-4">
                <ErrorSummary error={formError} />
                <div className="grid gap-4 md:grid-cols-2">
                  {definitions[kind].map((field) => {
                    if (field.type === "boolean")
                      return (
                        <label
                          key={field.key}
                          className="flex items-center gap-2 text-sm"
                        >
                          <input
                            type="checkbox"
                            checked={!!draft[field.key]}
                            onChange={(e) =>
                              setDraft((d) => ({
                                ...d,
                                [field.key]: e.target.checked,
                              }))
                            }
                          />
                          {field.label}
                        </label>
                      );
                    if (field.source === "classifications")
                      return (
                        <SearchChoice
                          key={field.key}
                          kind="classification"
                          label={field.label}
                          name="parents"
                          multipleValues={(Array.isArray(draft.parents) ? draft.parents : draft.parent ? [draft.parent] : []).map(String)}
                          selectedLabels={((draft.parent_labels || []) as Array<{id: number; name: string; code: string}>).map((parent) => ({ value: parent.id, label: `${parent.code} — ${parent.name}` }))}
                          exclude={editing ? String(editing) : undefined}
                          onMultipleChange={(values) =>
                            setDraft((old) => ({
                              ...old,
                              parents: values.map(Number),
                            }))
                          }
                        />
                      );
                    if (field.source || field.options)
                      return (
                        <Pick
                          key={field.key}
                          label={field.label}
                          value={String(draft[field.key] ?? "")}
                          onChange={(v) =>
                            setDraft((d) => ({ ...d, [field.key]: v }))
                          }
                          optional={!field.options}
                          choices={
                            field.source
                              ? (query.data?.[field.source] || [])
                                  .filter(
                                    (i) =>
                                      field.source !== kind || i.id !== editing,
                                  )
                                  .map((i) => ({
                                    value: i.id,
                                    label: i.name || String(i.id),
                                  }))
                              : field.options!.map((v) => ({
                                  value: v,
                                  label: v ? readable(v) : "Any",
                                }))
                          }
                        />
                      );
                    return (
                      <label key={field.key} className={labelClass}>
                        {field.label}
                        <Input
                          required={["name", "code", "prefix"].includes(
                            field.key,
                          )}
                          disabled={
                            !!editing &&
                            kind === "descriptors" &&
                            field.key === "code"
                          }
                          type={field.type === "number" ? "number" : "text"}
                          min="0"
                          value={String(draft[field.key] ?? "")}
                          onChange={(e) =>
                            setDraft((d) => ({
                              ...d,
                              [field.key]: e.target.value,
                            }))
                          }
                        />
                      </label>
                    );
                  })}
                </div>
                {kind === "classifications" && <p className="text-sm text-muted-foreground">
                  Select several parents to show this same classification under each one. Changes to its name, code and default metadata class apply everywhere.
                  Leave the selection empty for a root classification. If parents have different metadata defaults, select a default metadata class here.
                </p>}
                {kind === "data-classes" && (
                  <div className="grid gap-3 md:grid-cols-3">
                    {[
                      "document_type",
                      "department",
                      "business_function",
                      "subject",
                      "description",
                      "originator",
                      "sender",
                      "recipient",
                      "document_date",
                      "received_date",
                      "review_date",
                      "custodian",
                      "classification",
                      "retention_schedule",
                      "keywords",
                    ].map((key) => {
                      const requirements = (draft.standard_requirements ||
                        {}) as Record<string, boolean>;
                      return (
                        <Pick
                          key={key}
                          label={readable(key)}
                          value={
                            key in requirements ? String(requirements[key]) : ""
                          }
                          onChange={(v) => {
                            const next = { ...requirements };
                            if (v === "") delete next[key];
                            else next[key] = v === "true";
                            setDraft((d) => ({
                              ...d,
                              standard_requirements: next,
                            }));
                          }}
                          choices={[
                            { value: "true", label: "Mandatory" },
                            { value: "false", label: "Optional" },
                          ]}
                        />
                      );
                    })}
                    <p className="text-sm text-muted-foreground">
                      Not set inherits the parent's requirement.
                    </p>
                  </div>
                )}
                {kind === "descriptors" && (
                  <>
                    <div className="grid gap-3 md:grid-cols-3">
                      {["min", "max", "max_length"].map((key) => (
                        <label key={key} className={labelClass}>
                          {readable(key)}
                          <Input
                            type="number"
                            value={rules[key] || ""}
                            onChange={(e) =>
                              setRules((r) => ({ ...r, [key]: e.target.value }))
                            }
                          />
                        </label>
                      ))}
                    </div>
                    {draft.field_type === "lookup" && (
                      <div className="space-y-3">
                        <p className="font-medium">Controlled vocabulary</p>
                        {options.map((o, index) => (
                          <div key={index} className="flex gap-2">
                            <Input
                              aria-label="Option value"
                              placeholder="Value"
                              value={o.value}
                              onChange={(e) =>
                                setOptions((old) =>
                                  old.map((v, i) =>
                                    i === index
                                      ? { ...v, value: e.target.value }
                                      : v,
                                  ),
                                )
                              }
                            />
                            <Input
                              aria-label="Option label"
                              placeholder="Label"
                              value={o.label}
                              onChange={(e) =>
                                setOptions((old) =>
                                  old.map((v, i) =>
                                    i === index
                                      ? { ...v, label: e.target.value }
                                      : v,
                                  ),
                                )
                              }
                            />
                            {!!draft.parent && (
                              <Input
                                aria-label="Parent value"
                                placeholder="Parent value"
                                value={o.parent_value || ""}
                                onChange={(e) =>
                                  setOptions((old) =>
                                    old.map((v, i) =>
                                      i === index
                                        ? { ...v, parent_value: e.target.value }
                                        : v,
                                    ),
                                  )
                                }
                              />
                            )}
                            <Button
                              type="button"
                              variant="outline"
                              onClick={() =>
                                setOptions((old) =>
                                  old.filter((_, i) => i !== index),
                                )
                              }
                            >
                              Remove
                            </Button>
                          </div>
                        ))}
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() =>
                            setOptions((old) => [
                              ...old,
                              { value: "", label: "" },
                            ])
                          }
                        >
                          Add option
                        </Button>
                      </div>
                    )}
                  </>
                )}
                {kind === "fields" && (
                  <div className="space-y-3">
                    <p className="text-sm text-muted-foreground">
                      Show this field when all conditions match.
                    </p>
                    {conditions.map((condition, index) => (
                      <div key={index} className="grid gap-2 sm:grid-cols-3">
                        <Pick
                          label="Condition field"
                          value={condition.code}
                          onChange={(code) =>
                            setConditions((old) =>
                              old.map((item, i) =>
                                i === index ? { ...item, code } : item,
                              ),
                            )
                          }
                          choices={(query.data?.descriptors || []).map((d) => ({
                            value: String(d.code),
                            label: String(d.name),
                          }))}
                        />
                        <label className={labelClass}>
                          Equals value (true/false for booleans)
                          <Input
                            value={condition.value}
                            onChange={(event) =>
                              setConditions((old) =>
                                old.map((item, i) =>
                                  i === index
                                    ? { ...item, value: event.target.value }
                                    : item,
                                ),
                              )
                            }
                          />
                        </label>
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() =>
                            setConditions((old) =>
                              old.filter((_, i) => i !== index),
                            )
                          }
                        >
                          Remove condition
                        </Button>
                      </div>
                    ))}
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() =>
                        setConditions((old) => [
                          ...old,
                          { code: "", value: "" },
                        ])
                      }
                    >
                      Add condition
                    </Button>
                  </div>
                )}
                <div className="flex flex-wrap justify-end gap-2 border-t pt-4">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      if (!busy && canClose()) setOpen(false);
                    }}
                  >
                    Cancel
                  </Button>
                  <Button disabled={busy}>
                    {busy ? "Saving…" : "Save configuration"}
                  </Button>
                </div>
              </form>
            </DialogContent>
          </Dialog>
          </>}
        </ERPWorkspacePage>
      </div>
    </ERPListingScope>
  );
}
