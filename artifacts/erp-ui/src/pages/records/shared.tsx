import { useWorkspaceTab } from "@/context/workspace-context";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/context/use-auth";
import { parseFormErrors, apiErrorFromResponse } from "@/lib/api-errors";
import { Input } from "@/components/ui/input";
import { useId, type ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { ChoicePicker } from "./choice-picker";

export type Choice = {
  id: number;
  name: string;
  code?: string;
  parent?: number | null;
  parents?: number[];
  effective_data_class?: number | null;
  data_class?: number | null;
  standard_requirements?: Record<string, boolean>;
};
export type Field = {
  code: string;
  name: string;
  field_type: string;
  required: boolean;
  condition: Record<string, unknown>;
  parent: string | null;
  options: Array<{ value: string; label: string; parent_value?: string }>;
};
export type Config = Record<string, Choice[]> & {
  users: Array<{ user_id: number; user__username: string }>;
  branches: Choice[];
};
export type RecordDocument = {
  local_integrations?: { projects: boolean; ticketing: boolean };
  id: number;
  role_restricted: boolean;
  created_at?: string;
  updated_at?: string;
  current_file_name?: string;
  standard_requirements?: Record<string, boolean>;
  classification_path?: Array<{ id: number; name: string; code: string }>;
  classification_locations?: Array<{ id: number; name: string; code: string; parents: number[] }>;
  readiness?: {
    registration: Record<string, string>;
    submission: Record<string, string>;
    disposition: string[];
    disposition_requested_by: string | null;
    retention_policy: Record<string, unknown>;
  };
  review_id?: number | null;
  parent_label?: { id: number; reference: string; title: string } | null;
  related_document_labels?: Array<{
    id: number;
    reference: string;
    title: string;
  }>;
  access_summary?: {
    owner: string;
    custodian: string | null;
    sharing: string;
    confidentiality: string;
    note: string;
  };
  reference: string;
  title: string;
  description: string;
  department: string;
  document_type: string;
  subject: string;
  business_function: string;
  originator: string;
  sender: string;
  recipient: string;
  document_date: string | null;
  received_date: string | null;
  review_date: string | null;
  registered_at: string | null;
  declared_at: string | null;
  retention_due: string | null;
  data_class: number | null;
  classification: number | null;
  classification_code: string;
  data_class_name?: string;
  owner_name?: string;
  branch: number | null;
  confidentiality: string;
  record_status: string;
  workflow_status: string;
  workflow_stage: string;
  metadata: Record<string, unknown>;
  keywords: string[];
  related_documents: number[];
  revision: number;
  current_version: number;
  legal_hold: boolean;
  can_edit: boolean;
  checked_out_by: number | null;
  template: Field[];
  owner: number;
  custodian: number | null;
  retention_schedule: number | null;
  parent: number | null;
  versions: Array<{
    id: number;
    number: number;
    original_name: string;
    content_type?: string;
    size_bytes?: number;
    change_reason: string;
    description: string;
    uploaded_by_name: string;
    uploaded_at: string;
    sha256: string;
    is_signed: boolean;
    superseded: boolean;
    approval_status: string;
    extraction_status: string;
    capture_settings?: { profile_name?: string; ocr_language?: string; ocr_enabled?: boolean; max_pages?: number };
    inspection: Record<string, string | number>;
    download_url: string;
  }>;
  events: Array<{
    id: number;
    action: string;
    reason: string;
    actor__username: string;
    created_at: string;
    snapshot: Record<string, unknown>;
  }>;
  holds: Array<{
    id: number;
    reason: string;
    placed_at: string;
    released_at: string | null;
  }>;
  links: Array<{
    id: number;
    project_label?: string;
    task_label?: string;
    milestone_label?: string;
    issue_label?: string;
    project_id: number | null;
    task_id: number | null;
    milestone_id: number | null;
    issue_id: number | null;
    purpose: string;
  }>;
  access: Array<{
    id: number;
    user_id: number;
    user__username?: string;
    can_edit: boolean;
  }>;
  registry: {
    direction: string;
    assigned_to: number | null;
    assigned_to_name?: string;
    response_document?: number | null;
    response_document_label?: string;
    dispatch_method?: string;
    dispatch_reference?: string;
    assigned_department: string;
    due_date: string | null;
    dispatched_at: string | null;
    completed_at: string | null;
  } | null;
};

export async function recordsApi<T>(
  token: string | null,
  path: string,
  method = "GET",
  data?: unknown,
  onProgress?: (value: number) => void,
): Promise<T> {
  if (data instanceof FormData && onProgress) {
    return new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open(
        method,
        path.startsWith("/api/") ? path : `/api/records/${path}`,
      );
      xhr.setRequestHeader("Authorization", `Token ${token}`);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable)
          onProgress(Math.round((event.loaded / event.total) * 100));
      };
      xhr.onerror = () =>
        reject(
          new Error(
            "Check your connection and try again. Your entries have been preserved.",
          ),
        );
      xhr.onload = async () => {
        if (xhr.status < 200 || xhr.status >= 300)
          reject(
            await apiErrorFromResponse(
              new Response(xhr.responseText, { status: xhr.status }),
            ),
          );
        else {
          try {
            resolve(
              xhr.status === 204
                ? (undefined as T)
                : JSON.parse(xhr.responseText),
            );
          } catch {
            reject(
              new Error(
                "The server response could not be read. Refresh before repeating the upload.",
              ),
            );
          }
        }
      };
      xhr.send(data);
    });
  }
  const multipart = data instanceof FormData;
  const response = await fetch(
    path.startsWith("/api/") ? path : `/api/records/${path}`,
    {
      method,
      headers: {
        Authorization: `Token ${token}`,
        ...(!multipart && data !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
      },
      body:
        data === undefined
          ? undefined
          : multipart
            ? data
            : JSON.stringify(data),
    },
  );
  if (!response.ok)
    throw await apiErrorFromResponse(
      response,
      "The records request could not be completed.",
    );
  return response.status === 204 ? (undefined as T) : response.json();
}

