import { useEffect, useState } from "react";
import { Link, useLocation } from "wouter";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { WorkspaceIconButton } from '@/components/erp/workspace/compact-workspace';
import { ScanLine } from 'lucide-react';
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { recordsApi, useRecords, labelClass, Pick } from "./shared";
import type { CaptureProfile } from "./capture-settings";

type Station = { id: number; name: string; last_seen: string | null };
type Job = {
  id: number;
  status: string;
  document: number | null;
  error: string;
};

export function ScanDocument({ className, iconOnly = false }: { className?: string; iconOnly?: boolean } = {}) {
  const { token } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const [, navigate] = useLocation();
  const [open, setOpen] = useState(false);
  const stations = useRecords<Station[]>("scanner-stations/", open);
  const profiles = useRecords<CaptureProfile[]>(
    "configuration/capture-profiles/",
    open,
  );
  const [station, setStation] = useState("");
  const [profile, setProfile] = useState("");
  const [pages, setPages] = useState(1);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = profiles.data?.find((p) => String(p.id) === profile);
  useEffect(() => {
    if (!active || !job || !["queued", "claimed"].includes(job.status)) return;
    const timer = window.setInterval(() => {
      void recordsApi<Job>(token, `scan-jobs/${job.id}/`)
        .then(setJob)
        .catch((e) => setError(e.message));
    }, 2500);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.status, token, active]);
  return (
    <>
      {iconOnly ? <WorkspaceIconButton label="Scan document" onClick={() => { setOpen(true); setError(''); }}><ScanLine aria-hidden="true" /></WorkspaceIconButton> : <Button
        aria-label="Scan document"
        className={className}
        variant="outline"
        onClick={() => {
          setOpen(true);
          setError("");
        }}
      >
        Scan document
      </Button>}
      <Dialog open={open && active} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90dvh] overflow-auto">
          <DialogHeader>
            <DialogTitle>Scan document</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            Load the original into the selected workstation's scanner. Its local
            agent uses the installed Windows or Linux driver, then uploads a
            private draft for OCR and review.
          </p>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {(stations.error || profiles.error) && (
            <p role="alert">
              Scanner setup could not be loaded. Close and retry.
            </p>
          )}
          {!stations.isLoading && !stations.data?.length && (
            <p className="text-sm">
              No scanner station is connected. An administrator must register a
              station in{" "}
              <Link href="/records/capture?section=scanner" className="underline">
                Scanner connections
              </Link>{" "}
              and run the local agent. You can also upload files made by your
              scanner's own software.
            </p>
          )}
          <Pick label="Scanner station" value={station} onChange={setStation}
            choices={(stations.data || []).map((s) => ({ value: s.id,
              label: `${s.name} - ${s.last_seen && Date.now() - Date.parse(s.last_seen) < 120000 ? "online" : "offline"}` }))} />
          <Pick label="Capture / OCR profile" value={profile} onChange={setProfile}
            choices={(profiles.data || []).filter((p) => p.is_active).map((p) => ({ value: p.id, label: p.name }))} />
          <label className={labelClass}>
            Pages
            <Input
              type="number"
              min={1}
              max={selected?.max_pages || 50}
              value={pages}
              onChange={(e) => setPages(Number(e.target.value))}
            />
          </label>
          {selected && (
            <p className="text-xs text-muted-foreground">
              {selected.ocr_enabled
                ? `OCR: ${selected.ocr_language}; processed by the indexing worker after upload.`
                : "OCR disabled for this profile."}{" "}
              Device feeder/duplex settings are configured on the workstation.
            </p>
          )}
          {job && (
            <p role="status" className="text-sm">
              Scan #{job.id}: {job.status}. {job.error}
              {["queued", "claimed"].includes(job.status) &&
                " You may close this dialog; the station will finish the requested scan."}
            </p>
          )}
          {job && ["queued", "claimed"].includes(job.status) && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={async () => {
                if (
                  !window.confirm(
                    "Cancel repository capture? An active scanner may still finish; its local output will be retained.",
                  )
                )
                  return;
                try {
                  setJob(
                    await recordsApi<Job>(
                      token,
                      `scan-jobs/${job.id}/`,
                      "DELETE",
                    ),
                  );
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              Cancel scan job
            </Button>
          )}
          {job?.document ? (
            <Button
              onClick={() => {
                setOpen(false);
                navigate(`/records/${job.document}`);
              }}
            >
              Open scanned draft
            </Button>
          ) : (
            <Button
              disabled={
                !station ||
                !profile ||
                busy ||
                (!!job && ["queued", "claimed"].includes(job.status))
              }
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  setJob(
                    await recordsApi<Job>(token, "scan-jobs/", "POST", {
                      station: Number(station),
                      profile: Number(profile),
                      pages,
                    }),
                  );
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "Requesting scan…" : "Start scan"}
            </Button>
          )}
          {job && !["queued", "claimed"].includes(job.status) && (
            <Button variant="outline" onClick={() => setJob(null)}>
              Prepare another scan
            </Button>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
