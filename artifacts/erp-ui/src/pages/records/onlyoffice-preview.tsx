import { useEffect, useState } from "react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { loadOfficeEditor, OfficeEditorSurface, type SessionConfig } from "./onlyoffice-editor";
import { recordsApi } from "./shared";

export function OnlyOfficePreview({ documentId, version }: { documentId: number; version: number }) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const [config, setConfig] = useState<SessionConfig | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    setConfig(null); setError("");
    void recordsApi<SessionConfig>(token, `documents/${documentId}/versions/${version}/office-preview/`)
      .then(async result => {
        if (cancelled) return;
        await loadOfficeEditor(result.server_url);
        if (!cancelled) setConfig(result);
      }).catch(reason => { if (!cancelled) setError(reason instanceof Error ? reason.message : "Office preview could not be opened."); });
    return () => { cancelled = true; };
  }, [active, documentId, version, token, attempt]);
  return <section aria-label="Office document preview" className="min-w-0 w-full space-y-2 p-2">
    {error ? <div role="alert" className="space-y-2 p-4 text-sm"><p>{error}</p><Button variant="outline" onClick={() => setAttempt(value => value + 1)}>Retry Office preview</Button></div>
      : config && active ? <OfficeEditorSurface key={`${documentId}:${version}`} documentId={documentId} config={config} reportError={setError} readOnly />
      : <p role="status" className="p-4 text-sm">Opening read-only Office preview…</p>}
  </section>;
}
