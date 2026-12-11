import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { readable, recordClassificationLabel, useRecords, type Field, type RecordDocument } from "./shared";
import { DocumentFields, DocumentSection } from "./document-panels";
import { VersionComparison } from "./version-comparison";

type Snapshot = Record<string, unknown>;
type Activity = RecordDocument["events"][number];
type Change = { label: string; before: string; after: string };
const object = (value: unknown): Snapshot =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Snapshot)
    : {};
const empty = (value: unknown) => value == null || value === "";
const statusNames: Record<string, string> = {
  record: "Official record",
  draft: "Draft",
  in_progress: "In review",
  disposition_pending: "Awaiting second officer",
};
const dateValue = (value: unknown) => {
  if (empty(value)) return "Not set";
  const parsed = new Date(
    String(value).length === 10 ? `${value}T00:00:00` : String(value),
  );
  return Number.isNaN(parsed.getTime())
    ? String(value)
    : parsed.toLocaleDateString("en-GB", {
        day: "2-digit",
        month: "short",
        year: "numeric",
      });
};
function display(value: unknown): string {
  if (empty(value)) return "Not set";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value))
    return value.length ? value.map(display).join(", ") : "None";
  return typeof value === "object" ? "Updated value" : String(value);
}
export const activityTitle = (action: string) =>
  (
    ({
      captured: "Document captured",
      version_added: "New version uploaded",
      metadata_changed: "Document details updated",
      reclassified: "Filing location changed",
      register: "Document registered",
      declare: "Declared an official record",
      archive: "Record archived",
      publish: "Published internally",
      registry_route: "Correspondence assigned",
      registry_dispatch: "Correspondence dispatched",
      registry_complete: "Correspondence completed",
      checkout: "Document checked out",
      checkin: "Document checked in",
      hold: "Legal hold placed",
      "release-hold": "Legal hold released",
      "grant-access": "Access granted",
      "revoke-access": "Access removed",
      "request-disposition": "Disposition requested",
      "approve-disposition": "Disposition approved",
      linked: "Work item linked",
      link: "Work item linked",
      unlinked: "Work item unlinked",
      workflow_in_progress: "Submitted for approval",
      workflow_approved: "Document approved",
      workflow_rejected: "Document rejected",
      workflow_draft: "Returned to draft",
      legacy_adopted: "Existing document imported",
    }) as Record<string, string>
  )[action] || readable(action);

