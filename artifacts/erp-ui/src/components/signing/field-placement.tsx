import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy, PDFDocumentLoadingTask } from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { Button } from '@/components/ui/button';

export interface Placement {
  signatory_index: number; field_type: string; page: number;
  x: number; y: number; width: number; height: number; required: boolean;
}

export function FieldPlacement({ file, fields, onChange, signatories, readOnly = false, allowedTypes }: {
  file: Blob; fields: Placement[]; onChange: (fields: Placement[]) => void;
  signatories: string[]; readOnly?: boolean; allowedTypes?: string[];
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');
  const [owner, setOwner] = useState(0);
  const [kind, setKind] = useState('signature');
  const canvas = useRef<HTMLCanvasElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(620);
  useEffect(() => {
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    setPdf(null); setError(''); setPage(1);
    void (async () => {
      try {
        const pdfjs = await import('pdfjs-dist');
        pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
        if (cancelled) return;
        task = pdfjs.getDocument({ data: new Uint8Array(await file.arrayBuffer()) });
        const document = await task.promise;
        if (!cancelled) setPdf(document);
      } catch (reason) { if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not preview this PDF.'); }
    })();
    return () => { cancelled = true; if (task) void task.destroy(); };
  }, [file]);
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setWidth(Math.min(720, Math.max(180, element.clientWidth))));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let cancelled = false;
    let render: { cancel(): void } | null = null;
    const element = canvas.current;
    if (!pdf || !element) return;
    void (async () => {
      try {
        const pdfPage = await pdf.getPage(page);
        if (cancelled) return;
        const normal = pdfPage.getViewport({ scale: 1 });
        const viewport = pdfPage.getViewport({ scale: width / normal.width });
        element.width = Math.ceil(viewport.width); element.height = Math.ceil(viewport.height);
        const ctx = element.getContext('2d');
        if (!ctx) throw new Error('PDF preview is unavailable.');
        const task = pdfPage.render({ canvas: element, canvasContext: ctx, viewport }); render = task;
        await task.promise;
      } catch (reason) { if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not display this page.'); }
    })();
    return () => { cancelled = true; render?.cancel(); };
  }, [pdf, page, width]);
  function move(index: number, clientX: number, clientY: number) {
    const bounds = canvas.current?.getBoundingClientRect();
    if (!bounds) return;
    const field = fields[index];
    onChange(fields.map((value, i) => i === index ? { ...value,
      x: Math.max(0, Math.min(1 - field.width, (clientX - bounds.left) / bounds.width)),
      y: Math.max(0, Math.min(1 - field.height, (clientY - bounds.top) / bounds.height)) } : value));
  }
  return <div className="space-y-3" ref={host}>
    <div className="flex flex-wrap items-center gap-2">
      <Button type="button" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous page</Button>
      <span className="text-sm">Page {page} of {pdf?.numPages ?? '…'}</span>
      <Button type="button" variant="outline" disabled={!pdf || page >= pdf.numPages} onClick={() => setPage(page + 1)}>Next page</Button>
    </div>
    {!readOnly && <div className="flex flex-wrap gap-2">
      <select aria-label="Field signatory" className="rounded border bg-background p-2" value={owner} onChange={e => setOwner(Number(e.target.value))}>{signatories.map((name, i) => <option key={i} value={i}>{name || `Signatory ${i + 1}`}</option>)}</select>
      <select aria-label="Field type" className="rounded border bg-background p-2" value={kind} onChange={e => setKind(e.target.value)}>{(allowedTypes ?? ['signature', 'initials', 'full_name', 'date_signed', 'designation', 'text', 'checkbox', 'approval', 'witness']).map(type => <option key={type} value={type}>{type.replaceAll('_', ' ')}</option>)}</select>
      <Button type="button" variant="outline" disabled={!pdf || !signatories.length} onClick={() => onChange([...fields, {signatory_index: owner, field_type: kind, page, x: .1, y: .15, width: .3, height: .055, required: true}])}>Add field</Button>
    </div>}
    {error && <p role="alert" className="text-destructive">{error}</p>}
    {!pdf && !error && <p role="status">Loading PDF preview…</p>}
    <div className="relative w-fit max-w-full overflow-hidden border bg-white" onDragOver={e => e.preventDefault()} onDrop={e => {
      e.preventDefault(); const index = Number(e.dataTransfer.getData('application/sl-signing-field'));
      if (!readOnly && Number.isInteger(index) && fields[index]) move(index, e.clientX, e.clientY);
    }}>
      <canvas ref={canvas} className="block max-w-full" />
      {fields.map((field, index) => field.page === page && <div key={index} draggable={!readOnly} onDragStart={e => e.dataTransfer.setData('application/sl-signing-field', String(index))}
        className="absolute flex items-center gap-1 overflow-hidden rounded border border-blue-600 bg-blue-100/90 px-1 text-[10px] text-blue-950"
        style={{left: `${field.x * 100}%`, top: `${field.y * 100}%`, width: `${field.width * 100}%`, height: `${field.height * 100}%`}}>
        <span className="truncate">{signatories[field.signatory_index]} · {field.field_type.replaceAll('_', ' ')}</span>
        {!readOnly && <button type="button" aria-label={`Remove field ${index + 1}`} onClick={() => onChange(fields.filter((_, i) => i !== index))}>×</button>}
      </div>)}
    </div>
    {!readOnly && fields.length > 0 && <div className="space-y-2 text-sm">{fields.map((field, index) => <div key={index} className="flex flex-wrap items-center gap-2">
      <span>Field {index + 1}, page {field.page}</span>
      <label>X <input className="w-16 rounded border bg-background p-1" type="number" min="0" max={1 - field.width} step=".01" value={field.x} onChange={e => onChange(fields.map((f, i) => i === index ? {...f, x: Math.max(0, Math.min(1 - f.width, Number(e.target.value)))} : f))}/></label>
      <label>Y <input className="w-16 rounded border bg-background p-1" type="number" min="0" max={1 - field.height} step=".01" value={field.y} onChange={e => onChange(fields.map((f, i) => i === index ? {...f, y: Math.max(0, Math.min(1 - f.height, Number(e.target.value)))} : f))}/></label>
      <label className="flex items-center gap-1"><input type="checkbox" checked={field.required} onChange={e => onChange(fields.map((f, i) => i === index ? {...f, required: e.target.checked} : f))}/>Required</label>
    </div>)}</div>}
  </div>;
}
