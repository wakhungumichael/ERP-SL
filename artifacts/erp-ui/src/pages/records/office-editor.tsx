import { useState } from "react";
import { Link } from "wouter";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { recordsApi, useRecords } from "./shared";

type Session = { id: number; status: string; web_url: string; can_recover?: boolean };
export function OfficeEditor({
  documentId,
  refresh,
  open: controlledOpen,
  onOpenChange,
  hideTrigger = false,
  fileName = "",
  canStart = true,
}: {
  documentId: number;
  refresh: () => unknown;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  hideTrigger?: boolean;
  fileName?: string;
  canStart?: boolean;
}) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const [internalOpen, setInternalOpen] = useState(false);
  const open = controlledOpen ?? internalOpen;
  const setOpen = onOpenChange ?? setInternalOpen;
  const config = useRecords<{ office_enabled: boolean; connected: boolean }>(
    "microsoft/settings/",
    open,
  );
  const sessions = useRecords<Session[]>(
    `documents/${documentId}/office/`,
    open,
  );
  const [consent, setConsent] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const application = /\.docx$/i.test(fileName) ? "Word" : /\.xlsx$/i.test(fileName) ? "Excel" : /\.pptx$/i.test(fileName) ? "PowerPoint" : "Microsoft Office";
  const run = async (path: string, data: unknown) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await recordsApi<Session>(token, path, "POST", data);
      await sessions.refetch();
      refresh();
      if (result.status === "cleanup_pending")
        setNotice(
          "EDRMS action completed. The Microsoft working copy still needs cleanup; retry below or remove it in OneDrive.",
        );
      else if (result.status === "closed")
        setNotice(
          "Office session completed. Saved changes appear in the version history; unchanged files do not add a version.",
        );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {!hideTrigger && (
        <Button variant="outline" onClick={() => setOpen(true)}>
          Edit in Microsoft 365 ({application})
        </Button>
      )}
      <Dialog open={open && active} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90dvh] overflow-auto">
          <DialogHeader>
            <DialogTitle>{application} editing in Microsoft 365</DialogTitle>
          </DialogHeader>
          <p className="text-sm">
            Edit a private OneDrive copy, then save it back to EDRMS.
          </p>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {notice && (
            <p role="status" className="text-sm">
              {notice}
            </p>
          )}
          {sessions.isError && <p role="alert">Office sessions could not be loaded. Retry before starting another session.</p>}
          {!canStart && <p role="status">A legal hold or document state prevents new editing or saving. Existing working copies can still be cancelled.</p>}
          {(!config.data?.office_enabled || !config.data?.connected) && (
            <p className="text-sm">
              Configure Microsoft Office and connect your account in{" "}
              <Link className="underline" href="/records/integrations?section=microsoft">
                Integrations
              </Link>
              .
            </p>
          )}
          {sessions.data?.map((s) => (
            <div key={s.id} className="space-y-2 border-t py-3">
              <p>
                Session #{s.id}: {s.status}
              </p>
              {s.status === "ready" && (
                <>
                  {canStart && <a
                    href={s.web_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-block rounded border px-3 py-2 text-sm underline"
                  >
                    Open Office working copy
                  </a>}
                  <Input
                    aria-label="Reason for Office changes"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Describe your changes"
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button
                      disabled={busy || !canStart || !reason.trim()}
                      onClick={() =>
                        void run(`office-sessions/${s.id}/save/`, { reason })
                      }
                    >
                      Save edited version to EDRMS
                    </Button>
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => {
                        if (
                          window.confirm(
                            "Discard this Office working copy and release its checkout?",
                          )
                        )
                          void run(`office-sessions/${s.id}/cancel/`, {});
                      }}
                    >
                      Cancel working copy
                    </Button>
                  </div>
                </>
              )}
              {s.status === "cleanup_pending" && (
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    void run(`office-sessions/${s.id}/cleanup/`, {})
                  }
                >
                  Retry Microsoft copy cleanup
                </Button>
              )}
              {s.status === "preparing" && <p role="status">The working copy is still being prepared. If this remains unchanged, contact an administrator to investigate the checkout and OneDrive.</p>}
              {s.status === "preparing" && s.can_recover && <Button variant="outline" disabled={busy} onClick={() => void run(`office-sessions/${s.id}/recover-preparation/`, {})}>Recover interrupted preparation</Button>}
              {s.status === "recovery_pending" && <p role="status">Checkout was released, but the working-copy upload could not be confirmed. Check OneDrive for an orphaned copy before removing it.</p>}
            </div>
          ))}
          {!sessions.data?.some((s) =>
            ["ready", "preparing"].includes(s.status),
          ) && (
            <>
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />
                I authorize a private working copy in this organization's
                connected Microsoft 365 account.
              </label>
              <Button
                disabled={
                  busy ||
                  !canStart ||
                  sessions.isLoading ||
                  sessions.isError ||
                  !consent ||
                  !config.data?.connected ||
                  !config.data.office_enabled
                }
                onClick={() =>
                  void run(`documents/${documentId}/office/`, { consent })
                }
              >
                {busy ? "Preparing…" : "Prepare Office working copy"}
              </Button>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