export function useRecords<T>(path: string, enabled = true, options?: { suppressGlobalError?: boolean }) {
  const isActive = useWorkspaceTab()?.active !== false;
  const { token, user } = useAuth();
  return useQuery<T>({
    meta: { suppressGlobalError: options?.suppressGlobalError },
    queryKey: [
      "records",
      token,
      user?.organization_id,
      user?.branch_id,
      user?.active_role_group_name,
      path,
    ],
    enabled: !!token && enabled && isActive,
    // Refresh when a workspace tab becomes active; another reviewer may have
    // changed the document while this tab was in the background.
    staleTime: 0,
    queryFn: () => recordsApi<T>(token, path),
  });
}

export async function downloadRecord(
  token: string | null,
  url: string,
  name: string,
) {
  const response = await fetch(url, {
    headers: { Authorization: `Token ${token}` },
  });
  if (!response.ok)
    throw await apiErrorFromResponse(
      response,
      "The document could not be downloaded.",
    );
  const objectUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export const selectClass =
  "h-10 w-full rounded-md border bg-background px-3 text-sm";
export const labelClass = "grid min-w-0 gap-1.5 text-sm font-medium";
export const readable = (value: string) =>
  (
    ({
      data_class: "Document template",
      classification: "File plan location",
      record: "Official record",
      in_progress: "In review",
      published: "Published internally",
    })[value] || value
  )
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
export const date = (value?: string | null) =>
  value ? new Date(value).toLocaleDateString() : "Not set";

export function classificationDataClass(
  config: Config | undefined,
  id: string | number | null | undefined,
): number | null {
  const seen = new Set<number>();
  let node = config?.classifications.find((c) => c.id === Number(id));
  if (node && "effective_data_class" in node) return node.effective_data_class ?? null;
  while (node && !seen.has(node.id)) {
    seen.add(node.id);
    if (node.data_class) return node.data_class;
    node = config?.classifications.find((c) => c.id === node?.parent);
  }
  return null;
}

export function Pick({
  label,
  value,
  onChange,
  choices,
  optional = true,
  name,
  error,
  search,
  onSearchChange,
  footer,
  loading,
  hideLabel = false,
  selectedLabel,
  multipleValues,
  onMultipleChange,
  selectedChoices,
}: {
  label: string;
  value: string | number | null | undefined;
  onChange: (value: string) => void;
  choices: Array<{ value: string | number; label: string }>;
  optional?: boolean;
  name?: string;
  error?: unknown;
  search?: string;
  onSearchChange?: (value: string) => void;
  footer?: ReactNode;
  loading?: boolean;
  hideLabel?: boolean;
  selectedLabel?: string;
  multipleValues?: string[];
  onMultipleChange?: (values: string[]) => void;
  selectedChoices?: Array<{ value: string | number; label: string }>;
}) {
  const id = useId();
  const invalid = !!(name && parseFormErrors(error).fields[name]?.length);
  return (
    <div className={labelClass} data-field={name}>
      <label htmlFor={id} className={hideLabel ? "sr-only" : undefined}>{label}</label>
      <ChoicePicker {...{ id, label, value, onChange, choices, optional, name, invalid,
        search, onSearchChange, footer, loading, selectedLabel, multipleValues, onMultipleChange, selectedChoices }} />
      {name && <FieldError error={error} name={name} />}
    </div>
  );
}

export function RecordStatus({ value }: { value: string }) {
  const tone = ["record", "approved", "published", "completed"].includes(value)
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : ["registered", "in_progress", "pending"].includes(value)
      ? "border-amber-200 bg-amber-50 text-amber-800"
      : ["restricted", "rejected", "overdue", "disposition_pending"].includes(
            value,
          )
        ? "border-rose-200 bg-rose-50 text-rose-800"
        : "border-border bg-muted/40 text-muted-foreground";
  return (
    <Badge
      variant="outline"
      className={`whitespace-nowrap font-medium ${tone}`}
    >
      {readable(value)}
    </Badge>
  );
}

export function MetadataInputs({
  fields,
  values,
  onChange,
  error,
}: {
  fields: Field[];
  values: Record<string, unknown>;
  onChange: (values: Record<string, unknown>) => void;
  error?: unknown;
}) {
  function update(code: string, value: unknown) {
    const next = { ...values, [code]: value };
    // Clear linked descendants when their parent changes.
    const pending = [code];
    const cleared = new Set<string>();
    while (pending.length) {
      const parent = pending.pop();
      for (const field of fields)
        if (field.parent === parent && !cleared.has(field.code)) {
          delete next[field.code];
          cleared.add(field.code);
          pending.push(field.code);
        }
    }
    onChange(next);
  }
  return (
    <>
      {fields
        .filter((f) =>
          Object.entries(f.condition).every(([key, value]) => {
            const parent = fields.find((field) => field.code === key);
            if (parent && ["number", "currency"].includes(parent.field_type))
              return (
                values[key] != null &&
                values[key] !== "" &&
                Number.isFinite(Number(values[key])) &&
                Number(values[key]) === Number(value)
              );
            return values[key] === value;
          }),
        )
        .map((f) => {
          const label = `${f.name}${f.required ? " *" : ""}`;
          if (f.field_type === "lookup")
            return (
              <Pick
                key={f.code}
                label={label}
                name={`metadata.${f.code}`}
                error={error}
                value={String(values[f.code] ?? "")}
                onChange={(v) => update(f.code, v)}
                choices={f.options
                  .filter(
                    (o) => !f.parent || o.parent_value === values[f.parent],
                  )
                  .map((o) => ({ value: o.value, label: o.label }))}
              />
            );
          if (f.field_type === "boolean")
            return (
              <Pick
                key={f.code}
                label={label}
                name={`metadata.${f.code}`}
                error={error}
                value={
                  values[f.code] === undefined || values[f.code] === null
                    ? ""
                    : String(values[f.code])
                }
                onChange={(v) => update(f.code, v === "" ? null : v === "true")}
                choices={[
                  { value: "true", label: "Yes" },
                  { value: "false", label: "No" },
                ]}
              />
            );
          return (
            <label key={f.code} className={labelClass}>
              {label}
              <Input
                type={
                  f.field_type === "date"
                    ? "date"
                    : ["number", "currency"].includes(f.field_type)
                      ? "number"
                      : "text"
                }
                name={`metadata.${f.code}`}
                aria-required={f.required}
                aria-invalid={!!parseFormErrors(error).fields[f.code]?.length}
                step="any"
                value={String(values[f.code] ?? "")}
                onChange={(e) =>
                  update(
                    f.code,
                    ["number", "currency"].includes(f.field_type) &&
                      e.target.value !== ""
                      ? Number(e.target.value)
                      : e.target.value,
                  )
                }
              />
              <FieldError error={error} name={f.code} />
            </label>
          );
        })}
    </>
  );
}

export function standardRequirements(
  config: Config | undefined,
  classId: string | number | null | undefined,
): Record<string, boolean> {
  const chain: Choice[] = [],
    seen = new Set<number>();
  let item = config?.["data-classes"]?.find((c) => c.id === Number(classId));
  while (item && !seen.has(item.id)) {
    chain.unshift(item);
    seen.add(item.id);
    item = config?.["data-classes"]?.find((c) => c.id === item?.parent);
  }
  return Object.assign({}, ...chain.map((c) => c.standard_requirements || {}));
}
export function classificationLabel(
  config: Config | undefined,
  id: number,
): string {
  if (!config?.classifications?.some((node) => node.id === id)) return "";
  return recordClassificationLabel({ classification: id, classification_locations: config.classifications.map((node) => ({
    id: node.id, name: node.name, code: node.code || "", parents: node.parents ?? (node.parent ? [node.parent] : []),
  })) });
}

/** Compact all-parent paths; cap display only, retaining every edge in API/history. */
export function recordClassificationLabel(document: PickRecordLocation): string {
  const nodes = new Map(document.classification_locations?.map((node) => [node.id, node]));
  if (!nodes.size || !document.classification) return document.classification_path?.map((node) => node.name).join(" / ") || "Unclassified";
  const paths: string[] = [];
  const pending = [{ id: document.classification, names: [] as string[], seen: new Set<number>() }];
  while (pending.length && paths.length < 20) {
    const item = pending.pop()!;
    const node = nodes.get(item.id);
    if (!node || item.seen.has(item.id)) continue;
    const names = [node.name, ...item.names];
    const seen = new Set(item.seen).add(item.id);
    if (!node.parents.length) paths.push(names.join(" / "));
    else for (const parent of node.parents) pending.push({ id: parent, names, seen });
  }
  return [...paths, ...(pending.length ? ["Additional parent locations"] : [])].join("; ");
}
type PickRecordLocation = Pick<RecordDocument, "classification" | "classification_path" | "classification_locations">;

export function FieldError({ error, name }: { error: unknown; name: string }) {
  const messages =
    parseFormErrors(error).fields[name] ||
    parseFormErrors(error).fields[name.replace(/^metadata\./, "")] ||
    [];
  return messages.length ? (
    <span className="text-xs font-normal text-destructive" role="status">
      {messages.join(" ")}
    </span>
  ) : null;
}
