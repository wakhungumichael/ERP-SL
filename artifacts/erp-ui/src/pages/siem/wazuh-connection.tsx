import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  CircleAlert,
  KeyRound,
  Loader2,
  PlugZap,
  Save,
  ShieldCheck,
} from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { useToast } from "@/hooks/use-toast";

type Connection = {
  configured: boolean;
  id: string | null;
  name: string;
  deployment_type: "ssh_tunnel" | "same_host" | "custom";
  is_active: boolean;
  manager_url: string;
  indexer_url: string;
  manager_tls_server_name: string;
  indexer_tls_server_name: string;
  manager_user: string;
  indexer_user: string;
  index_pattern: string;
  ca_certificate: string;
  dedicated: boolean;
  enabled: boolean;
  manager_password_configured: boolean;
  indexer_password_configured: boolean;
  last_test_at: string | null;
  last_test_status: string;
  last_test_message: string;
};
type Profile = {
  id: string;
  name: string;
  deployment_type: Connection["deployment_type"];
  is_active: boolean;
  enabled: boolean;
  last_test_status: string;
};
type Profiles = { active_profile_id: string; profiles: Profile[] };
type Draft = Pick<
  Connection,
  | "manager_url"
  | "indexer_url"
  | "manager_tls_server_name"
  | "indexer_tls_server_name"
  | "manager_user"
  | "indexer_user"
  | "index_pattern"
  | "ca_certificate"
  | "dedicated"
  | "enabled"
> & { manager_password: string; indexer_password: string };
const EMPTY: Draft = {
  manager_url: "",
  indexer_url: "",
  manager_tls_server_name: "",
  indexer_tls_server_name: "",
  manager_user: "",
  indexer_user: "",
  manager_password: "",
  indexer_password: "",
  index_pattern: "wazuh-alerts-4.x-*",
  ca_certificate: "",
  dedicated: false,
  enabled: false,
};
type TestResult = {
  ok: boolean;
  message: string;
  manager_connected: boolean;
  indexer_connected: boolean;
  checked_at: string;
};

