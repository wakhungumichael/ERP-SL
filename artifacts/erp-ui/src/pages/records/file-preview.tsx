import { useEffect, useRef, useState, type SetStateAction } from "react";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from "pdfjs-dist";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/use-auth";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { ChevronLeft, ChevronRight, RotateCw } from "lucide-react";
import { useRecords } from "./shared";
import { OnlyOfficePreview } from "./onlyoffice-preview";
import { DocumentSurface } from "@/components/documents/document-surface";

type Preview = { blob: Blob; kind: string; text: string; note: string };
function PageThumbnail({ pdf, number, selected, choose }: { pdf: PDFDocumentProxy; number: number; selected: boolean; choose: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!canvas.current) return;
    const observer = new IntersectionObserver(entries => { if (entries.some(entry => entry.isIntersecting)) setVisible(true); }, { rootMargin: "100px" });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    let rendering: { cancel: () => void; promise: Promise<void> } | undefined;
    void (async () => {
      try {
        const page = await pdf.getPage(number);
        if (cancelled || !canvas.current) return;
        const viewport = page.getViewport({ scale: 90 / page.getViewport({ scale: 1 }).width });
        const target = canvas.current;
        target.width = Math.ceil(viewport.width);
        target.height = Math.ceil(viewport.height);
        const context = target.getContext("2d");
        if (!context) return;
        rendering = page.render({ canvas: target, canvasContext: context, viewport });
        await rendering.promise;
        if (!cancelled) target.dataset.thumbnailPage = String(number);
      } catch { /* The main preview reports document errors. */ }
    })();
    return () => { cancelled = true; rendering?.cancel(); };
  }, [pdf, number, visible]);
  return <button type="button" className={`records-page-thumbnail${selected ? " active" : ""}`} aria-label={`Go to page ${number}`} aria-current={selected ? "page" : undefined} onClick={choose}><canvas ref={canvas} aria-hidden="true" /><span>{number}</span></button>;
}
/** Source retrieval is independent of layout: resizing never downloads again. */
export function RecordFilePreview({
  file,
  url,
  name,
  compact = false,
  presentation = "default",
  showThumbnails = false,
  comparison = false,
  linkedZoom,
  onLinkedZoomChange,
}: {
  file?: File | null;
  url?: string;
  name: string;
  compact?: boolean;
  presentation?: "default" | "document";
  showThumbnails?: boolean;
  comparison?: boolean;
  linkedZoom?: number;
  onLinkedZoomChange?: (zoom: number) => void;
}) {
  const { token } = useAuth();
  const officeVersion = !file && /\.(docx?|docm|odt|rtf|xlsx?|xlsm|ods|csv|pptx?|pptm|odp)$/i.test(name)
    ? url?.match(/\/api\/records\/documents\/(\d+)\/versions\/(\d+)\/(?:download|preview)\/$/) : null;
  const officeAvailability = useRecords<{ viewing_available: boolean }>("onlyoffice/availability/", !!officeVersion);
  const officePreview = !!officeVersion && !!officeAvailability.data?.viewing_available;
  const checkingOffice = !!officeVersion && officeAvailability.isLoading;
  const canvas = useRef<HTMLCanvasElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(400);
  const [attempt, setAttempt] = useState(0);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(1);
  const [localZoom, setLocalZoom] = useState(1);
  const zoom = linkedZoom ?? localZoom;
  const setZoom = (value: SetStateAction<number>) => {
    const next = typeof value === "function" ? value(zoom) : value;
    setLocalZoom(next);
    onLinkedZoomChange?.(next);
  };
  const [fitMode, setFitMode] = useState<"width" | "page">("width");
  const [rotation, setRotation] = useState(0);
  const [thumbnailPdf, setThumbnailPdf] = useState<PDFDocumentProxy | null>(null);
  const [thumbnailLimit, setThumbnailLimit] = useState(30);
  const [showPages, setShowPages] = useState(true);
  useEffect(() => {
    setPageNumber(1);
    setPageCount(1);
    setZoom(1);
    setRotation(0);
    setThumbnailLimit(30);
  }, [file, url]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState<Preview | null>(null);
  const [objectUrl, setObjectUrl] = useState("");
  useEffect(() => {
    if (!container.current) return;
    const observer = new ResizeObserver(([entry]) => {
      const next = Math.max(
        140,
        Math.floor(
          entry.contentRect.width -
            (presentation === "document" || (comparison && fitMode === "page")
              ? Math.min(112, entry.contentRect.width * 0.14)
              : 24),
        ),
      );
      setWidth((old) => (Math.abs(old - next) > 1 ? next : old));
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [presentation]);
  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError("");
    if (officePreview || checkingOffice || (!file && !url)) {
      setLoading(false);
      return;
    }
    setLoading(true);
    void (async () => {
      try {
        let blob: Blob;
        let kind = /\.pdf$/i.test(name)
          ? "pdf"
          : /\.(png|jpe?g|webp|gif|bmp)$/i.test(name)
            ? "image"
            : /\.(txt|csv|log|md|json|xml|ya?ml|html?|css|js|py|ini|sql)$/i.test(
                  name,
                )
              ? "text"
              : "other";
        let note = "";
        if (file) blob = file;
        else {
          const response = await fetch(
            url!.replace(/\/download\/$/, "/preview/"),
            {
              headers: { Authorization: `Token ${token}` },
              signal: controller.signal,
            },
          );
          if (!response.ok)
            throw await apiErrorFromResponse(response, "Preview unavailable.");
          kind = response.headers.get("X-Records-Preview-Kind") || kind;
          note = response.headers.get("X-Records-Preview-Note") || "";
          blob = await response.blob();
        }
        const text = kind === "text" ? await blob.slice(0, 800000).text() : "";
        if (!controller.signal.aborted) setData({ blob, kind, text, note });
      } catch (reason) {
        if (!controller.signal.aborted)
          setError(
            reason instanceof Error ? reason.message : "Preview unavailable.",
          );
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [file, url, name, token, attempt, officePreview, checkingOffice]);
  useEffect(() => {
    setObjectUrl("");
    if (!data || !["image", "audio", "video"].includes(data.kind)) return;
    const value = URL.createObjectURL(data.blob);
    setObjectUrl(value);
    return () => URL.revokeObjectURL(value);
  }, [data]);
  useEffect(() => {
    setThumbnailPdf(null);
    if (!showThumbnails || !data || data.kind !== "pdf") return;
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    void (async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
        const bytes = new Uint8Array(await data.blob.arrayBuffer());
        if (cancelled) return;
        task = pdfjs.getDocument({ data: bytes });
        const pdf = await task.promise;
        if (!cancelled) setThumbnailPdf(pdf);
      } catch { /* The main preview reports document errors. */ }
    })();
    return () => { cancelled = true; if (task) void task.destroy(); };
  }, [data, showThumbnails]);
  useEffect(() => {
    if (!data || data.kind !== "pdf") return;
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    let render: { cancel: () => void } | null = null;
    if (canvas.current) delete canvas.current.dataset.renderedPage;
    void (async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        if (cancelled) return;
        pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
        const bytes = new Uint8Array(await data.blob.arrayBuffer());
        if (cancelled) return;
        task = pdfjs.getDocument({ data: bytes });
        const pdf = await task.promise;
        setPageCount(pdf.numPages);
        const page = await pdf.getPage(Math.min(pageNumber, pdf.numPages));
        if (cancelled || !canvas.current) return;
        const original = page.getViewport({ scale: 1, rotation });
        const fitHeight = document.fullscreenElement
          ? window.innerHeight - 100
          : Math.max(400, Math.min(680, window.innerHeight - 260));
        const viewport = page.getViewport({
          scale:
            (presentation === "document"
              ? Math.min(width / original.width, fitHeight / original.height)
              : width / original.width) * zoom,
          rotation,
        });
        const target = canvas.current;
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        target.width = Math.floor(viewport.width * ratio);
        target.height = Math.floor(viewport.height * ratio);
        target.style.width = `${viewport.width}px`;
        target.style.height = `${viewport.height}px`;
        const context = target.getContext("2d");
        if (!context) throw new Error("Preview could not be displayed.");
        const rendering = page.render({
          canvas: target,
          canvasContext: context,
          viewport,
          transform: [ratio, 0, 0, ratio, 0, 0],
        });
        render = rendering;
        await rendering.promise;
        if (!cancelled) target.dataset.renderedPage = String(pageNumber);
      } catch (reason) {
        if (!cancelled)
          setError(
            reason instanceof Error ? reason.message : "Preview unavailable.",
          );
      }
    })();
    return () => {
      cancelled = true;
      render?.cancel();
      if (task) void task.destroy();
    };
  }, [data, width, pageNumber, zoom, rotation, presentation, comparison, fitMode]);
  if (checkingOffice) return <p role="status" className="p-4 text-sm">Checking Office viewer…</p>;
  if (officeVersion && officeAvailability.isError) return <div role="alert" className="p-4 space-y-2 text-sm"><p>Office viewer status could not be checked.</p><Button variant="outline" onClick={() => void officeAvailability.refetch()}>Retry Office viewer</Button></div>;
  if (officePreview && officeVersion) return <OnlyOfficePreview documentId={Number(officeVersion[1])} version={Number(officeVersion[2])} />;
  return (
    <DocumentSurface>
    <div className={showThumbnails && thumbnailPdf ? "records-preview-with-pages" : undefined}>
    {showThumbnails && thumbnailPdf && <aside className="records-preview-pages" aria-label="PDF pages">
      <button type="button" className="records-preview-pages-heading" aria-expanded={showPages} onClick={() => setShowPages(!showPages)}>Pages ({thumbnailPdf.numPages}) <span aria-hidden="true">{showPages ? "⌃" : "⌄"}</span></button>
      {showPages && <div className="records-preview-page-list">{Array.from({ length: Math.min(thumbnailPdf.numPages, thumbnailLimit) }, (_, index) => <PageThumbnail key={index + 1} pdf={thumbnailPdf} number={index + 1} selected={pageNumber === index + 1} choose={() => setPageNumber(index + 1)} />)}{thumbnailLimit < thumbnailPdf.numPages && <Button variant="outline" size="sm" onClick={() => setThumbnailLimit(count => count + 30)}>More pages</Button>}</div>}
    </aside>}
    <div
      ref={container}
      style={{ scrollbarGutter: "stable" }}
      className={
        presentation === "document"
          ? "records-file-preview records-document-preview min-w-0"
          : `records-file-preview min-w-0 rounded-lg border bg-muted/30 p-3 ${compact ? "max-h-[42vh]" : "max-h-[65vh]"} overflow-auto`
      }
      aria-label="Document preview"
    >
      {presentation !== "document" && (
        <p className="mb-3 break-all text-xs font-medium text-muted-foreground">
          {name || "File preview"}
          {data?.kind === "pdf" ? ` · Page ${pageNumber}` : ""}
        </p>
      )}
      {data?.kind === "pdf" && !compact && (
        <div
          className={
            presentation === "document"
              ? "records-document-preview-controls"
              : "sticky top-0 z-10 mb-3 flex flex-wrap items-center gap-1 rounded-md border bg-card p-1 text-xs"
          }
          aria-label="PDF preview controls"
        >
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label="Previous PDF page"
            disabled={pageNumber <= 1}
            onClick={() => setPageNumber((n) => n - 1)}
          >
            {presentation === "document" ? (
              <ChevronLeft size={17} aria-hidden="true" />
            ) : (
              "Previous"
            )}
          </Button>
          <span aria-live="polite" className="px-2">
            {pageNumber} / {pageCount}
          </span>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label="Next PDF page"
            disabled={pageNumber >= pageCount}
            onClick={() => setPageNumber((n) => n + 1)}
          >
            {presentation === "document" ? (
              <ChevronRight size={17} aria-hidden="true" />
            ) : (
              "Next"
            )}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label="Zoom out"
            className={
              presentation === "document"
                ? "records-document-zoom-start"
                : undefined
            }
            disabled={zoom <= 0.5}
            onClick={() => setZoom((n) => Math.max(0.5, n - 0.25))}
          >
            −
          </Button>
          <span>{Math.round(zoom * 100)}%</span>
          {comparison && <Button type="button" size="sm" variant="ghost" onClick={() => { setFitMode(value => value === "width" ? "page" : "width"); setZoom(1); }}>{fitMode === "width" ? "Fit page" : "Fit width"}</Button>}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label="Zoom in"
            disabled={zoom >= 2}
            onClick={() => setZoom((n) => Math.min(2, n + 0.25))}
          >
            +
          </Button>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-label="Rotate"
            onClick={() => setRotation((n) => (n + 90) % 360)}
          >
            {presentation === "document" ? (
              <RotateCw size={16} aria-hidden="true" />
            ) : (
              "Rotate"
            )}
          </Button>
        </div>
      )}
      <div
        className={
          presentation === "document"
            ? "records-document-preview-body"
            : undefined
        }
      >
        {loading && (
          <p role="status" className="py-8 text-center text-sm">
            Loading preview…
          </p>
        )}
        {data?.note && (
          <p className="mb-3 text-xs text-muted-foreground">{data.note}</p>
        )}
        {error && (
          <div role="alert" className="space-y-2 text-sm">
            <p>{error}</p>
            <p>Use Download to open the original in its application.</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setAttempt((n) => n + 1)}
            >
              Retry preview
            </Button>
          </div>
        )}
        <canvas
          ref={canvas}
          role="img"
          aria-label={`${name}, page ${pageNumber}`}
          className={`mx-auto bg-white shadow-sm ${data?.kind !== "pdf" || error ? "hidden" : ""}`}
        />
        {data?.kind === "image" && objectUrl && (
          <img
            alt={name}
            src={objectUrl}
            className="mx-auto max-h-[65vh] max-w-full object-contain"
          />
        )}
        {data?.kind === "text" && (
          <pre
            data-record-text
            className="max-h-[60vh] overflow-auto whitespace-pre-wrap break-words text-xs"
          >
            {data.text || "This file has no displayable text."}
          </pre>
        )}
        {data?.kind === "audio" && objectUrl && (
          <audio controls src={objectUrl} className="w-full" />
        )}
        {data?.kind === "video" && objectUrl && (
          <video controls controlsList="nofullscreen" src={objectUrl} className="max-w-full" />
        )}
        {data?.kind === "other" && (
          <p className="py-8 text-sm text-muted-foreground">
            Save the draft to request a server preview, or open the original in
            its application.
          </p>
        )}
        {!file && !url && (
          <p className="py-8 text-center text-sm text-muted-foreground">
            Choose a file to preview it while completing details.
          </p>
        )}
      </div>
    </div>
    </div>
    </DocumentSurface>
  );
}
