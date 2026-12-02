import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ERPPageTitle } from "@/components/erp/workspace/page-title";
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
};

export default function SystemUpdates() {
  const { token } = useAuth();
  const { toast } = useToast();
  const [approve, setApprove] = useState(false);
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
    refetchInterval: 60000,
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
      setApprove(false);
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
  return (
    <div className="space-y-5">
      <ERPPageTitle className="text-2xl font-semibold">
        System updates
      </ERPPageTitle>
      <p className="text-sm text-muted-foreground">
        Check published releases, review what changed and approve an update for
        installation.
      </p>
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
              Product: {info.installation.profile} · Modules:{" "}
              {info.installation.modules.join(", ")}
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
                  The operator must configure this installation's HTTPS SaaS
                  authority, licence key and trusted verification key.
                </p>
              )}
              {!info.installation.release && (
                <p role="alert">
                  Install a versioned package manually once to enable online
                  update discovery.
                </p>
              )}
              <Button
                disabled={
                  !info.configured ||
                  !info.installation.release ||
                  check.isPending ||
                  download.isPending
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
                    disabled={download.isPending || check.isPending}
                    onClick={() => setApprove(true)}
                  >
                    Approve and download update
                  </Button>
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
                Installation requires your deployment operator to back up the
                existing database and document volumes, then replace the
                application containers using the same project name and
                deployment ID. A code update does not renew the annual licence.
              </p>
            </>
          )}
        </>
      )}
      <AlertDialog
        open={approve}
        onOpenChange={(open) => !download.isPending && setApprove(open)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Approve update {info?.available?.version}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              Approve and download the verified source ZIP for your deployment
              operator. Arrange a backup and maintenance window before
              installation. This action does not replace containers or change
              the database.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={download.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              disabled={download.isPending}
              onClick={(event) => {
                event.preventDefault();
                download.mutate();
              }}
            >
              {download.isPending ? "Downloading..." : "Approve and download"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