/** Compare saved business values; use saved labels, never today's names for past IDs. */
export function activityChanges(before: Snapshot, after: Snapshot): Change[] {
  const changes: Change[] = [];
  const add = (
    label: string,
    left: unknown,
    right: unknown,
    format = display,
  ) => {
    if (
      JSON.stringify(left) === JSON.stringify(right) ||
      (empty(left) && empty(right))
    )
      return;
    changes.push({ label, before: format(left), after: format(right) });
  };
  const fields: Record<string, string> = {
    reference: "Reference",
    title: "Title",
    document_type: "Document type",
    department: "Department",
    business_function: "Business function",
    subject: "Subject",
    description: "Description",
    originator: "Originator",
    sender: "Sender",
    recipient: "Recipient",
    confidentiality: "Confidentiality",
    record_status: "Record status",
    workflow_status: "Approval",
    workflow_stage: "Approval stage",
    current_version: "Version",
    keywords: "Keywords",
    project_access_only: "Access limited to project members",
  };
  for (const [key, label] of Object.entries(fields))
    add(label, before[key], after[key], (value) =>
      empty(value)
        ? "Not set"
        : key === "workflow_status" && value === "draft"
          ? "Not submitted"
          : ["record_status", "workflow_status", "confidentiality"].includes(
                key,
              )
            ? statusNames[String(value)] || readable(String(value))
            : display(value),
    );
  for (const [key, label] of Object.entries({
    document_date: "Document date",
    received_date: "Received date",
    review_date: "Review date",
    registered_at: "Registration date",
    declared_at: "Declaration date",
    retention_due: "Retention due",
  }))
    add(label, before[key], after[key], dateValue);
  const leftLabels = object(before.labels),
    rightLabels = object(after.labels);
  for (const [key, label] of Object.entries({
    owner: "Owner",
    custodian: "Custodian",
    data_class: "Document template",
    retention_schedule: "Retention schedule",
  })) {
    if (!empty(leftLabels[key]) || !empty(rightLabels[key]))
      add(label, leftLabels[key], rightLabels[key]);
    else if (
      before[key] !== after[key] &&
      !(empty(before[key]) && empty(after[key]))
    )
      changes.push({
        label,
        before: empty(before[key]) ? "Not set" : "Previously assigned",
        after: empty(after[key]) ? "Not set" : "Assignment updated",
      });
  }
  const path = (snapshot: Snapshot) =>
    Array.isArray(snapshot.classification_locations) && snapshot.classification_locations.length
      ? recordClassificationLabel({ classification: Number(snapshot.classification), classification_locations: snapshot.classification_locations as RecordDocument["classification_locations"] })
      :
    Array.isArray(snapshot.classification_path)
      ? snapshot.classification_path
          .map((node) => object(node).name)
          .filter(Boolean)
          .join(" / ")
      : undefined;
  add("Filing location", path(before), path(after));
  const leftRegistry = object(before.registry),
    rightRegistry = object(after.registry);
  for (const [key, label] of Object.entries({
    direction: "Correspondence type",
    assigned_department: "Assigned department",
    due_date: "Response due",
    dispatched_at: "Dispatch date",
    completed_at: "Completion date",
    dispatch_method: "Dispatch method",
    dispatch_reference: "Dispatch reference",
  }))
    add(
      label,
      leftRegistry[key],
      rightRegistry[key],
      key.endsWith("_at") || key.endsWith("_date")
        ? dateValue
        : key === "direction"
          ? (value) => (empty(value) ? "Not set" : readable(String(value)))
          : display,
    );
  for (const [key, label] of Object.entries({
    assigned_to: "Assigned officer",
    response_document: "Response document",
  })) {
    if (
      leftRegistry[key] !== rightRegistry[key] &&
      !(empty(leftRegistry[key]) && empty(rightRegistry[key]))
    )
      changes.push({
        label,
        before: empty(leftRegistry[key])
          ? "Not assigned"
          : "Previously assigned",
        after: empty(rightRegistry[key])
          ? "Assignment removed"
          : empty(leftRegistry[key])
            ? "Assigned"
            : key === "assigned_to"
              ? "Assigned to another officer"
              : "Linked to another response",
      });
  }
  const leftMetadata = object(before.metadata),
    rightMetadata = object(after.metadata);
  const templates = [
    ...(Array.isArray(after.template) ? after.template : []),
    ...(Array.isArray(before.template) ? before.template : []),
  ] as Field[];
  for (const code of new Set([
    ...Object.keys(leftMetadata),
    ...Object.keys(rightMetadata),
  ])) {
    const field = templates.find((item) => item.code === code);
    const format = (value: unknown, snapshot: Snapshot) => {
      const historical = (
        Array.isArray(snapshot.template) ? (snapshot.template as Field[]) : []
      ).find((item) => item.code === code);
      const named = (item: unknown) =>
        historical?.options?.find(
          (option) => String(option.value) === String(item),
        )?.label || display(item);
      return Array.isArray(value)
        ? value.map(named).join(", ") || "None"
        : historical?.field_type === "date"
          ? dateValue(value)
          : named(value);
    };
    if (
      JSON.stringify(leftMetadata[code]) !==
        JSON.stringify(rightMetadata[code]) &&
      !(empty(leftMetadata[code]) && empty(rightMetadata[code]))
    )
      changes.push({
        label: field?.name || readable(code),
        before: format(leftMetadata[code], before),
        after: format(rightMetadata[code], after),
      });
  }
  for (const [key, label] of Object.entries({
    related_documents: "Related documents",
    links: "Work item links",
  })) {
    if (JSON.stringify(before[key] || []) !== JSON.stringify(after[key] || []))
      changes.push({
        label,
        before: `${Array.isArray(before[key]) ? before[key].length : 0} linked`,
        after: `${Array.isArray(after[key]) ? after[key].length : 0} linked (updated)`,
      });
  }
  if ("checked_out_by" in before && "checked_out_by" in after)
    add(
      "Editing lock",
      before.checked_out_by != null,
      after.checked_out_by != null,
      (locked) => (locked ? "Checked out" : "Not checked out"),
    );
  return changes;
}