export default function WazuhConnectionPanel() {
  const { token, user, role } = useAuth();
  const active = useWorkspaceTab()?.active !== false;
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const allowed =
    role === "superadmin" ||
    role === "tenant_admin" ||
    (Array.isArray(user?.permissions) &&
      user.permissions.includes("SL_SIEM.configure_wazuh"));
  const key = [
    "siem",
    "connection",
    token,
    user?.organization_id,
    user?.active_membership_id,
    user?.active_role_group_name,
  ];
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [dirty, setDirty] = useState(false);
  const [selectedProfile, setSelectedProfile] = useState<{ id: string; scope: string } | null>(null);
  const [newProfileName, setNewProfileName] = useState("");
  const [newProfileType, setNewProfileType] =
    useState<Connection["deployment_type"]>("ssh_tunnel");
  const [showNewProfile, setShowNewProfile] = useState(false);
  const request = async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(`/api/siem/${path}`, {
      ...init,
      headers: {
        Authorization: `Token ${token}`,
        "Content-Type": "application/json",
        ...init?.headers,
      },
    });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json();
  };
  const profilesQuery = useQuery({
    queryKey: ["siem", "connection-profiles", ...key.slice(2)],
    enabled: Boolean(token && active && allowed),
    retry: false,
    queryFn: ({ signal }) => request<Profiles>("connection/profiles/", { signal }),
  });
  const profileScope = [user?.organization_id, user?.active_membership_id, user?.active_role_group_name].join(":");
  const selectedProfileId = selectedProfile?.scope === profileScope ? selectedProfile.id : "";
  const profileId = selectedProfileId || profilesQuery.data?.active_profile_id ||
    profilesQuery.data?.profiles[0]?.id || "";
  const connectionKey = [...key, profileId];
  const query = useQuery({
    queryKey: connectionKey,
    enabled: Boolean(token && active && allowed && !profilesQuery.isLoading),
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => request<Connection>(
      `connection/${profileId ? `?profile_id=${encodeURIComponent(profileId)}` : ""}`,
      { signal },
    ),
  });
  useEffect(() => {
    const data = query.data;
    setDraft(
      data
        ? {
            manager_url: data.manager_url,
            indexer_url: data.indexer_url,
            manager_tls_server_name: data.manager_tls_server_name ?? "",
            indexer_tls_server_name: data.indexer_tls_server_name ?? "",
            manager_user: data.manager_user,
            indexer_user: data.indexer_user,
            index_pattern: data.index_pattern,
            ca_certificate: data.ca_certificate,
            dedicated: data.dedicated,
            enabled: data.enabled,
            manager_password: "",
            indexer_password: "",
          }
        : EMPTY,
    );
    setDirty(false);
  }, [query.data, user?.organization_id, user?.active_membership_id]);
  function update<K extends keyof Draft>(name: K, value: Draft[K]) {
    setDraft((previous) => ({ ...previous, [name]: value }));
    setDirty(true);
  }
  const save = useMutation({
    mutationFn: () =>
      request<Connection>(`connection/${profileId ? `?profile_id=${encodeURIComponent(profileId)}` : ""}`, {
        method: "PUT",
        body: JSON.stringify(draft),
      }),
    onSuccess: (data) => {
      if (data.id) setSelectedProfile({ id: data.id, scope: profileScope });
      queryClient.setQueryData([...key, data.id ?? ""], data);
      queryClient.invalidateQueries({ queryKey: ["siem", "connection-profiles"] });
      setDirty(false);
      toast({
        title: "Connection profile saved",
        description: "Test it before activating it for SIEM imports.",
      });
    },
    onError: (error: Error) =>
      toast({
        title: "Settings could not be saved",
        description: error.message,
        variant: "destructive",
      }),
  });
  const test = useMutation({
    mutationFn: () =>
      request<TestResult>(`connection/test/${profileId ? `?profile_id=${encodeURIComponent(profileId)}` : ""}`, { method: "POST", body: "{}" }),
    onSuccess: async (result) => {
      await query.refetch();
      toast({
        title: result.ok
          ? "Security engine connection verified"
          : "Connection needs attention",
        description: result.message,
        variant: result.ok ? "default" : "destructive",
      });
    },
    onError: (error: Error) =>
      toast({
        title: "Connection test could not run",
        description: error.message,
        variant: "destructive",
      }),
  });
  const createProfile = useMutation({
    mutationFn: () => request<Connection>("connection/profiles/", {
      method: "POST",
      body: JSON.stringify({ name: newProfileName, deployment_type: newProfileType }),
    }),
    onSuccess: async (created) => {
      if (created.id) setSelectedProfile({ id: created.id, scope: profileScope });
      setNewProfileName("");
      setShowNewProfile(false);
      await queryClient.invalidateQueries({ queryKey: ["siem", "connection-profiles"] });
      toast({ title: "Profile created", description: "Add its trusted certificate and service accounts, then test it." });
    },
    onError: (error: Error) => toast({ title: "Profile could not be created", description: error.message, variant: "destructive" }),
  });
  const activate = useMutation({
    mutationFn: () => request<Connection>(`connection/profiles/${profileId}/activate/`, { method: "POST", body: "{}" }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["siem"] });
      await profilesQuery.refetch();
      toast({ title: "Active Security engine profile switched", description: "New imports and connection status now use this profile." });
    },
    onError: (error: Error) => toast({ title: "Profile could not be activated", description: error.message, variant: "destructive" }),
  });
  const busy = save.isPending || test.isPending || createProfile.isPending || activate.isPending;
  const status = query.data?.last_test_status ?? "never";
  if (!allowed)
    return (
      <section className="rounded-lg border bg-card p-5 text-sm text-muted-foreground">
        Organization administrators can configure Security engine here. Other authorized
        roles need the Security engine configuration permission.
      </section>
    );
  return (
    <ERPPanel
      title={
        <div className="space-y-1">
          <h2 className="text-sm font-semibold">Connect Security engine</h2>
          <p className="text-xs font-normal text-muted-foreground">
            Set up the security engine for this organization. Saving settings
            does not contact the server.
          </p>
        </div>
      }
      actions={<span
          className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] ${status === "success" ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : status === "failed" ? "bg-red-500/10 text-red-700 dark:text-red-300" : "bg-muted text-muted-foreground"}`}
        >
          {status === "success" ? (
            <CheckCircle2 className="h-3 w-3" />
          ) : (
            <PlugZap className="h-3 w-3" />
          )}
          {status === "success"
            ? "Connection verified"
            : status === "failed"
              ? "Needs attention"
              : "Not tested"}
        </span>}
      className="w-full"
    >
      {profilesQuery.error || query.error ? (
        <div role="alert" className="p-5 text-sm text-red-600">
          {profilesQuery.error instanceof Error
            ? profilesQuery.error.message
            : query.error instanceof Error
              ? query.error.message
              : "Could not load Security engine connection profiles."}
        </div>
      ) : query.isLoading ? (
        <div
          role="status"
          className="flex gap-2 p-5 text-sm text-muted-foreground"
        >
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading connection settings...
        </div>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate();
          }}
          className="space-y-4 p-4"
        >
          <div className="space-y-3 rounded-lg border bg-muted/30 p-3">
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-60 flex-1 space-y-1.5 text-xs">
                <span className="font-medium">Connection profile</span>
                <select
                  aria-label="Security engine connection profile"
                  className="h-9 w-full rounded-md border bg-background px-3"
                  value={profileId}
                  disabled={busy || dirty}
                  onChange={(event) => setSelectedProfile({ id: event.target.value, scope: profileScope })}
                >
                  {profilesQuery.data?.profiles.map((profile) => (
                    <option key={profile.id} value={profile.id}>
                      {profile.name}{profile.is_active ? " · Active" : ""}
                    </option>
                  ))}
                  {!profilesQuery.data?.profiles.length && <option value="">Create your first profile</option>}
                </select>
              </label>
              <Button type="button" variant="outline" disabled={busy || dirty} onClick={() => setShowNewProfile((shown) => !shown)}>
                {showNewProfile ? "Cancel" : "Add profile"}
              </Button>
              {profileId && !query.data?.is_active && (
                <Button type="button" variant="outline" disabled={busy || dirty} onClick={() => activate.mutate()}>
                  {activate.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <PlugZap className="mr-2 h-4 w-4" />}
                  Activate profile
                </Button>
              )}
            </div>
            {showNewProfile && (
              <div className="grid gap-3 border-t pt-3 sm:grid-cols-[1fr_1fr_auto]">
                <Input aria-label="New profile name" placeholder="e.g. Local tunnel or Production" value={newProfileName} onChange={(event) => setNewProfileName(event.target.value)} />
                <select aria-label="New profile deployment type" className="h-9 rounded-md border bg-background px-3 text-sm" value={newProfileType} onChange={(event) => setNewProfileType(event.target.value as Connection["deployment_type"])}>
                  <option value="ssh_tunnel">Local SSH tunnel</option>
                  <option value="same_host">Same-host Docker</option>
                  <option value="custom">Custom endpoint</option>
                </select>
                <Button type="button" disabled={busy || !newProfileName.trim()} onClick={() => createProfile.mutate()}>
                  {createProfile.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}Create
                </Button>
              </div>
            )}
            <p className="text-xs leading-relaxed text-muted-foreground">
              No JSON upload is needed. Keep development and production settings in separate profiles; only the active profile is used for imports.
            </p>
            {query.data?.deployment_type === "same_host" && (
              <p className="text-xs text-muted-foreground">
                The ERP backend must share a Docker network with these Security engine containers. If it does not, use the SSH tunnel or an approved private proxy.
              </p>
            )}
            {query.data?.deployment_type === "ssh_tunnel" && (
              <p className="text-xs text-muted-foreground">
                Keep the SSH tunnel running while testing and importing. The preset uses localhost ports 15500/19200. For first-time SSH setup, leave service credentials blank and select the generated trusted-server-certificates.pem file below.
              </p>
            )}
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {(["manager", "indexer"] as const).map((engine) => (
              <fieldset
                key={engine}
                disabled={busy}
                className="space-y-3 rounded-lg border p-4"
              >
                <legend className="px-2 text-sm font-semibold">
                  {engine === "manager"
                    ? "Security manager API"
                    : "Security data index"}
                </legend>
                <label className="block space-y-1.5 text-xs">
                  <span className="font-medium">
                    {engine === "manager"
                      ? "Manager API URL"
                      : "Indexer API URL"}
                  </span>
                  <Input
                    type="url"
                    required
                    autoComplete="off"
                    placeholder={
                      engine === "manager"
                        ? "https://manager.example.org:55000"
                        : "https://indexer.example.org:9200"
                    }
                    value={draft[`${engine}_url`]}
                    onChange={(event) =>
                      update(`${engine}_url`, event.target.value)
                    }
                  />
                </label>
                <label className="block space-y-1.5 text-xs">
                  <span className="font-medium">
                    {engine === "manager"
                      ? "Manager service username"
                      : "Indexer service username"}
                  </span>
                  <Input
                    autoComplete="off"
                    value={draft[`${engine}_user`]}
                    onChange={(event) =>
                      update(`${engine}_user`, event.target.value)
                    }
                    placeholder="Read-only service account"
                  />
                </label>
                <label className="block space-y-1.5 text-xs">
                  <span className="inline-flex items-center gap-1 font-medium">
                    <KeyRound className="h-3 w-3" />
                    {engine === "manager"
                      ? "Manager password"
                      : "Indexer password"}
                  </span>
                  <Input
                    type="password"
                    autoComplete="new-password"
                    value={draft[`${engine}_password`]}
                    onChange={(event) =>
                      update(`${engine}_password`, event.target.value)
                    }
                    placeholder={
                      query.data?.[`${engine}_password_configured`]
                        ? "Saved - leave blank to keep"
                        : "Enter the service account password"
                    }
                  />
                </label>
                <p className="text-[11px] text-muted-foreground">
                  Use read-only Security engine accounts. You can leave usernames and passwords blank until SSH provisioning creates the dedicated readers.
                </p>
                <details className="border-t pt-3 text-xs">
                  <summary className="cursor-pointer font-medium">
                    SSH tunnel certificate settings
                  </summary>
                  <label className="mt-3 block space-y-1.5">
                    <span>
                      {engine === "manager"
                        ? "Manager TLS certificate hostname"
                        : "Indexer TLS certificate hostname"}
                    </span>
                    <Input
                      autoComplete="off"
                      value={draft[`${engine}_tls_server_name`]}
                      placeholder="Leave blank to use the API URL hostname"
                      onChange={(event) =>
                        update(`${engine}_tls_server_name`, event.target.value)
                      }
                    />
                  </label>
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    Use the name listed in the certificate. For Docker service endpoints, use the certificate name even if the URL hostname is the container name. Certificate verification stays on.
                  </p>
                </details>
              </fieldset>
            ))}
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <div className="space-y-3">
              <details className="rounded-lg border p-3"><summary className="cursor-pointer text-xs font-medium">Advanced source index settings</summary>
              <label className="block space-y-1.5 text-xs">
                <span className="font-medium">
                  Approved alert index pattern
                </span>
                <Input
                  value={draft.index_pattern}
                  required
                  disabled={busy}
                  onChange={(event) =>
                    update("index_pattern", event.target.value)
                  }
                />
              </label>
              <p className="text-[11px] text-muted-foreground">
                Ask the administrator for the alert index pattern assigned to
                this organization.
              </p>
              </details>
              <div className="space-y-3 rounded-lg bg-muted/40 p-4">
                <label className="flex items-start gap-2 text-xs">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={draft.dedicated}
                    disabled={busy}
                    onChange={(event) =>
                      update("dedicated", event.target.checked)
                    }
                  />
                  <span>
                    This Security engine environment is dedicated to this organization.
                  </span>
                </label>
                <label className="flex items-start gap-2 text-xs">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={draft.enabled}
                    disabled={busy}
                    onChange={(event) =>
                      update("enabled", event.target.checked)
                    }
                  />
                  <span>
                    I authorize read-only Security engine access for connection tests and
                    separately confirmed imports using the saved service accounts.
                  </span>
                </label>
                <p className="text-[11px] leading-relaxed text-muted-foreground">
                  The draft supports dedicated environments. Shared Security engine
                  installations need a separate tenant-isolation setup. These
                  settings permit read-only access. Import alerts separately
                  below, then choose Security data to review those observations.
                </p>
              </div>
            </div>
            <details className="rounded-lg border p-3">
              <summary className="cursor-pointer text-xs font-medium">
                Advanced: trusted certificates
              </summary>
              <div className="mt-3 space-y-2">
                <label className="block space-y-1.5 text-xs">
                  <span className="inline-flex items-center gap-1 font-medium">
                    <ShieldCheck className="h-3 w-3" />
                    Trusted certificates (optional PEM)
                  </span>
                  <textarea
                    rows={6}
                    disabled={busy}
                    value={draft.ca_certificate}
                    onChange={(event) =>
                      update("ca_certificate", event.target.value)
                    }
                    placeholder="Leave blank for public HTTPS certificates. Supply your private CA chain or verified SSH-exported server certificates."
                    className="w-full rounded-md border bg-background p-3 font-mono text-[11px]"
                  />
                </label>
                <label className="block text-[11px] text-muted-foreground">
                  Or choose a trusted certificate file
                  <Input
                    type="file"
                    accept=".pem,.crt,.cer"
                    disabled={busy}
                    onChange={async (event) => {
                      const file = event.target.files?.[0];
                      if (!file) return;
                      if (file.size > 65536) {
                        toast({
                          title: "Certificate too large",
                          description:
                            "Choose a PEM certificate or chain up to 64 KB.",
                          variant: "destructive",
                        });
                        return;
                      }
                      update("ca_certificate", await file.text());
                      event.target.value = "";
                    }}
                  />
                </label>
                <p className="text-[11px] text-muted-foreground">
                  Certificate verification stays enabled. Supply certificates
                  only, without private keys. Directly trusted server certificates
                  must be refreshed when the server certificates rotate.
                </p>
              </div>
            </details>
          </div>
          {query.data?.last_test_message && (
            <div
              role="status"
              className={`flex items-start gap-2 rounded-lg border p-3 text-xs ${status === "failed" ? "border-red-500/30 bg-red-500/5" : "bg-muted/20"}`}
            >
              <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p>{query.data.last_test_message}</p>
                {query.data.last_test_at && (
                  <p className="mt-1 text-muted-foreground">
                    Last tested{" "}
                    {new Date(query.data.last_test_at).toLocaleString()}
                  </p>
                )}
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3 border-t pt-4">
            <Button type="submit" disabled={busy || !dirty}>
              {save.isPending ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              ) : (
                <Save className="mr-2 h-4 w-4" />
              )}
              Save profile
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={
                busy || dirty || !query.data?.configured || !query.data.enabled
              }
              onClick={() => test.mutate()}
            >
              {test.isPending ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              ) : (
                <PlugZap className="mr-2 h-4 w-4" />
              )}
              Test connection
            </Button>
            <span className="text-xs text-muted-foreground">
              {dirty
                ? "Save your changes before testing."
                : "Test reads agent inventory and searches one alert; no response actions run."}
            </span>
          </div>
        </form>
      )}
    </ERPPanel>
  );
}
