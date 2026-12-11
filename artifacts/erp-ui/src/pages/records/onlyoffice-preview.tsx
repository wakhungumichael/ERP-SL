import { useEffect, useState } from "react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { loadOfficeEditor, OfficeEditorSurface, type SessionConfig } from "./onlyoffice-editor";
import { recordsApi } from "./shared";

export function OnlyOfficePreview({ documentId, version, canEdit = false, onEdited }: {
  documentId: number; version: number; canEdit?: boolean; onEdited?: () => unknown;
}) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const [config, setConfig] = useState<SessionConfig | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [editing, setEditing] = useState(false);
  const editMode = canEdit && editing;
  useEffect(() => { setEditing(false); }, [documentId, version, canEdit]);
  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    setConfig(null); setError("");
    // Editing is explicitly requested and must pass the server's document and
    // active-role permissions; merely viewing never allocates an edit session.
    void (editMode
      ? recordsApi<SessionConfig>(token, `documents/${documentId}/onlyoffice/`, "POST", {})
      : recordsApi<SessionConfig>(token, `documents/${documentId}/versions/${version}/office-preview/`))
      .then(async result => {
        if (cancelled) return;
        await loadOfficeEditor(result.server_url);
        if (!cancelled) setConfig(result);
      }).catch(reason => { if (!cancelled) setError(reason instanceof Error ? reason.message : "Office preview could not be opened."); });
    return () => { cancelled = true; };
  }, [active, documentId, version, token, attempt, editMode]);
  const controls = canEdit ? (editMode
    ? <><span className="text-xs text-muted-foreground">Editing · Changes save after you finish.</span><Button variant="outline" size="sm" onClick={() => { setEditing(false); window.setTimeout(() => void onEdited?.(), 15000); }}>Finish editing</Button></>
    : <Button variant="outline" size="sm" onClick={() => setEditing(true)}>Edit document</Button>) : null;
  return <section aria-label="Office document preview" className="records-office-preview min-w-0 w-full">
    {error && controls && <div className="records-office-preview-actions">{controls}</div>}
    {error ? <div role="alert" className="space-y-2 p-4 text-sm"><p>{error}</p><Button variant="outline" onClick={() => setAttempt(value => value + 1)}>Retry Office preview</Button></div>
      : config && active ? <OfficeEditorSurface key={`${documentId}:${version}:${editMode}`} documentId={documentId} config={config} reportError={setError} readOnly={!editMode} toolbarActions={controls} />
      : <p role="status" className="p-4 text-sm">{editMode ? "Opening Office editor…" : "Opening read-only Office preview…"}</p>}
  </section>;
}