export function DocumentHistory({
  isActive,
  canViewRecord,
  document,
  onReviewChecks,
}: {
  isActive: boolean;
  canViewRecord: boolean;
  document?: RecordDocument;
  onReviewChecks?: () => void;
}) {
  const [cursors, setCursors] = useState<string[]>([""]);
  const [page, setPage] = useState(0);
  const cursor = cursors[page];
  const params = new URLSearchParams({ page_size: "3", ...(cursor ? { cursor } : {}) });
  const history = useRecords<{ results: Activity[]; has_more: boolean; next_cursor: string | null; previous_snapshot: Snapshot | null }>(
    `documents/${document?.id}/history/events/?${params}`, !!document && isActive,
  );
  const events = history.data?.results || [];
  const [selected, setSelected] = useState<Activity | null>(null);
  const [contentVersion, setContentVersion] = useState<number | null>(null);
  const contentAction = (event: Activity) => {
    const version = Number(event.snapshot.current_version);
    return canViewRecord && event.action === "version_added" && document?.record_status !== "disposed" &&
      Number.isSafeInteger(version) && version > 1
      ? <Button variant="outline" size="sm" onClick={() => { setSelected(null); setContentVersion(version); }}>View content changes</Button> : null;
  };
  const earlier = (event: Activity) =>
    events[events.findIndex((item) => item.id === event.id) + 1]?.snapshot ||
    history.data?.previous_snapshot ||
    {};
  const timestamp = (value: string) =>
    new Date(value).toLocaleString("en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  return (
    <div
      className="records-document-history"
      aria-label="Document activity history"
    >
      <div className="records-history-heading">
        <h2>Activity history</h2>
        <span>Page {page + 1}</span>
      </div>
      {history.isLoading && <p role="status">Loading activity…</p>}
      {history.isError && <div role="alert"><p>{history.error.message}</p><Button variant="outline" size="sm" onClick={() => { setCursors([""]); if (page === 0) void history.refetch(); else setPage(0); }}>Start again</Button></div>}
      {history.data && !events.length && <p>No activity has been recorded yet.</p>}
      <ol>
        {events.map((event) => (
          <li key={event.id}>
            <h3>{activityTitle(event.action)}</h3>
            <p className="records-history-actor">
              {event.actor__username || "System"} ·{" "}
              <time dateTime={event.created_at}>
                {timestamp(event.created_at)}
              </time>
            </p>
            {event.reason && (
              <p className="records-history-reason">{event.reason}</p>
            )}
            <div className="records-history-actions">
            <Button
              variant="ghost"
              size="sm"
              aria-label={`View activity: ${activityTitle(event.action)}`}
              onClick={() => setSelected(event)}
            >
              View activity
            </Button>
            {contentAction(event)}
            </div>
          </li>
        ))}
      </ol>
      {events.length > 0 && (
        <nav
          className="records-history-pagination"
          aria-label="History pagination"
        >
          <span>
            Showing {events.length} activities
          </span>
          <Button
            variant="outline"
            size="sm"
            aria-label="Previous history page"
            disabled={page === 0 || history.isFetching}
            onClick={() => setPage(page - 1)}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            aria-label="Next history page"
            disabled={!history.data?.has_more || !history.data.next_cursor || history.isFetching}
            onClick={() => { const next = history.data?.next_cursor; if (next) { setCursors(current => [...current.slice(0, page + 1), next]); setPage(page + 1); } }}
          >
            Next
          </Button>
        </nav>
      )}
      <Dialog
        open={!!selected && isActive}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
      >
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>
              {selected ? activityTitle(selected.action) : "Document activity"}
            </DialogTitle>
          </DialogHeader>
          {selected && (
            <div className="records-activity-details space-y-5">
              <p>
                {selected.actor__username || "System"} ·{" "}
                {timestamp(selected.created_at)}
              </p>
              {selected.reason && (
                <section>
                  <h2 className="font-semibold">Reason</h2>
                  <p className="whitespace-pre-wrap break-words">
                    {selected.reason}
                  </p>
                </section>
              )}
              <section>
                <h2 className="mb-3 font-semibold">What changed</h2>
                {contentAction(selected)}
                <dl className="space-y-4">
                  {activityChanges(earlier(selected), selected.snapshot).map(
                    (change) => (
                      <div key={change.label}>
                        <dt className="font-medium">{change.label}</dt>
                        <dd className="break-words text-muted-foreground">
                          {Object.keys(earlier(selected)).length ? (
                            <>
                              <span>{change.before}</span>
                              <span className="mx-2" aria-hidden="true">
                                →
                              </span>
                              <span className="sr-only"> changed to </span>
                            </>
                          ) : null}
                          {change.after}
                        </dd>
                      </div>
                    ),
                  )}
                </dl>
                {!activityChanges(earlier(selected), selected.snapshot)
                  .length && (
                  <p>
                    {selected.action === "checkin"
                      ? !("checked_out_by" in earlier(selected)) ||
                        !("checked_out_by" in selected.snapshot)
                        ? "The document was checked in. Editing-lock details were not recorded in both activity records."
                        : "The document was checked in. No file or filing details changed."
                      : selected.action === "checkout"
                        ? "The document was reserved for editing. No file or filing details changed."
                        : "This activity was recorded without changes to the document details."}
                  </p>
                )}
              </section>
              {canViewRecord && (
                <DocumentSection
                  title="Activity record"
                  label="View activity record"
                  summary="View the document details saved when this activity happened."
                >
                  <p>
                    {activityTitle(selected.action)} ?{" "}
                    {selected.actor__username || "System"} ?{" "}
                    {timestamp(selected.created_at)}
                  </p>
                  <DocumentFields
                    label="Saved document details"
                    fields={[
                      [
                        "Editing lock",
                        !("checked_out_by" in selected.snapshot)
                          ? "Not recorded"
                          : selected.snapshot.checked_out_by != null
                            ? "Checked out"
                            : "Not checked out",
                      ],
                      ...activityChanges({}, selected.snapshot)
                        .filter((change) => change.label !== "Editing lock")
                        .map((change): [string, string] => [
                          change.label,
                          change.after,
                        ]),
                    ]}
                  />
                </DocumentSection>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={contentVersion !== null && isActive} onOpenChange={open => { if (!open) setContentVersion(null); }}>
        <DialogContent className="max-w-6xl">
          <DialogHeader><DialogTitle>Saved document content changes</DialogTitle></DialogHeader>
          <p className="text-sm text-muted-foreground">Compare the saved versions. The activity identifies who saved the version; it does not identify the author of each individual word.</p>
          {document && contentVersion !== null && <VersionComparison key={contentVersion} document={document} initialBefore={contentVersion - 1} initialAfter={contentVersion} initialMode="text" onReviewChecks={() => { setContentVersion(null); onReviewChecks?.(); }} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}
