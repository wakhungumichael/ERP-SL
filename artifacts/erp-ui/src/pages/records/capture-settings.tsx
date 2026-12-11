import { useEffect, useState } from "react";
import { ERPDataTable } from "@/components/erp/listing/data-table";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { ERPFilterBar } from "@/components/erp/listing/filter-bar";
import { Link, useSearch } from "wouter";
import { ArrowLeft, ScanLine, Languages, FileText, Settings2 } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { hasPermission } from "@/lib/permissions";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScanDocument } from "./scan";
import { Config, Pick, recordsApi, useRecords, labelClass } from "./shared";
import {
  ErrorSummary,
  SearchChoice,
  useRecordsListState,
  useDirtyForm,
  useUnsavedWarning,
} from "./experience";

export type CaptureProfile = {
  id: number;
  branch: number | null;
  code: string;
  name: string;
  description: string;
  is_active: boolean;
  folder_alias: string;
  data_class: number | null;
  classification: number | null;
  department: string;
  confidentiality: string;
  direction: string;
  ocr_enabled: boolean;
  ocr_language: string;
  max_pages: number;
};
type Health = {
  office_converter: string;
  ocr_engine: string;
  pdf_renderer: string;
  languages: string[];
  folder_aliases: string[];
  note: string;
};
type CaptureQueuePage = {
  results: { id: number; number: number; original_name: string; uploaded_at: string; document_id: number; document__reference: string; document__title: string }[];
  has_more: boolean;
  next_cursor: string | null;
};
const languageNames: Record<string, string> = {
  eng: "English",
  swa: "Swahili",
};
function languageLabel(codes: string) {
  return codes
    .split("+")
    .map((code) => languageNames[code] || code)
    .join(" + ");
}
const blank = {
  branch: null,
  code: "",
  name: "",
  description: "",
  is_active: true,
  folder_alias: "",
  data_class: null,
  classification: null,
  department: "",
  confidentiality: "internal",
  direction: "",
  ocr_enabled: true,
  ocr_language: "eng",
  max_pages: 50,
};

