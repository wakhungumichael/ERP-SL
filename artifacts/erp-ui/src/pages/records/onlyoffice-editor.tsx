import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { recordsApi, useRecords } from "./shared";
import { DocumentSurface } from "@/components/documents/document-surface";

type Editor = { destroyEditor: () => void };
type DocsWindow = Window & { DocsAPI?: { DocEditor: new (id: string, config: object) => Editor } };
export type SessionConfig = { server_url: string; config: Record<string, unknown> };
let loadingOffice: Promise<void> | null = null;

export function loadOfficeEditor(server: string): Promise<void> {
  if ((window as DocsWindow).DocsAPI) return Promise.resolve();
  if (loadingOffice) return loadingOffice;
  loadingOffice = new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `${server}/web-apps/apps/api/documents/api.js`;
    script.onload = () => (window as DocsWindow).DocsAPI ? resolve() : reject(new Error("The Office editor did not load."));
    script.onerror = () => { script.remove(); reject(new Error("Cannot load the Office server. Check its HTTPS certificate and connection.")); };
    document.head.appendChild(script);
  }).catch(error => { loadingOffice = null; throw error; });
  return loadingOffice;
}

export function OfficeEditorSurface({ documentId, config, reportError, readOnly = false, toolbarActions }: {
  documentId: number; config: SessionConfig; reportError: (message: string) => void; readOnly?: boolean; toolbarActions?: ReactNode;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const instanceId = useId().replace(/[^a-z0-9_-]/gi, "");
  useEffect(() => {
    const host = container.current;
    if (!host) return;
    setReady(false);
    setSaving(false);
    let disposed = false;
    let editor: Editor | undefined;
    let frame: number;
    // Workspace pages attach their portal after this component mounts. DocsAPI
    // looks up its placeholder by ID, so initialize only once it is connected.
    const attach = () => {
      if (disposed) return;
      if (!host.isConnected) { frame = requestAnimationFrame(attach); return; }
      const api = (window as DocsWindow).DocsAPI;
      if (!api) { reportError("The Office editor did not load."); return; }
      const placeholder = document.createElement("div");
      placeholder.id = `onlyoffice-editor-${documentId}-${instanceId}`;
      host.appendChild(placeholder);
      editor = new api.DocEditor(placeholder.id, { ...config.config, width: "100%", height: "100%",
        events: { onDocumentReady: () => { if (!disposed) setReady(true); },
          onDocumentStateChange: (event: { data: boolean }) => { if (!disposed) setSaving(event.data); },
          onError: (event: { data?: { errorCode?: number } }) => {
            if (disposed) return;
            const code = event?.data?.errorCode;
            const reference = Number.isSafeInteger(code) ? ` (ONLYOFFICE ${code})` : "";
            // Keep signed URLs, tokens and document content out of diagnostics.
            console.warn("ONLYOFFICE error", { documentId, mode: readOnly ? "view" : "edit", code });
            reportError(readOnly ? `Office preview could not be opened${reference}.`
              : `The Office editor reported an error${reference}. Your changes may not have been saved.`);
          } } });
      // Fullscreen belongs to our containing surface, so its watermark stays visible.
      const iframe = host.querySelector("iframe");
      iframe?.removeAttribute("allowfullscreen");
      if (iframe) {
        const permissions = (iframe.getAttribute("allow") || "").split(";").filter(value => value.trim() && !/^\s*fullscreen\b/.test(value));
        iframe.setAttribute("allow", [...permissions, "fullscreen 'none'"].join("; "));
      }
    };
    frame = requestAnimationFrame(attach);
    return () => {
      // Destroying an iframe can emit late events after a workspace tab closes.
      disposed = true;
      cancelAnimationFrame(frame);
      editor?.destroyEditor();
      host.replaceChildren();
    };
  }, [config, documentId, instanceId, reportError, readOnly]);
  return <>
    {!ready && <p role="status" className="text-sm text-muted-foreground">Opening document…</p>}
    {!readOnly && (config.config.document as { fileType?: string } | undefined)?.fileType === "csv" && <p className="text-xs text-muted-foreground">CSV · Values only</p>}
    <DocumentSurface className="records-office-surface" toolbarActions={toolbarActions}><div ref={container} data-office-ready={ready} data-office-saving={saving} data-office-mode={readOnly ? "view" : "edit"} className={readOnly ? "h-[65vh] min-h-[420px] w-full" : "h-[75vh] min-h-[420px] w-full"} /></DocumentSurface>
  </>;
}

export function OnlyOfficeEditor({ documentId, refresh, open: controlledOpen, onOpenChange, showTrigger = true }: {
  documentId: number; refresh: () => unknown; open?: boolean; onOpenChange?: (open: boolean) => void; showTrigger?: boolean;
}) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const availability = useRecords<{ editing_available: boolean; server_url?: string }>("onlyoffice/availability/");
  const [internalOpen, setInternalOpen] = useState(false);
  const open = controlledOpen ?? internalOpen;
  const setOpen = onOpenChange ?? setInternalOpen;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [config, setConfig] = useState<SessionConfig | null>(null);
  // A request from the document actions menu opens this same editor instance.
  useEffect(() => {
    if (open && !config && !busy && availability.data?.editing_available && availability.data?.server_url) void start();
  }, [open, availability.data?.editing_available, availability.data?.server_url]);
  if (availability.isLoading) return showTrigger ? <Button variant="outline" disabled>Checking Office editor…</Button> : null;
  if (!availability.data?.editing_available || !availability.data.server_url) return showTrigger ? <span className="inline-flex items-center gap-2">
    <Button variant="outline" disabled>Edit in self-hosted Office</Button>
    <span className="text-xs text-muted-foreground">{availability.isError ? "Office editor status is unavailable." : "Office editing setup is incomplete."}</span>
  </span> : null;
  const start = async () => {
    setBusy(true); setError("");
    try {
      await loadOfficeEditor(availability.data!.server_url!);
      const result = await recordsApi<SessionConfig>(token, `documents/${documentId}/onlyoffice/`, "POST", {});
      setConfig(result); setOpen(true);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  return <>
    {showTrigger && <Button variant="outline" disabled={busy} onClick={() => void start()}>{busy ? "Opening…" : "Edit in self-hosted Office"}</Button>}
    {!open && error && <span role="alert" className="text-sm text-destructive">{error}</span>}
    <Dialog open={open && active} onOpenChange={value => { if (!value) { setOpen(false); setConfig(null); window.setTimeout(() => void refresh(), 15000); } }}>
      <DialogContent className="max-w-none">
        <DialogHeader><DialogTitle>Office editor</DialogTitle></DialogHeader>
        {error && <p role="alert" className="text-destructive">{error}</p>}
        {open && active && config && <OfficeEditorSurface documentId={documentId} config={config} reportError={setError} />}
        <Button variant="outline" onClick={() => { setOpen(false); setConfig(null); window.setTimeout(() => void refresh(), 15000); }}>Close editor</Button>
      </DialogContent>
    </Dialog>
  </>;
}
