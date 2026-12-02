import { useAuth } from "@/context/use-auth";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useWorkspace, useWorkspaceTab } from "@/context/workspace-context";
import { useEffect, useRef, useState, useId } from "react";
import { parseFormErrors } from "@/lib/api-errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field, Pick, readable, recordClassificationLabel, recordsApi, useRecords, type RecordDocument } from "./shared";
import { useLocation, useSearch } from "wouter";

/** Independent server lists retain their state in the existing workspace URL. */
export function useRecordsListState(prefix = "") {
  const search = useSearch();
  const [path, navigate] = useLocation();
  const params = new URLSearchParams(search);
  const page = Math.max(1, Number(params.get(`${prefix}page`)) || 1);
  const size = Number(params.get(`${prefix}page_size`)) || 25;
  const pageSize = [10, 25, 50, 100].includes(size) ? size : 25;
  const q = params.get(`${prefix}q`) || "";
  const ordering = params.get(`${prefix}ordering`) || "name";
  const update = (values: Record<string, string | number>) => {
    const next = new URLSearchParams(search);
    Object.entries(values).forEach(([key, value]) =>
      next.set(`${prefix}${key}`, String(value)),
    );
    navigate(`${path}?${next}`, { replace: true });
  };
  const debounced = useDebounced(q);
  return {
    page,
    pageSize,
    search: q,
    ordering,
    params: new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
      q: debounced,
      ordering,
    }),
    setPage: (value: number) => update({ page: value }),
    setPageSize: (value: number) => update({ page_size: value, page: 1 }),
    setSearch: (value: string) => update({ q: value, page: 1 }),
    setOrdering: (value: string) => update({ ordering: value, page: 1 }),
  };
}