export default function CaptureSettings() {
  const sectionValue = new URLSearchParams(useSearch()).get("section") || "";
  const section = ["scanner", "ocr", "languages", "profiles"].includes(sectionValue) ? sectionValue : "";
  const { user, token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const permitted = hasPermission(
    user,
    "SL_Records.manage_record_configuration",
  );
  const list = useRecordsListState();
  const profiles = useRecords<{ count: number; results: CaptureProfile[] }>(
    `configuration/capture-profiles/?${list.params}`,
    permitted,
  );
  const config = useRecords<Config>(
    "configuration/?exclude=classifications",
    permitted,
  );
  const health = useRecords<Health>("capture-health/", permitted);
  const queueHealth = useRecords<{waiting: boolean; needs_attention: boolean; partially_searchable: boolean}>("capture-queue-health/", permitted && section === "ocr");
  const [queueStatus, setQueueStatus] = useState("failed");
  const [queueCursors, setQueueCursors] = useState<string[]>([""]);
  const cursor = queueCursors[queueCursors.length - 1];
  const queueParams = new URLSearchParams({ status: queueStatus });
  if (cursor) queueParams.set("cursor", cursor);
  const queue = useRecords<CaptureQueuePage>(`capture-queue/?${queueParams}`, permitted && section === "ocr");
  const stations = useRecords<
    { id: number; name: string; connection_type?: string; adapter?: string; device?: string; last_seen: string | null }[]
  >("scanner-stations/", permitted);
  const [draft, setDraft] = useState<Omit<CaptureProfile, "id">>(blank);
  const [editing, setEditing] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stationName, setStationName] = useState("");
  const [stationOpen, setStationOpen] = useState(false);
  const [stationType, setStationType] = useState("driver");
  const [stationAdapter, setStationAdapter] = useState("wia");
  const [stationDevice, setStationDevice] = useState("");
  const [stationOutput, setStationOutput] = useState("");
  const [stationServer, setStationServer] = useState(() => window.location.origin);
  const [stationConfig, setStationConfig] = useState("");
  const [stationSecret, setStationSecret] = useState("");
  const [stationError, setStationError] = useState("");
  const [stationBusy, setStationBusy] = useState(false);
  const [statusTime, setStatusTime] = useState(() => Date.now());
  useEffect(() => { setStationSecret(""); setStationConfig(""); setStationName(""); setStationDevice(""); setStationOutput(""); setStationOpen(false); setStationError(""); }, [user?.organization_id, user?.active_role_group_name, section]);
  useEffect(() => {
    if (section !== "scanner" || !active || !permitted) return;
    const timer = window.setInterval(() => { setStatusTime(Date.now()); void stations.refetch(); }, 30000);
    return () => window.clearInterval(timer);
  }, [section, active, permitted, stations.refetch]);
  const [error, setError] = useState<unknown>(null);
  const dirty = useDirtyForm(open ? String(editing || "new") : "", draft);
  const canClose = useUnsavedWarning(dirty);
  const update = (key: string, value: unknown) =>
    setDraft((old) => ({ ...old, [key]: value }));
  const textReady =
    health.data?.ocr_engine === "ready" && health.data.languages.some((code) => code !== "osd");
  const pdfReady = health.data?.pdf_renderer === "ready";
  const online =
    stations.data?.filter(
      (station) =>
        station.last_seen &&
        statusTime - Date.parse(station.last_seen) < 120000,
    ).length || 0;
  if (!permitted)
    return (
      <p className="p-6">Your selected role cannot configure scanner intake.</p>
    );
  return (
    <div className="records-workspace records-repository records-capture-settings space-y-4">
      <ERPWorkspacePage
        title={section === "scanner" ? "Scanner connections" : section === "ocr" ? "OCR settings" : section === "languages" ? "OCR languages" : section === "profiles" ? "Capture profiles" : "Scanner & OCR"}
        primaryAction={
          section === "scanner" ? (
            <Button onClick={() => { setStationError(""); setStationOpen(true); }}>Add scanner</Button>
          ) : undefined
        }
        actions={section === "scanner" && hasPermission(user, "SL_Records.add_document") ? <ScanDocument /> : undefined}
      >
        <Button asChild variant="ghost"><Link href={section ? "/records/capture" : "/records/configuration"}><ArrowLeft className="mr-2 h-4 w-4" />{section ? "Scanner & OCR" : "Configurations"}</Link></Button>
        {!section && <div className="records-config-cards" aria-label="Scanner and OCR settings">
          {[
            { key: "scanner", title: "Scanner connections", description: "Manage scanner workstations", icon: ScanLine },
            { key: "ocr", title: "OCR settings", description: "Check text recognition", icon: Settings2 },
            { key: "languages", title: "OCR languages", description: "Review languages and profile settings", icon: Languages },
            { key: "profiles", title: "Capture profiles", description: "Manage capture defaults", icon: FileText },
          ].map(({ key, title, description, icon: Icon }) => <Link key={key} href={`/records/capture?section=${key}`} className="records-config-card"><span className="records-config-card-icon"><Icon aria-hidden="true" /></span><span><strong>{title}</strong><small>{description}</small></span></Link>)}
        </div>}
        {(section === "profiles" || section === "languages") && <>
        <ERPFilterBar
          searchSlot={
            <Input
              aria-label="Search capture profiles"
              placeholder="Search capture profiles…"
              value={list.search}
              onChange={(e) => list.setSearch(e.target.value)}
            />
          }
        />
        {section === "languages" && <ERPPanel title={<h2>Installed languages</h2>} actions={<Button variant="outline" size="sm" onClick={() => health.refetch()} disabled={health.isFetching}>Check again</Button>}><div className="p-4 text-sm">{health.isLoading ? "Checking languages..." : health.isError ? "Languages could not be checked." : health.data?.languages.filter((code) => code !== "osd").length ? health.data.languages.filter((code) => code !== "osd").map((code) => `${languageLabel(code)} (${code})`).join(", ") : "No recognition languages detected."}<p className="mt-2 text-muted-foreground">Languages are selected in capture profiles. Install language data on the processing worker separately.</p></div></ERPPanel>}
        </>}
        {section === "scanner" && (
          <ERPPanel
            title={<h2>Scanner workstations</h2>}
            className="[&>div:first-child]:flex-wrap"
            actions={
              <Button
                size="sm"
                variant="outline"
                disabled={stations.isFetching}
                onClick={() => stations.refetch()}
              >
                Refresh connections
              </Button>
            }
          >
            <div className="space-y-3 p-4 text-sm">
              {stations.isLoading ? (
                <p role="status">Checking scanner connections...</p>
              ) : stations.isError ? (
                <p role="alert">
                  Scanner connections could not be checked.{" "}
                  <button
                    className="underline"
                    onClick={() => stations.refetch()}
                  >
                    Try again
                  </button>
                </p>
              ) : (
                <>
                  <p className="font-medium">
                    {!stations.data?.length
                      ? "No scanner workstation connected"
                      : online
                        ? `${online} scanner workstation${online === 1 ? " is" : "s are"} online`
                        : "Scanner workstations are offline"}
                  </p>
                </>
              )}
              {stationError && <p role="alert" className="text-destructive">{stationError}</p>}
              <ERPDataTable server toolbar={false} label="Scanner workstations" rows={stations.data || []} loading={stations.isLoading} columns={[
                { key: "name", label: "Scanner", render: (s) => s.name },
                { key: "connection", label: "Connection", render: (s) => s.connection_type ? `${s.connection_type === "network" ? "Network" : "Driver"} / ${s.adapter?.toUpperCase()}` : "Not specified" },
                { key: "device", label: "Device ID", render: (s) => s.device || "Not specified" },
                { key: "status", label: "Workstation status", render: (s) => s.last_seen && statusTime - Date.parse(s.last_seen) < 120000 ? "Online" : "Offline" },
                { key: "heartbeat", label: "Last heartbeat", render: (s) => s.last_seen ? new Date(s.last_seen).toLocaleString() : "Not connected" },
              ]} rowActions={(s) => <Button variant="ghost" disabled={stationBusy} onClick={async () => { setStationBusy(true); setStationError(""); try { await recordsApi(token, `scanner-stations/${s.id}/`, "DELETE"); await stations.refetch(); } catch (e) { setStationError((e as Error).message); } finally { setStationBusy(false); } }}>Revoke connection</Button>} emptyState="No scanner workstation registered." />
              <p className="text-muted-foreground">Online indicates a recent workstation heartbeat; it does not verify the physical scanner.</p>
            </div>
          </ERPPanel>)}
        {section === "ocr" && <ERPPanel title={<h2>Files being prepared</h2>} actions={<Button variant="outline" size="sm" disabled={queueHealth.isFetching || queue.isFetching} onClick={() => { void queueHealth.refetch(); void queue.refetch(); }}>Refresh</Button>}>
          <div className="space-y-2 p-4 text-sm">
            {queueHealth.isLoading ? <p role="status">Checking file preparation…</p> : queueHealth.isError ? <p role="alert">File preparation status could not be checked.</p> : queueHealth.data && <>
              <p>{queueHealth.data.waiting ? "Some files are waiting for safety checks or text recognition." : "No files are currently marked as waiting."}</p>
              <p>{queueHealth.data.needs_attention ? "Some files could not be prepared. Open their document details to review and retry." : "No files are currently marked as needing a retry."}</p>
              {queueHealth.data.partially_searchable && <p>Some files are only partly searchable. Review the file details for more information.</p>}
              <p className="text-xs text-muted-foreground">This shows saved file statuses. It does not confirm that a processing worker is running or that every file is safe.</p>
            </>}
          </div>
          <div className="space-y-3 border-t p-4 text-sm">
            <label className="flex flex-wrap items-center gap-2">Show files
              <select aria-label="Preparation status" className="rounded-md border bg-background px-3 py-2" value={queueStatus} onChange={event => { setQueueStatus(event.target.value); setQueueCursors([""]); }}>
                <option value="failed">Need attention</option>
                <option value="pending">Waiting</option>
                <option value="partial">Partly searchable</option>
              </select>
            </label>
            {queue.isLoading ? <p role="status">Loading files…</p> : queue.isError ? <p role="alert">Files could not be loaded. <button className="underline" onClick={() => queue.refetch()}>Try again</button></p> : !queue.data?.results.length ? <p>No accessible files are in this group.</p> : <ul className="divide-y rounded-md border">
              {queue.data.results.map(file => <li key={file.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
                <div className="min-w-0"><p className="break-words font-medium">{file.document__title}</p><p className="break-words text-muted-foreground">{file.document__reference} · Version {file.number} · {file.original_name}</p></div>
                <Button asChild variant="outline" size="sm"><Link href={`/records/${file.document_id}?return=${encodeURIComponent('/records/capture?section=ocr')}`}>Open document</Link></Button>
              </li>)}
            </ul>}
            <div className="flex flex-wrap items-center gap-2"><Button variant="outline" size="sm" disabled={queueCursors.length === 1 || queue.isFetching} onClick={() => setQueueCursors(previous => previous.slice(0, -1))}>Previous</Button><span>Page {queueCursors.length}</span><Button variant="outline" size="sm" disabled={!queue.data?.has_more || queue.isFetching} onClick={() => { if (queue.data?.next_cursor) setQueueCursors(previous => [...previous, queue.data!.next_cursor!]); }}>Next</Button></div>
            <p className="text-xs text-muted-foreground">Only documents you can access are shown. Open a document to review its file checks and retry if your role permits it. Results may change while files are processed.</p>
          </div>
        </ERPPanel>}
        <Dialog open={stationOpen} onOpenChange={(value) => { if (!value && stationSecret && !window.confirm("Close without saving the one-time scanner configuration?")) return; setStationOpen(value); if (!value) { setStationSecret(""); setStationConfig(""); } }}>
          <DialogContent className="max-h-[90dvh] max-w-2xl overflow-y-auto">
            <DialogHeader><DialogTitle>{stationSecret ? "Save scanner configuration" : "Add scanner"}</DialogTitle></DialogHeader>
            {stationSecret ? <div className="space-y-3 text-sm">
              <p>Save this configuration securely on the scanner workstation. It contains a one-time key and cannot be shown again.</p>
              <textarea readOnly aria-label="Scanner workstation configuration" value={stationConfig} className="h-48 w-full rounded border p-2 font-mono text-xs" />
              <Button onClick={() => { const url = URL.createObjectURL(new Blob([stationConfig], { type: "application/json" })); const link = document.createElement("a"); link.href = url; link.download = "station.json"; link.click(); URL.revokeObjectURL(url); }}>Download station configuration</Button>
              <p>On the workstation, run <code>python scripts/records_scan_agent.py serve --config station.json</code>. Refresh the list to check its heartbeat.</p>
              <Button variant="outline" onClick={() => { setStationSecret(""); setStationConfig(""); setStationOpen(false); }}>Done</Button>
            </div> : <div className="space-y-3 text-sm">
              <label className={labelClass}>Scanner name<Input value={stationName} onChange={e => setStationName(e.target.value)} /></label>
              <Pick label="Connection type" value={stationType} onChange={setStationType} optional={false}
                choices={[{ value: "driver", label: "Local scanner / driver" }, { value: "network", label: "Network scanner" }]} />
              <Pick label="Workstation driver" value={stationAdapter} onChange={setStationAdapter} optional={false}
                choices={[{ value: "wia", label: "Windows WIA" }, { value: "sane", label: "Linux SANE" }]} />
              <p className="text-muted-foreground">Install the device driver or configure the network scanner on the workstation first. Run <code>python scripts/records_scan_agent.py list-devices --adapter {stationAdapter}</code> there and copy the device ID below.</p>
              <label className={labelClass}>Device ID<Input value={stationDevice} maxLength={500} onChange={e => setStationDevice(e.target.value)} /></label>
              <label className={labelClass}>Private output folder on workstation<Input value={stationOutput} onChange={e => setStationOutput(e.target.value)} placeholder={stationAdapter === "wia" ? "C:\\ScannerOutput" : "/var/lib/edrms-scans"} /></label>
              <label className={labelClass}>EDRMS server URL<Input value={stationServer} onChange={e => setStationServer(e.target.value)} /></label>
              {stationError && <p role="alert" className="text-destructive">{stationError}</p>}
              <Button disabled={stationBusy || !stationName.trim() || !stationDevice.trim() || !stationOutput.trim() || !stationServer.trim()} onClick={async () => {
                setStationError("");
                try { const url = new URL(stationServer); if (url.username || url.password || url.search || url.hash || (url.protocol !== "https:" && !(url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)))) throw new Error("Use an HTTPS EDRMS server URL (HTTP is allowed only for localhost), without credentials or query parameters."); } catch (e) { setStationError(e instanceof TypeError ? "Enter a valid EDRMS server URL." : (e as Error).message); return; }
                setStationBusy(true); try { const result = await recordsApi<{ station_key: string }>(token, "scanner-stations/", "POST", { name: stationName, connection_type: stationType, adapter: stationAdapter, device: stationDevice.trim() }); setStationSecret(result.station_key); setStationConfig(JSON.stringify({ adapter: stationAdapter, device: stationDevice.trim(), output_directory: stationOutput.trim(), server_url: stationServer.replace(/\/$/, ""), station_key: result.station_key, pages: 1, max_job_pages: 50, output_format: "pdf" }, null, 2)); setStationName(""); setStationDevice(""); setStationOutput(""); await stations.refetch(); } catch (e) { setStationError((e as Error).message); } finally { setStationBusy(false); }
              }}>Register scanner</Button>
            </div>}
          </DialogContent>
        </Dialog>
          {section === "ocr" && (
          <ERPPanel
            title={<h2>Text recognition</h2>}
            className="[&>div:first-child]:flex-wrap"
            actions={
              <Button
                size="sm"
                variant="outline"
                disabled={health.isFetching}
                onClick={() => health.refetch()}
              >
                Check again
              </Button>
            }
          >
            <div className="space-y-2 p-4 text-sm">
              {health.isLoading ? (
                <p role="status">Checking text recognition...</p>
              ) : health.isError ? (
                <p role="alert">
                  Text recognition status could not be checked. Try Check again.
                </p>
              ) : (
                <>
                  <p className="font-medium">
                    {textReady && pdfReady
                      ? "Text recognition tools are available on this server"
                      : textReady
                        ? "Image text recognition available; scanned PDFs need setup"
                        : "Text recognition needs setup"}
                  </p>
                  <p>
                    {textReady
                      ? `Available languages: ${health.data?.languages
                          .filter((code) => code !== "osd")
                          .map(languageLabel)
                          .join(", ")}.`
                      : "You can still scan, upload, preview and store files. Searching the words inside scanned pages needs the OCR tools installed first."}
                  </p>
                  {(!textReady || !pdfReady) && (
                    <p className="text-muted-foreground">
                      Text recognition needs administrator setup. See the
                      operator guide.
                    </p>
                  )}
                  <p className="text-xs text-muted-foreground">
                    This checks this server's tools, not a physical scanner or a
                    separate processing worker.
                  </p>
                </>
              )}
            </div>
          </ERPPanel>)}
        {(section === "profiles" || section === "languages") && <>
        <ERPPanel
          title={<h2>{section === "languages" ? "Languages by capture profile" : "Saved capture profiles"}</h2>}
          className="[&>div:first-child]:flex-wrap"
          actions={
            <Button
              variant="outline"
              onClick={() => {
                setDraft({ ...blank, code: `capture-${Date.now()}` });
                setEditing(null);
                setError(null);
                setOpen(true);
              }}
            >
              Add capture profile
            </Button>
          }
        >
          {profiles.isError && (
            <p role="alert" className="p-3">
              {profiles.error.message}{" "}
              <button className="underline" onClick={() => profiles.refetch()}>
                Retry
              </button>
            </p>
          )}
          <ERPDataTable
            server
            bounded
            ordering={list.ordering}
            onOrdering={list.setOrdering}
            rows={profiles.data?.results || []}
            loading={profiles.isLoading}
            preferenceKey={`records-profiles:${user?.id}:${user?.organization_id}`}
            columns={[
              {
                key: "name",
                label: "Profile",
                sortKey: "name",
                render: (p: CaptureProfile) => (
                  <span className="font-medium">{p.name}</span>
                ),
              },
              {
                key: "language",
                label: "Text recognition",
                render: (p: CaptureProfile) =>
                  p.ocr_enabled ? languageLabel(p.ocr_language) : "Disabled",
              },
              {
                key: "pages",
                label: "Page limit",
                render: (p: CaptureProfile) => p.max_pages,
              },
              {
                key: "state",
                label: "Status",
                render: (p: CaptureProfile) =>
                  p.is_active ? "Active" : "Inactive",
              },
            ]}
            rowActions={(p) => (
              <Button
                variant="ghost"
                aria-label={`Edit ${p.name}`}
                onClick={() => {
                  setDraft(p);
                  setEditing(p.id);
                  setError(null);
                  setOpen(true);
                }}
              >
                Edit
              </Button>
            )}
            emptyState="No capture profiles. Add a profile to save filing and OCR defaults."
          />
          <ListingPagination
            page={list.page}
            pageSize={list.pageSize}
            totalCount={profiles.data?.count || 0}
            onPage={list.setPage}
            onPageSize={list.setPageSize}
            wrap
          />
        </ERPPanel>
        </>}
        {section === "ocr" && (
        <details className="rounded-xl border p-4 text-sm">
          <summary className="cursor-pointer font-medium">
            Administrator setup & technical details
          </summary>
          <div className="mt-4 space-y-5">
            <p>
              <a
                className="underline"
                href="/help/edrms-operator-guide.html"
                target="_blank"
                rel="noreferrer"
              >
                Open EDRMS operator guide
              </a>
            </p>
            <section className="space-y-2">
              <dl className="grid gap-x-4 gap-y-1 rounded-md bg-muted p-3 sm:grid-cols-2">
                <dt>Tesseract</dt>
                <dd>
                  {health.data
                    ? health.data.ocr_engine === "ready"
                      ? "Available"
                      : "Missing or unavailable"
                    : "Not checked"}
                </dd>
                <dt>Poppler (PDF renderer)</dt>
                <dd>
                  {health.data
                    ? pdfReady
                      ? "Available"
                      : "Missing or unavailable"
                    : "Not checked"}
                </dd>
                <dt>Installed language codes</dt>
                <dd>{health.data?.languages.join(", ") || "None detected"}</dd>
                <dt>Office preview converter</dt>
                <dd>
                  {health.data
                    ? health.data.office_converter === "ready"
                      ? "Available"
                      : "Missing or unavailable"
                    : "Not checked"}
                </dd>
              </dl>
              <p className="text-muted-foreground">
                Office conversion is separate from OCR. This check does not test
                a physical scanner or a separate worker.
              </p>
            </section>
          </div>
        </details>)}
        <Dialog
          dirtyTracking="caller"
          open={open && active}
          onOpenChange={(value) => {
            if (value || (!busy && canClose())) setOpen(value);
          }}
        >
          <DialogContent className="max-h-[90dvh] max-w-3xl overflow-y-auto">
            <DialogHeader>
              <DialogTitle>
                {editing ? "Edit capture profile" : "Add capture profile"}
              </DialogTitle>
            </DialogHeader>
            <form
              className="grid gap-4 sm:grid-cols-2"
              onSubmit={async (e) => {
                e.preventDefault();
                setBusy(true);
                setError(null);
                try {
                  await recordsApi(
                    token,
                    `configuration/capture-profiles/${editing ? `${editing}/` : ""}`,
                    editing ? "PATCH" : "POST",
                    draft,
                  );
                  setOpen(false);
                  await profiles.refetch();
                } catch (e) {
                  setError(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <div className="sm:col-span-2">
                <ErrorSummary error={error} />
                <p className="text-sm text-muted-foreground">
                  Save the filing and language choices to reuse for scanned or
                  uploaded documents. Changing this profile does not change
                  existing documents.
                </p>
              </div>
              {[
                ["name", "Profile name"],
                ["department", "Default department"],
                ["description", "Instructions / description"],
              ].map(([key, label]) => (
                <label key={key} className={labelClass}>
                  {label}
                  <Input
                    name={key}
                    required={key === "name"}
                    value={String(draft[key as keyof typeof draft] ?? "")}
                    onChange={(e) => update(key, e.target.value)}
                  />
                </label>
              ))}
              <Pick
                label="Text recognition language"
                optional={false}
                value={draft.ocr_language}
                onChange={(value) => update("ocr_language", value)}
                choices={[
                  ...new Set(["eng", "swa", "eng+swa", ...(health.data?.languages.filter((code) => code !== "osd") || []), draft.ocr_language]),
                ]
                  .filter(Boolean)
                  .map((value) => ({ value, label: languageLabel(value) }))}
              />
              <label className={labelClass}>
                Pages to process for text recognition
                <Input
                  name="max_pages"
                  type="number"
                  min={1}
                  max={50}
                  required
                  value={draft.max_pages}
                  onChange={(e) => update("max_pages", Number(e.target.value))}
                />
              </label>
              <Pick
                label="Default branch"
                value={String(draft.branch || "")}
                onChange={(value) =>
                  update("branch", value ? Number(value) : null)
                }
                choices={(config.data?.branches || []).map((c) => ({
                  value: c.id,
                  label: c.name,
                }))}
              />
              <Pick
                label="Default document template"
                value={String(draft.data_class || "")}
                onChange={(value) =>
                  update("data_class", value ? Number(value) : null)
                }
                choices={(config.data?.["data-classes"] || []).map((c) => ({
                  value: c.id,
                  label: c.name,
                }))}
              />
              <SearchChoice
                label="Default file plan location"
                kind="classification"
                value={String(draft.classification || "")}
                onChange={(value) =>
                  update("classification", value ? Number(value) : null)
                }
              />
              <Pick
                label="Default confidentiality"
                optional={false}
                value={draft.confidentiality}
                onChange={(value) => update("confidentiality", value)}
                choices={["internal", "confidential", "restricted"].map(
                  (value) => ({ value, label: value }),
                )}
              />
              <Pick
                label="Correspondence direction"
                value={draft.direction}
                onChange={(value) => update("direction", value)}
                choices={["incoming", "outgoing", "internal"].map((value) => ({
                  value,
                  label: value,
                }))}
              />
              {[
                ["ocr_enabled", "Make scanned text searchable (OCR)"],
                ["is_active", "Active profile"],
              ].map(([key, label]) => (
                <label key={key} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={!!draft[key as keyof typeof draft]}
                    onChange={(e) => update(key, e.target.checked)}
                  />
                  {label}
                </label>
              ))}
              <p className="text-sm text-muted-foreground sm:col-span-2">
                Recognition runs after the file is saved. The selected languages
                must be installed on the processing worker. Saving a profile
                does not install OCR tools.
              </p>
              <details className="rounded-md border p-3 text-sm sm:col-span-2">
                <summary className="cursor-pointer font-medium">
                  Advanced profile settings
                </summary>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <label className={labelClass}>
                    Profile code
                    <Input
                      name="code"
                      required
                      value={draft.code}
                      onChange={(e) => update("code", e.target.value)}
                    />
                  </label>
                  <label className={labelClass}>
                    Custom language codes
                    <Input
                      name="ocr_language"
                      required
                      value={draft.ocr_language}
                      onChange={(e) => update("ocr_language", e.target.value)}
                    />
                  </label>
                  <Pick
                    label="Private folder alias"
                    value={draft.folder_alias}
                    onChange={(value) => update("folder_alias", value)}
                    choices={(health.data?.folder_aliases || []).map(
                      (alias) => ({ value: alias, label: alias }),
                    )}
                  />
                  <p className="text-muted-foreground">
                    The profile code identifies this preset to integrations. Use
                    Tesseract codes for other languages. A folder alias is only
                    needed for operator-run folder imports.
                  </p>
                </div>
              </details>
              <div className="flex justify-end gap-2 border-t pt-3 sm:col-span-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy}
                  onClick={() => {
                    if (canClose()) setOpen(false);
                  }}
                >
                  Cancel
                </Button>
                <Button disabled={busy}>
                  {busy ? "Saving…" : "Save capture profile"}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>
      </ERPWorkspacePage>
    </div>
  );
}
