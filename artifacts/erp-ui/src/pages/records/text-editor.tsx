import { useEffect, useState } from "react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useUnsavedWarning } from "./experience";
import { recordsApi } from "./shared";

type Snapshot = { content: string; version: number; revision: number };
export function TextEditor({ documentId, refresh, open: controlledOpen, onOpenChange, showTrigger = true }: {
  documentId: number; refresh: () => unknown; open?: boolean; onOpenChange?: (open: boolean) => void; showTrigger?: boolean;
}) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const [internalOpen, setInternalOpen] = useState(false);
  const open = controlledOpen ?? internalOpen;
  const setOpen = onOpenChange ?? setInternalOpen;
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [content, setContent] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const canClose = useUnsavedWarning(open && !!snapshot && content !== snapshot.content);
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setSnapshot(null); setError(""); setReason("");
    recordsApi<Snapshot>(token, `documents/${documentId}/text-editor/`)
      .then(result => { if (!cancelled) { setSnapshot(result); setContent(result.content); } })
      .catch(e => { if (!cancelled) setError((e as Error).message); });
    return () => { cancelled = true; };
  }, [open, token, documentId]);
  const save = async () => {
    if (!snapshot) return;
    setBusy(true); setError("");
    try {
      await recordsApi(token, `documents/${documentId}/text-editor/`, "POST", { ...snapshot, content, reason });
      setOpen(false);
      await refresh();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  return <>
    {showTrigger && <Button variant="outline" onClick={() => setOpen(true)}>Edit text</Button>}
    <Dialog dirtyTracking="caller" open={open && active} onOpenChange={value => { if (value || (!busy && canClose())) setOpen(value); }}>
      <DialogContent className="max-w-5xl">
        <DialogHeader><DialogTitle>Edit text document</DialogTitle></DialogHeader>
        {error && <p role="alert" className="text-destructive">{error}</p>}
        {snapshot && <div className="space-y-4">
          <Textarea aria-label="Document text" className="min-h-[24rem]" value={content} onChange={e => setContent(e.target.value)} />
          <label className="block text-sm">Reason for changes<Input value={reason} onChange={e => setReason(e.target.value)} /></label>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={busy} onClick={() => { if (canClose()) setOpen(false); }}>Cancel</Button>
            <Button type="button" disabled={busy || !content || (content !== snapshot.content && !reason.trim())} onClick={save}>Save version</Button>
          </div>
        </div>}
      </DialogContent>
    </Dialog>
  </>;
}
