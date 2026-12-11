import { useState } from "react";
import { ArrowLeftRight, ChevronDown, ChevronUp, Eye } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useToast } from "@/hooks/use-toast";
import { useAuth } from "@/context/use-auth";
import { RecordFilePreview } from "./file-preview";
import { PDFPreviewDialog } from "@/components/documents/pdf-preview-dialog";
import { downloadRecord, Pick, useRecords, type RecordDocument } from "./shared";

type Segment = { text: string; changed: boolean };
type Change = { type: "added" | "removed" | "modified"; before: string; after: string; segments?: { before: Segment[]; after: Segment[] } };
type Comparison = {
  text_available: boolean;
  truncated: boolean;
  note: string;
  counts: { added: number; removed: number; modified: number } | null;
  changes: Change[];
};

export function VersionComparison({ document, initialBefore, initialAfter, initialMode = "side", onReviewChecks }: {
  document: RecordDocument; initialBefore?: number; initialAfter?: number; initialMode?: "side" | "text"; onReviewChecks?: () => void;
}) {
  const ordered = [...document.versions].sort((a, b) => a.number - b.number);
  const [before, setBefore] = useState(String(initialBefore ?? ordered[ordered.length - 2]?.number ?? ""));
  const [after, setAfter] = useState(String(initialAfter ?? ordered[ordered.length - 1]?.number ?? ""));
  const [changeIndex, setChangeIndex] = useState(0);
  const [mode, setMode] = useState<"side" | "text" | "details">(initialMode);
  const [filter, setFilter] = useState("all");
  const [split, setSplit] = useState(50);
  const [syncScroll, setSyncScroll] = useState(false);
  const [syncZoom, setSyncZoom] = useState(false);
  const [linkedZoom, setLinkedZoom] = useState(1);
  const [preview, setPreview] = useState<RecordDocument["versions"][number] | null>(null);
  const { token } = useAuth();
  const { toast } = useToast();
  const validNumber = (value: string) => /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value));
  const leftVersion = useRecords<RecordDocument["versions"][number]>(`documents/${document.id}/history/versions/${before}/`, validNumber(before));
  const rightVersion = useRecords<RecordDocument["versions"][number]>(`documents/${document.id}/history/versions/${after}/`, validNumber(after));
  const comparison = useRecords<Comparison>(
    `documents/${document.id}/compare/?${new URLSearchParams({ before, after })}`,
    validNumber(before) && validNumber(after),
    { suppressGlobalError: true },
  );
  const versions = [leftVersion.data, rightVersion.data];
  const changes = (comparison.data?.changes || []).filter(item => filter === "all" || item.type === filter);
  const change = changes[changeIndex];
  const choose = (side: "before" | "after", value: string) => {
    (side === "before" ? setBefore : setAfter)(value);
    setChangeIndex(0);
  };
  const download = (version: RecordDocument["versions"][number]) => {
    void downloadRecord(token, version.download_url, version.original_name).catch(error =>
      toast({ title: "Download failed", description: (error as Error).message, variant: "destructive" }),
    );
  };
  const exportReport = () => {
    if (!comparison.data?.text_available) return;
    const result = comparison.data;
    const report = [
      `Comparison: ${document.reference} — version ${before} and version ${after}`,
      result.truncated ? "INCOMPLETE: only available text and bounded results are included." : "Text comparison",
      result.note,
      ...result.changes.flatMap((item, index) => [`\nChange ${index + 1}: ${item.type}`, `Left version:\n${item.before || "(no text)"}`, `Right version:\n${item.after || "(no text)"}`]),
    ].join("\n");
    const url = URL.createObjectURL(new Blob([report], { type: "text/plain;charset=utf-8" }));
    const link = window.document.createElement("a");
    link.href = url;
    link.download = `comparison-${document.id}-v${before}-v${after}.txt`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return (
    <div className="records-comparison">
      <div className="records-comparison-selectors">
        <label className="space-y-1 text-sm"><span>Left version</span><Input type="number" min="1" step="1" value={before} onChange={event => choose("before", event.target.value)} /></label>
        <Button variant="outline" size="icon" aria-label="Swap versions" title="Swap versions" onClick={() => {
          setBefore(after); setAfter(before); setChangeIndex(0);
        }}><ArrowLeftRight size={17} /></Button>
        <label className="space-y-1 text-sm"><span>Right version</span><Input type="number" min="1" step="1" value={after} onChange={event => choose("after", event.target.value)} /></label>
        <Button onClick={() => setMode("text")} disabled={!comparison.data?.text_available}>
          <Eye size={16} /> View changes
        </Button>
        <Popover>
          <PopoverTrigger asChild><Button variant="outline">More actions</Button></PopoverTrigger>
          <PopoverContent align="end" className="w-56 space-y-2">
            {versions.map((version, index) => version && <Button key={index} variant="outline" className="w-full justify-start" onClick={() => download(version)}>Download version {version.number}</Button>)}
            {versions.map((version, index) => version && /\.pdf$/i.test(version.original_name) && <Button key={`open-${index}`} variant="outline" className="w-full justify-start" onClick={() => setPreview(version)}>Open version {version.number}</Button>)}
            <Button variant="outline" className="w-full justify-start" disabled={!comparison.data?.text_available} onClick={exportReport}>Export comparison report</Button>
          </PopoverContent>
        </Popover>
      </div>
      {(leftVersion.isError || rightVersion.isError) && <p role="alert">A selected version could not be found or is unavailable. Check the version numbers.</p>}
      <nav className="records-comparison-modes" aria-label="Comparison mode">
        {([["side", "Side by side"], ["text", "Text changes"], ["details", "Version details"]] as const).map(([value, label]) =>
          <Button key={value} variant="ghost" aria-pressed={mode === value} onClick={() => setMode(value)}>{label}</Button>)}
      </nav>
      {comparison.isLoading && <p role="status">Comparing versions…</p>}
      {comparison.isError && (/clean malware inspection/i.test(comparison.error.message) ?
        <section role="alert" className="space-y-2">
          <strong>File checks need attention</strong>
          <p>At least one version has not passed the required virus scan. A failed check does not necessarily mean a threat was found. Ask an administrator to check the scanner, then an authorized editor can run file checks for the affected versions.</p>
          <div className="flex flex-wrap gap-2">{onReviewChecks && <Button variant="outline" onClick={onReviewChecks}>Review file checks</Button>}<Button variant="outline" onClick={() => void comparison.refetch()}>Try comparison again</Button></div>
        </section> : <p role="alert">{comparison.error.message}</p>)}
      {comparison.data && (
        <>
          <div className="records-comparison-summary">
            <strong>{comparison.data.text_available ? "Text changes" : "Text comparison unavailable"}</strong>
            {comparison.data.counts && <>
              <span className="records-change-added">+ {comparison.data.counts.added} Added</span>
              <span className="records-change-removed">− {comparison.data.counts.removed} Removed</span>
              <span className="records-change-modified">≈ {comparison.data.counts.modified} Modified</span>
            </>}
            {changes.length > 0 && <nav aria-label="Text change navigation">
              <Button variant="outline" size="icon" aria-label="Previous change" disabled={changeIndex === 0} onClick={() => { setChangeIndex(value => value - 1); setMode("text"); }}><ChevronUp size={16} /></Button>
              <Button variant="outline" size="icon" aria-label="Next change" disabled={changeIndex >= changes.length - 1} onClick={() => { setChangeIndex(value => value + 1); setMode("text"); }}><ChevronDown size={16} /></Button>
              <span aria-live="polite">{changeIndex + 1} of {changes.length}</span>
            </nav>}
          </div>
          {(!comparison.data.text_available || comparison.data.truncated) && <p className="records-comparison-note" role="status">{comparison.data.note}{comparison.data.truncated ? " The text comparison is incomplete or limited; review both files." : ""}</p>}
          <details className="records-comparison-note"><summary>About this comparison</summary><p>Counts refer to groups of text changes. Formatting, images and signatures require visual review.</p></details>
          {mode === "text" && comparison.data.text_available && (
            <section className="records-comparison-change" aria-label="Selected text change" aria-live="polite">
              <Pick label="Show changes" value={filter} optional={false}
                onChange={(value) => { setFilter(value); setChangeIndex(0); }}
                choices={[{ value: "all", label: "All changes" }, { value: "added", label: "Added" },
                  { value: "removed", label: "Removed" }, { value: "modified", label: "Modified" }]} />
              {change ? <>
                <strong>Change {changeIndex + 1}: {change.type}</strong>
                <div className={change.type === "modified" ? "is-modified" : undefined}>
                  <p className="records-change-before"><b>− Left version</b><span><ChangedText segments={change.segments?.before} fallback={change.before} side="before" /></span></p>
                  <p className="records-change-after"><b>+ Right version</b><span><ChangedText segments={change.segments?.after} fallback={change.after} side="after" /></span></p>
                </div>
              </> : <p>{comparison.data.changes.length ? "No changes match this filter." : "No differences were found in the recognised words."}</p>}
            </section>
          )}
          {mode === "text" && !comparison.data.text_available && <p>Text changes cannot be displayed for these versions.</p>}
        </>
      )}
      {mode === "details" && <VersionMetadataComparison versions={versions} />}
      {mode === "side" && !comparison.isError && <>
        <div className="records-comparison-view-options">
          <label className="records-comparison-resize">Panel width <input aria-label="Resize comparison panels" type="range" min="30" max="70" value={split} onChange={event => setSplit(Number(event.target.value))} /> {split}%</label>
          <label><input type="checkbox" checked={syncScroll} onChange={event => setSyncScroll(event.target.checked)} /> Sync scrolling</label>
          <label><input type="checkbox" checked={syncZoom} onChange={event => { setSyncZoom(event.target.checked); setLinkedZoom(1); }} /> Sync zoom</label>
        </div>
        <div className="records-comparison-viewers" aria-label="Side-by-side version previews" style={{ "--comparison-split": `${split}%` } as React.CSSProperties} onScrollCapture={event => {
          if (!syncScroll || !(event.target instanceof HTMLElement) || !event.target.classList.contains("records-file-preview")) return;
          const source = event.target;
          const target = [...event.currentTarget.querySelectorAll<HTMLElement>(".records-file-preview")].find(item => item !== source);
          if (!target) return;
          const sourceRange = source.scrollHeight - source.clientHeight;
          const targetRange = target.scrollHeight - target.clientHeight;
          const next = sourceRange > 0 ? source.scrollTop / sourceRange * targetRange : 0;
          if (Math.abs(target.scrollTop - next) > 1) target.scrollTop = next;
        }}>
          {versions.map((version, index) => version && (
            <section key={index} className="records-comparison-viewer" aria-label={index === 0 ? "Left version preview" : "Right version preview"}>
              <h3>Version {version.number}</h3>
              <RecordFilePreview key={version.id} url={version.download_url} name={version.original_name} comparison linkedZoom={syncZoom ? linkedZoom : undefined} onLinkedZoomChange={syncZoom ? setLinkedZoom : undefined} />
            </section>
          ))}
        </div>
      </>}
      <PDFPreviewDialog title={preview?.original_name || "Document"} url={preview?.download_url || ""} token={token} open={!!preview} onOpenChange={open => { if (!open) setPreview(null); }} onDownload={() => { if (preview) download(preview); }} />
    </div>
  );
}

