import { useWorkspaceTab } from "@/context/workspace-context";
import { CaptureProfilePicker } from "./capture-profile-picker";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "wouter";
import { useAuth } from "@/context/use-auth";
import { Button } from "@/components/ui/button";
import { WorkspaceIconButton } from '@/components/erp/workspace/compact-workspace';
import { Files } from 'lucide-react';
import { Input } from "@/components/ui/input";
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
  Pick,
  RecordDocument,
  labelClass,
  readable,
  recordsApi,
  standardRequirements,
  useRecords,
} from "./shared";
import {
  ErrorSummary,
  FileFeedback,
  SearchChoice,
  useUnsavedWarning,
} from "./experience";

type IntakeFile = {
  file: File;
  title: string;
  result?: RecordDocument;
  error?: string;
};

export function BatchCapture({ iconOnly = false }: { iconOnly?: boolean } = {}) {
  const isActive = useWorkspaceTab()?.active !== false;
  const { token } = useAuth();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<IntakeFile[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({
    confidentiality: "internal",
  });
  const [metadata, setMetadata] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const config = useRecords<Config>("configuration/", open);
  const fields = useRecords<Field[]>(
    `templates/${draft.data_class}/`,
    open && !!draft.data_class,
  );
  const required = standardRequirements(config.data, draft.data_class);
  const canClose = useUnsavedWarning(
    open && files.some((item) => !item.result),
  );
  const addFiles = (selected: FileList | null) => {
    if (!selected) return;
    setFiles((old) => [
      ...old,
      ...Array.from(selected).map((file) => ({
        file,
        title: file.name.replace(/\.[^.]+$/, ""),
      })),
    ]);
  };
  async function capture(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    // Each result is retained. Retry sends only failed/unsubmitted rows.
    for (let index = 0; index < files.length; index++) {
      const item = files[index];
      if (item.result) continue;
      try {
        if (!item.file.size || item.file.size > 20 * 1024 * 1024)
          throw new Error("Choose a nonempty file of 20 MiB or smaller.");
        if (!item.title.trim()) throw new Error("Enter a document title.");
        const data: Record<string, unknown> = {
          ...draft,
          title: item.title.trim(),
          metadata,
          keywords: (draft.keywords || "")
            .split(",")
            .map((v) => v.trim())
            .filter(Boolean),
        };
        for (const key of [
          "data_class",
          "classification",
          "branch",
          "custodian",
          "retention_schedule",
        ])
          data[key] = draft[key] ? Number(draft[key]) : null;
        for (const key of ["document_date", "received_date", "review_date"])
          data[key] = draft[key] || null;
        if (!draft.direction) delete data.direction;
        const form = new FormData();
        form.set("data", JSON.stringify(data));
        form.set("file", item.file);
        setProgress(0);
        const result = await recordsApi<RecordDocument>(
          token,
          "documents/",
          "POST",
          form,
          setProgress,
        );
        setFiles((old) =>
          old.map((row, i) =>
            i === index ? { ...row, result, error: undefined } : row,
          ),
        );
      } catch (failure) {
        setFiles((old) =>
          old.map((row, i) =>
            i === index ? { ...row, error: (failure as Error).message } : row,
          ),
        );
        setError(failure);
      }
    }
    await client.invalidateQueries({ queryKey: ["records"] });
    setBusy(false);
    setProgress(null);
  }
  return (
    <>
      {iconOnly ? <WorkspaceIconButton label="Bulk upload" onClick={() => setOpen(true)}><Files aria-hidden="true" /></WorkspaceIconButton> : <Button variant="outline" onClick={() => setOpen(true)}>
        Add multiple documents
      </Button>}
      <Dialog
        dirtyTracking="caller"
        open={open && isActive}
        onOpenChange={(value) => {
          if (value || (!busy && canClose())) setOpen(value);
        }}
      >
        <DialogContent className="max-h-[90dvh] max-w-4xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Add multiple documents</DialogTitle>
          </DialogHeader>
          <form onSubmit={capture} className="space-y-4">
            <ErrorSummary error={error} />
            <p className="text-sm text-muted-foreground">
              Each file becomes a separate draft with its own reference. Shared
              details apply to all pending files. Review each draft before
              registration. Successful rows are retained and are not sent again
              when you retry.
            </p>
            <label className={labelClass}>
              Files or scanned images
              <Input
                type="file"
                multiple
                disabled={busy}
                onChange={(event) => {
                  addFiles(event.target.files);
                  event.target.value = "";
                }}
              />
            </label>
            <label className={labelClass}>
              Take a photo (supported phones)
              <Input
                type="file"
                accept="image/*"
                capture="environment"
                disabled={busy}
                onChange={(event) => {
                  addFiles(event.target.files);
                  event.target.value = "";
                }}
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <CaptureProfilePicker
                  value={draft.capture_profile}
                  onChange={(profile) => {
                    if (
                      Object.keys(metadata).length &&
                      !window.confirm(
                        "Apply the profile's filing defaults and clear shared metadata before reviewing the new template?",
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
                            confidentiality: profile.confidentiality,
                            direction: profile.direction,
                          }
                        : { ...old, capture_profile: "" },
                    );
                    setMetadata({});
                  }}
                />
              </div>
              <Pick
                label="Document template"
                value={draft.data_class}
                onChange={(value) => {
                  if (
                    Object.keys(metadata).length &&
                    !window.confirm(
                      "Changing the template may require different shared details. Keep only values compatible with the new template when reviewing the drafts.",
                    )
                  )
                    return;
                  setDraft((old) => ({ ...old, data_class: value }));
                  setMetadata({});
                }}
                choices={(config.data?.["data-classes"] || []).map((item) => ({
                  value: item.id,
                  label: item.name,
                }))}
              />
              <Pick
                label="Correspondence direction"
                value={draft.direction}
                onChange={(value) =>
                  setDraft((old) => ({ ...old, direction: value }))
                }
                choices={["incoming", "outgoing", "internal"].map((value) => ({
                  value,
                  label: readable(value),
                }))}
              />
              <Pick
                label="Confidentiality"
                optional={false}
                value={draft.confidentiality}
                onChange={(value) =>
                  setDraft((old) => ({ ...old, confidentiality: value }))
                }
                choices={["internal", "confidential", "restricted"].map(
                  (value) => ({ value, label: readable(value) }),
                )}
              />
              <Pick
                label="File plan location"
                value={draft.classification}
                onChange={(value) =>
                  setDraft((old) => ({ ...old, classification: value }))
                }
                choices={(config.data?.classifications || []).map((item) => ({
                  value: item.id,
                  label: `${item.code} - ${item.name}`,
                }))}
              />
              {[
                "department",
                "document_type",
                "business_function",
                "subject",
                "description",
                "originator",
                "sender",
                "recipient",
                "document_date",
                "received_date",
                "review_date",
                "keywords",
              ].map((key) => (
                <label key={key} className={labelClass}>
                  {readable(key)}
                  {required[key] ? " *" : ""}
                  <Input
                    type={key.endsWith("_date") ? "date" : "text"}
                    name={key}
                    value={draft[key] || ""}
                    onChange={(event) =>
                      setDraft((old) => ({ ...old, [key]: event.target.value }))
                    }
                  />
                </label>
              ))}
              <SearchChoice
                kind="user"
                label="Custodian"
                value={draft.custodian}
                onChange={(value) =>
                  setDraft((old) => ({ ...old, custodian: value }))
                }
              />
              <Pick
                label="Retention schedule"
                value={draft.retention_schedule}
                onChange={(value) =>
                  setDraft((old) => ({ ...old, retention_schedule: value }))
                }
                choices={(config.data?.["retention-schedules"] || []).map(
                  (item) => ({ value: item.id, label: item.name }),
                )}
              />
              <MetadataInputs
                fields={fields.data || []}
                values={metadata}
                onChange={setMetadata}
              />
            </div>
            <div className="space-y-3">
              {files.map((item, index) => (
                <div key={index} className="space-y-2 rounded-lg border p-3">
                  <label className={labelClass}>
                    Document title
                    <Input
                      aria-label={`Title for ${item.file.name}`}
                      required
                      disabled={busy || !!item.result}
                      value={item.title}
                      onChange={(event) =>
                        setFiles((old) =>
                          old.map((row, i) =>
                            i === index
                              ? { ...row, title: event.target.value }
                              : row,
                          ),
                        )
                      }
                    />
                  </label>
                  <FileFeedback file={item.file} />
                  {item.result ? (
                    <Link
                      className="text-sm text-primary underline"
                      href={`/records/${item.result.id}`}
                    >
                      {item.result.reference} saved — open draft
                    </Link>
                  ) : (
                    <>
                      <p
                        role={item.error ? "alert" : undefined}
                        className="text-sm text-destructive"
                      >
                        {item.error}
                      </p>
                      <Button
                        type="button"
                        variant="ghost"
                        disabled={busy}
                        onClick={() =>
                          setFiles((old) => old.filter((_, i) => i !== index))
                        }
                      >
                        Remove file
                      </Button>
                    </>
                  )}
                </div>
              ))}
            </div>
            {busy && progress != null && (
              <FileFeedback file={null} progress={progress} />
            )}
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => {
                  if (canClose()) {
                    setOpen(false);
                    if (files.every((item) => !!item.result)) setFiles([]);
                  }
                }}
              >
                Close
              </Button>
              <Button
                disabled={
                  busy ||
                  fields.isFetching ||
                  !files.some((item) => !item.result)
                }
              >
                {busy ? "Saving drafts..." : "Save pending drafts"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
