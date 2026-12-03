import { moduleLabel } from "@/lib/system-labels";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ERPPageHeader } from "@/components/erp/workspace/workspace-ui";
import { CompactWorkspaceToolbar, WorkspaceIconButton } from "@/components/erp/workspace/compact-workspace";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";

type Status = {
  installation: {
    profile: string;
    modules: string[];
    authority: boolean;
    release: { id: string; version: string; source_revision: string } | null;
  };
  configured: boolean;
  automatic_checks: boolean;
  checked_at: string | null;
  error: string;
  available: {
    release_id: string;
    version: string;
    notes: string;
    bytes: number;
    source_revision: string;
    sha256: string;
  } | null;
  approved_release: string | null;
  installer?: { online: boolean; job: { id: string; status: string; version: string; message: string; updated_at: string } | null };
};

export default function SystemUpdates() {
  const { token } = useAuth();
  const { toast } = useToast();
  const [approve, setApprove] = useState<'install' | 'download' | null>(null);
  async function request(method = "GET", path = "", data?: unknown) {
    const response = await fetch(`/api/platform/installation-updates/${path}`, {
      method,
      headers: {
        Authorization: `Token ${token}`,
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(
        body.detail ||
          "Update information is temporarily unavailable. Try again.",
      );
    }
    return response;
  }
  const status = useQuery({
    queryKey: ["installation-updates", token],
    enabled: !!token,
    queryFn: async () => (await request()).json() as Promise<Status>,
    refetchInterval: query => {
      const phase = query.state.data?.installer?.job?.status;
      return phase && !['succeeded', 'failed', 'rolled_back'].includes(phase) ? 5000 : 60000;
    },
  });
  const install = useMutation({
    mutationFn: () => request('POST', 'install/', { release_id: status.data?.available?.release_id }),
    onSuccess: () => { setApprove(null); void status.refetch(); toast({ title: 'Installation approved', description: 'The local installer will prepare the update, make a backup and restart the application.' }); },
    onError: (error: Error) => toast({ title: 'Installation could not start', description: error.message, variant: 'destructive' }),
  });
  const check = useMutation({
    mutationFn: () => request("POST", "", {}),
    onSuccess: () => status.refetch(),
    onError: (error: Error) =>
      toast({
        title: "Update check failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const download = useMutation({
    mutationFn: async () => {
      const response = await request("POST", "download/", {
        release_id: status.data?.available?.release_id,
      });
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `product-update-${status.data?.available?.version}.zip`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    },
    onSuccess: () => {
      setApprove(null);
      status.refetch();
      toast({
        title: "Update approved and downloaded",
        description:
          "Give the ZIP to your deployment operator and follow its PRODUCT_UPDATES guide. The running version has not changed.",
      });
    },
    onError: (error: Error) =>
      toast({
        title: "Update download failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const info = status.data;
  const job = info?.installer?.job;
  const activeJob = !!job && !['succeeded', 'failed', 'rolled_back'].includes(job.status);
  const busy = download.isPending || install.isPending || activeJob;
  return (
    <div className="space-y-5">
      <ERPPageHeader title="System updates" description="Check published releases, review what changed and approve an update for installation." />
      <CompactWorkspaceToolbar label="System update controls"><WorkspaceIconButton label="Refresh update status" onClick={() => void status.refetch()} disabled={status.isFetching}><RefreshCw aria-hidden="true" /></WorkspaceIconButton></CompactWorkspaceToolbar>
      {status.error && <p role="alert">{status.error.message}</p>}
      {info && (
        <>
          <div className="space-y-2 rounded border p-4">
            <p>
              Installed version:{" "}
              <strong>
                {info.installation.release?.version ||
                  "Unversioned development source"}
              </strong>
            </p>
            <p className="text-sm">
              Product: {moduleLabel(info.installation.profile)} · Modules:{" "}
              {info.installation.modules.map(moduleLabel).join(", ")}
            </p>
            <p className="text-sm">
              Last checked:{" "}
              {info.checked_at
                ? new Date(info.checked_at).toLocaleString()
                : "Not checked yet"}
            </p>
            <p className="text-sm">
              {info.automatic_checks
                ? "Checks run hourly when the included worker and scheduler are running."
                : "Automatic checks are disabled; an administrator can check manually."}
            </p>
          </div>
          {info.installation.authority ? (
            <p>
              Publish client updates from Products &amp; Distribution. Update
              this maintained SaaS installation through your normal deployment
              process.
            </p>
          ) : (
            <>
              {!info.configured && (
                <p role="alert">
                  The operator must configure this installation's secure update service, licence key and trusted verification key.
                </p>
              )}
              {!info.installation.release && (
                <p role="alert">
                  Install a versioned package manually once to enable online
                  update discovery.
                </p>
              )}
              <p className="text-sm">Local installer: {info.installer?.online ? 'Connected' : 'Offline — an operator must set it up or reconnect it before installation.'}</p>
              {job && <div role="status" className="space-y-1 rounded border p-4"><p className="font-medium">Update {job.version}: {job.status.replaceAll('_', ' ')}</p><p className="text-sm">{job.message}</p>{activeJob && <p className="text-sm text-muted-foreground">You can return here after the application restarts. Do not approve another update during installation.</p>}</div>}
              <Button
                disabled={
                  !info.configured ||
                  !info.installation.release ||
                  check.isPending ||
                  busy
                }
                onClick={() => check.mutate()}
              >
                {check.isPending ? "Checking..." : "Check for updates"}
              </Button>
              {info.error && (
                <p role="alert" className="text-sm text-destructive">
                  {info.error}
                </p>
              )}
              {info.available ? (
                <div className="space-y-3 rounded border p-4">
                  <h2 className="font-semibold">
                    Update available: {info.available.version}
                  </h2>
                  <p className="whitespace-pre-wrap text-sm">
                    {info.available.notes}
                  </p>
                  <p className="text-sm">
                    Verified source package ·{" "}
                    {(info.available.bytes / 1048576).toFixed(1)} MB
                  </p>
                  <p className="break-all font-mono text-xs">
                    SHA256: {info.available.sha256}
                  </p>
                  <Button
                    disabled={busy || check.isPending || !info.installer?.online}
                    onClick={() => setApprove('install')}
                  >
                    Approve and install update
                  </Button>
                  <Button variant="outline" disabled={busy || check.isPending} onClick={() => setApprove('download')}>Download for operator</Button>
                  {info.approved_release === info.available.release_id && (
                    <p className="text-sm">
                      This update was approved for download. Installed version
                      is still {info.installation.release?.version}; downloading
                      does not install it.
                    </p>
                  )}
                </div>
              ) : (
                info.checked_at &&
                !info.error && (
                  <p>No newer compatible published release is available.</p>
                )
              )}
              <p className="text-sm text-muted-foreground">
                Administrator approval starts the separately configured local installer. It builds while the current version runs, waits for Office editors and background jobs, backs up existing data and replaces the application containers. A short maintenance interruption is required. A code update does not renew the annual licence.
              </p>
            </>
          )}
        </>
      )}
      <AlertDialog
        open={approve !== null}
        onOpenChange={(open) => !download.isPending && !install.isPending && !open && setApprove(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Approve update {info?.available?.version}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              {approve === 'install' ? 'Install this verified release on this system? Close Office editors first. The installer backs up the database and documents, applies migrations and briefly restarts the application. Failed health checks trigger restoration of the previous version and its matching backup. Your annual licence expiry stays unchanged.' : 'Download the verified source ZIP for your deployment operator. Downloading does not install the update or change the database.'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={download.isPending || install.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              disabled={download.isPending || install.isPending}
              onClick={(event) => {
                event.preventDefault();
                if (approve === 'install') install.mutate(); else download.mutate();
              }}
            >
              {install.isPending ? 'Queuing...' : download.isPending ? 'Downloading...' : approve === 'install' ? 'Approve and install' : 'Approve and download'}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