function ChangedText({ segments, fallback, side }: { segments?: Segment[]; fallback: string; side: "before" | "after" }) {
  if (!segments) return !fallback ? <>No text</> : side === "before" ? <del>{fallback}</del> : <ins>{fallback}</ins>;
  if (!segments.length) return <>No text</>;
  return <>{segments.map((segment, index) => !segment.changed ? <span key={index}>{segment.text}</span>
    : side === "before" ? <del key={index}>{segment.text}</del> : <ins key={index}>{segment.text}</ins>)}</>;
}

export function VersionMetadataComparison({ versions }: { versions: Array<RecordDocument["versions"][number] | undefined> }) {
  const fields: Array<[string, (v: RecordDocument["versions"][number]) => string]> = [
    ["Version", v => String(v.number)], ["Filename", v => v.original_name],
    ["Format", v => v.content_type || v.original_name.split(".").pop()?.toUpperCase() || "Unavailable"],
    ["File size", v => v.size_bytes == null ? "Unavailable" : `${v.size_bytes.toLocaleString()} bytes`],
    ["Page count", () => "Unavailable"], ["Uploaded by", v => v.uploaded_by_name || "Unavailable"],
    ["Uploaded on", v => v.uploaded_at ? new Date(v.uploaded_at).toLocaleString() : "Unavailable"],
    ["Version comments", v => v.change_reason || v.description || "Not provided"],
    ["Approval", v => v.approval_status || "Unavailable"],
    ["Classification snapshot", () => "Unavailable"], ["Metadata snapshot", () => "Unavailable"],
    ["Integrity", v => String(v.inspection?.integrity || "Unavailable")],
    ["SHA-256", v => v.sha256 || "Unavailable"],
  ];
  return <div className="records-comparison-metadata"><table><thead><tr><th>Property</th>{versions.map((v, i) => <th key={i}>Version {v?.number ?? "—"}</th>)}</tr></thead><tbody>{fields.map(([label, get]) => {
    const values = versions.map(v => v ? get(v) : "Unavailable");
    return <tr key={label} className={values[0] !== values[1] ? "different" : undefined}><th>{label}</th>{values.map((value, i) => <td key={i}>{value}</td>)}</tr>;
  })}</tbody></table></div>;
}