export function useDebounced<T>(value: T, delay = 300) {
  const [result, setResult] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setResult(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return result;
}

export function useUnsavedWarning(dirty: boolean) {
  const workspace = useWorkspace();
  const tab = useWorkspaceTab();
  const source = useId();
  useEffect(() => {
    if (tab) workspace?.markDirty(tab.id, source, dirty);
    return () => {
      if (tab) workspace?.markDirty(tab.id, source, false);
    };
  }, [dirty, workspace?.markDirty, tab?.id, source]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (dirty) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  return () => !dirty || window.confirm("Discard your unsaved changes?");
}

export function useDirtyForm(key: string, values: unknown) {
  const baseline = useRef<{ key: string; value: string }>({
    key: "",
    value: "",
  });
  const value = JSON.stringify(values);
  if (baseline.current.key !== key) baseline.current = { key, value };
  return !!key && baseline.current.value !== value;
}

export function ErrorSummary({
  error,
  onField,
}: {
  error: unknown;
  onField?: (name: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (error) ref.current?.focus();
  }, [error]);
  if (!error) return null;
  const parsed = parseFormErrors(error);
  return (
    <div
      ref={ref}
      role="alert"
      tabIndex={-1}
      className="rounded-lg border border-destructive bg-destructive/5 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
    >
      <p className="font-semibold">Please check these details</p>
      <ul className="mt-2 list-inside list-disc">
        {Object.entries(parsed.fields).map(([key, values]) => (
          <li key={key}>
            <button
              type="button"
              className="text-left underline"
              onClick={() => {
                const form = ref.current?.closest("form");
                const target = form?.querySelector<HTMLElement>(
                  `[name="${CSS.escape(key)}"], [name="metadata.${CSS.escape(key)}"], [data-field="${CSS.escape(key)}"] button`,
                );
                if (!target && onField) {
                  onField(key);
                  return;
                }
                target?.focus();
                target?.scrollIntoView({ block: "center", behavior: "smooth" });
              }}
            >
              {values.join(" ")}
            </button>
          </li>
        ))}
        {parsed.form.map((message, i) => (
          <li key={i}>{message}</li>
        ))}
      </ul>
    </div>
  );
}

export function SearchChoice({
  kind,
  label,
  value,
  onChange = () => {},
  selectedLabel,
  exclude,
  project,
  source = "choices",
  multipleValues,
  onMultipleChange,
  selectedLabels = [],
  name,
}: {
  kind: string;
  label: string;
  value?: string | number | null;
  onChange?: (value: string) => void;
  selectedLabel?: string;
  exclude?: string;
  project?: string;
  source?: "choices" | "file-plan";
  multipleValues?: string[];
  onMultipleChange?: (values: string[]) => void;
  selectedLabels?: Array<{ value: string | number; label: string }>;
  name?: string;
}) {
  const [search, setSearch] = useState("");
  const { token, user } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const q = useDebounced(search);
  const scope = JSON.stringify([token, user?.organization_id, user?.branch_id,
    user?.active_role_group_name, source, kind, exclude, project]);
  const labels = useRef({ scope, values: new Map<string, string>() });
  if (labels.current.scope !== scope) labels.current = { scope, values: new Map() };
  type ChoicePage = {
    count: number;
    next: string | null;
    selected?: { id: number; label: string } | null;
    results: { id: number; label?: string; name?: string; code?: string }[];
  };
  const query = useInfiniteQuery({
    queryKey: ["records", token, user?.organization_id, user?.branch_id,
      user?.active_role_group_name, "choices", source, kind, exclude, project, value, q],
    enabled: !!token && active,
    initialPageParam: 1,
    queryFn: ({ pageParam }) => recordsApi<ChoicePage>(token,
      source === "file-plan"
        ? `file-plan/?${new URLSearchParams({ q, page: String(pageParam), page_size: "20", scope: "all", ...(value ? { selected_choice: String(value) } : {}) })}`
        : `choices/${kind}/?${new URLSearchParams({ q, page: String(pageParam), ...(exclude ? { exclude } : {}), ...(project ? { project } : {}), ...(value ? { selected: String(value) } : {}) })}`),
    getNextPageParam: (last, pages) => last.next ? pages.length + 1 : undefined,
  });
  const rows = [...new Map((query.data?.pages.flatMap((page) => page.results) || [])
    .map((item) => [item.id, item])).values()];
  const selected = query.data?.pages[0]?.selected;
  const selectedMany = useRecords<{ selected_choices: Array<{ id: number; label: string }> }>(
    `choices/${kind}/?${new URLSearchParams({ selected_many: multipleValues?.join(",") || "", ...(exclude ? { exclude } : {}) })}`,
    !!multipleValues?.length,
  );
  const choices = rows.map((item) => ({
    value: item.id,
    label: item.label || [item.code, item.name].filter(Boolean).join(" \u2014 "),
  }));
  for (const choice of choices) labels.current.values.set(String(choice.value), choice.label);
  if (selected) labels.current.values.set(String(selected.id), selected.label);
  for (const choice of selectedLabels) labels.current.values.set(String(choice.value), choice.label);
  for (const choice of selectedMany.data?.selected_choices || []) labels.current.values.set(String(choice.id), choice.label);
  const currentLabel = labels.current.values.get(String(value)) || selectedLabel;
  if (value && !search && !rows.some((item) => String(item.id) === String(value)))
    choices.unshift({
      value: Number(value),
      label: currentLabel || "Selected item",
    });
  return (
    <div className="min-w-0 space-y-2" data-field={name || kind}>
      <Pick label={label} value={value} onChange={onChange} choices={search !== q ? [] : choices}
        multipleValues={multipleValues} onMultipleChange={onMultipleChange}
        selectedChoices={(multipleValues || []).map((id) => ({ value: id, label: labels.current.values.get(id) || `Classification ${id}` }))}
        selectedLabel={currentLabel}
        search={search} onSearchChange={setSearch} loading={query.isFetching || search !== q}
        footer={query.isError ? (
          <p role="alert" className="text-sm text-destructive">
            {query.error.message}{" "}
            <button type="button" className="underline" onClick={() => query.refetch()}>Retry</button>
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
            <span>{query.isFetching || search !== q ? "Finding choices..."
              : !rows.length && q ? "No matching choices."
              : `${rows.length} of ${query.data?.pages[0]?.count || 0} available`}</span>
            {query.hasNextPage && (
              <Button type="button" size="sm" variant="ghost" disabled={query.isFetching || search !== q}
                onClick={() => void query.fetchNextPage()}>Load more choices</Button>
            )}
          </div>
        )} />
    </div>
  );
}

export function FileFeedback({
  file,
  progress,
}: {
  file: File | null;
  progress?: number | null;
}) {
  return (
    <div className="space-y-1 text-sm text-muted-foreground">
      <p>
        Choose a nonempty file, up to 20 MiB. PDF, image and text previews are
        available in capture and the document workspace; other formats download.
      </p>
      {file && (
        <p
          className={
            file.size > 20 * 1024 * 1024 || !file.size ? "text-destructive" : ""
          }
        >
          {file.name} ({(file.size / 1024 / 1024).toFixed(2)} MiB)
        </p>
      )}
      {progress != null && (
        <div role="status">
          <label>
            Upload {progress}%
            <progress className="block w-full" max={100} value={progress} />
          </label>
        </div>
      )}
    </div>
  );
}

export function compatibleMetadata(
  fields: Field[],
  values: Record<string, unknown>,
) {
  return Object.fromEntries(
    Object.entries(values).filter(([code]) =>
      fields.some((field) => field.code === code),
    ),
  );
}

export function HistoryChanges({
  before,
  after,
  names = {},
}: {
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  names?: Record<string, string>;
}) {
  const flatten = (snapshot: Record<string, unknown>) => {
    const result: Record<string, unknown> = { ...snapshot };
    for (const key of [
      "revision",
      "template",
      "standard_requirements",
      "labels",
      "classification_path",
      "classification_locations",
      "metadata",
    ])
      delete result[key];
    if (Array.isArray(snapshot.classification_path))
      result.classification =
        snapshot.classification_path
          .map((node) => (node as { name: string }).name)
          .join(" / ") || "Not set";
    if (Array.isArray(snapshot.classification_locations) && snapshot.classification_locations.length)
      result.classification = recordClassificationLabel({ classification: Number(snapshot.classification),
        classification_locations: snapshot.classification_locations as RecordDocument["classification_locations"] });
    const labels = snapshot.labels as Record<string, string> | undefined;
    Object.assign(result, labels || {});
    const fields = Array.isArray(snapshot.template)
      ? (snapshot.template as Field[])
      : [];
    for (const [code, value] of Object.entries(
      (snapshot.metadata as Record<string, unknown>) || {},
    ))
      result[
        `Metadata: ${fields.find((field) => field.code === code)?.name || readable(code)}`
      ] = value;
    return result;
  };
  const left = flatten(before),
    right = flatten(after);
  const keys = [
    ...new Set([...Object.keys(left), ...Object.keys(right)]),
  ].filter((key) => JSON.stringify(left[key]) !== JSON.stringify(right[key]));
  const display = (value: unknown) =>
    value == null || value === ""
      ? "Not set"
      : typeof value === "boolean"
        ? value
          ? "Yes"
          : "No"
        : typeof value === "object"
          ? JSON.stringify(value)
          : String(value);
  return (
    <dl className="grid gap-2 text-sm">
      {keys.map((key) => (
        <div key={key}>
          <dt className="font-medium">{names[key] || readable(key)}</dt>
          <dd className="break-words text-muted-foreground">
            {display(left[key])} to {display(right[key])}
          </dd>
        </div>
      ))}
    </dl>
  );
}
