import { useEffect, useState } from "react";
import { Link, useSearch } from "wouter";
import { ArrowLeft } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { hasPermission } from "@/lib/permissions";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import { ERPDataTable } from "@/components/erp/listing/data-table";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { ERPListingScope } from "@/components/erp/listing/listing-scope";
import { ERPFilterBar } from "@/components/erp/listing/filter-bar";
import { useRecordsListState } from "./experience";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { recordsApi, useRecords, labelClass } from "./shared";

type Settings = {
  directory_id?: string;
  client_id?: string;
  outlook_enabled: boolean;
  office_enabled: boolean;
  connected: boolean;
  operator_ready: boolean;
  redirect_uri: string;
};
type Message = {
  id: string;
  subject: string;
  from?: { emailAddress: { address: string } };
  receivedDateTime: string;
  hasAttachments: boolean;
};
type Client = {
  id: number;
  name: string;
  scopes: string[];
  is_active: boolean;
};
type OfficeReadiness = { prerequisites: { document_server: boolean; jwt_secret: boolean; erp_https: boolean; callback_https: boolean }; editing_enabled: boolean; editing_available: boolean };
type OfficePolicy = { auto_track_changes: boolean };

export default function Integrations() {
  const section = new URLSearchParams(useSearch()).get("section") || "";
  const { user, token } = useAuth();
  const manager = hasPermission(user, "SL_Records.manage_record_configuration");
  const author = hasPermission(user, "SL_Records.add_document");
  const config = useRecords<Settings>("microsoft/settings/");
  const onlyOffice = useRecords<OfficeReadiness>("onlyoffice/readiness/", manager);
  const officePolicy = useRecords<OfficePolicy>("office/settings/", manager && section === "office");
  const [autoTrackChanges, setAutoTrackChanges] = useState(true);
  useEffect(() => { if (officePolicy.data) setAutoTrackChanges(officePolicy.data.auto_track_changes); }, [officePolicy.data]);
  const clientList = useRecordsListState("clients_");
  const clients = useRecords<{ count: number; results: Client[] }>(
    `integration-clients/?${clientList.params}`,
    manager,
  );
  const [draft, setDraft] = useState({
    directory_id: "",
    client_id: "",
    outlook_enabled: false,
    office_enabled: false,
  });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [clientName, setClientName] = useState("");
  const [clientOpen, setClientOpen] = useState(false);
  const [scopes, setScopes] = useState(["read"]);
  const [secret, setSecret] = useState("");
  const [showMail, setShowMail] = useState(false);
  const [page, setPage] = useState(1);
  useEffect(() => {
    setSecret("");
    setShowMail(false);
    setPage(1);
  }, [user?.organization_id, user?.active_role_group_name]);
  const messages = useRecords<{ results: Message[]; has_more: boolean }>(
    `microsoft/messages/?page=${page}`,
    showMail && !!config.data?.connected && author,
  );
  useEffect(() => {
    if (config.data)
      setDraft({
        directory_id: config.data.directory_id || "",
        client_id: config.data.client_id || "",
        outlook_enabled: config.data.outlook_enabled,
        office_enabled: config.data.office_enabled,
      });
  }, [config.data]);
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="records-workspace space-y-4">
      <ERPWorkspacePage
        title={section === "office" ? "Office editing" : section === "microsoft" ? "Microsoft 365" : section === "onlyoffice" ? "Self-hosted Office" : section === "clients" ? "External system APIs" : "Integrations"}
        primaryAction={manager && (!section || section === "clients") ? <Button onClick={() => setClientOpen(true)}>Add integration</Button> : undefined}
        actions={
          <Button asChild variant="outline">
            <a
              href="/help/edrms-operator-guide.html"
              target="_blank"
              rel="noreferrer"
            >
              Operator guide
            </a>
          </Button>
        }
      >
        <Button asChild variant="ghost"><Link href={section ? "/records/integrations" : "/records/configuration"}><ArrowLeft className="mr-2 h-4 w-4" />{section ? "Integrations" : "Configurations"}</Link></Button>
        {error && (
          <p role="alert" className="rounded border p-3 text-destructive">
            {error}
          </p>
        )}
        {notice && (
          <p role="status" className="rounded border p-3">
            {notice}
          </p>
        )}
        {secret && (
          <div className="space-y-2 rounded border p-3">
            <p>
              Save this key in the external system's private configuration. It
              is shown only now.
            </p>
            <textarea
              readOnly
              aria-label="New integration credential"
              className="w-full break-all rounded border bg-background p-2 font-mono text-xs"
              value={secret}
            />
            <Button variant="outline" onClick={() => setSecret("")}>
              Hide saved key
            </Button>
          </div>
        )}
        {!section && <ERPPanel title="Available integrations"><ERPDataTable server toolbar={false} label="Integrations" rows={[
          ...(manager ? [{ id: "office", name: "Office editing", description: "Change tracking settings", status: "Organization policy", href: "/records/integrations?section=office" }] : []),
          { id: "microsoft", name: "Microsoft 365", description: "Outlook and Office", status: config.isLoading ? "Checking" : config.isError ? "Unavailable" : config.data?.connected ? "Account linked; test connection" : "Account not connected", href: "/records/integrations?section=microsoft" },
          ...(manager ? [{ id: "onlyoffice", name: "Self-hosted Office", description: "ONLYOFFICE document editing", status: onlyOffice.isLoading ? "Checking" : onlyOffice.isError ? "Unavailable" : onlyOffice.data?.editing_available ? "Editing enabled" : "Editing setup needed", href: "/records/integrations?section=onlyoffice" }] : []),
          ...(manager ? [{ id: "clients", name: "External system APIs", description: "Scoped document exchange keys", status: clients.isLoading ? "Checking" : clients.isError ? "Unavailable" : `${clients.data?.count || 0} active keys`, href: "/records/integrations?section=clients" }] : []),
        ]} columns={[
          { key: "name", label: "Integration", render: row => <Link className="font-medium text-primary underline" href={row.href}>{row.name}</Link> },
          { key: "description", label: "Purpose", render: row => row.description },
          { key: "status", label: "Status", render: row => row.status },
        ]} /></ERPPanel>}
        {section === "office" && manager && <ERPPanel title="Change tracking">
          <div className="space-y-4 p-4">
            {officePolicy.isLoading ? <p role="status">Loading settings…</p> : officePolicy.isError ? <p role="alert">Office settings could not be loaded.</p> : <>
              <label className="flex items-center gap-2 font-medium"><input type="checkbox" checked={autoTrackChanges} onChange={event => setAutoTrackChanges(event.target.checked)} />Automatically track Word changes</label>
              <p className="text-sm text-muted-foreground">Starts new DOCX editing sessions with Track Changes enabled.</p>
              <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
                <dt>ONLYOFFICE</dt><dd>{autoTrackChanges ? "Starts with tracking on" : "Uses document settings"}</dd>
                <dt>Microsoft 365</dt><dd>{autoTrackChanges ? "Tracking on in the Word copy" : "Uses document settings"}</dd>
                <dt>Excel and PowerPoint</dt><dd>Saved-version history</dd>
              </dl>
              <p className="text-sm text-muted-foreground">Editors can change this setting within the document. Turning it off here preserves existing document tracking.</p>
              <Button disabled={busy || !officePolicy.data || autoTrackChanges === officePolicy.data.auto_track_changes} onClick={() => void run(async () => {
                await recordsApi(token, "office/settings/", "POST", { auto_track_changes: autoTrackChanges });
                await officePolicy.refetch();
                setNotice("Office settings saved.");
              })}>Save settings</Button>
            </>}
          </div>
        </ERPPanel>}
        {section === "onlyoffice" && manager && <ERPPanel title="Self-hosted Office readiness">
          <div className="space-y-4 p-4">
            {onlyOffice.isError ? <p role="alert">Readiness could not be loaded.</p> : <ul className="space-y-2 text-sm">
              <li>Document server HTTPS origin: {onlyOffice.data?.prerequisites.document_server ? "Configured" : "Not configured"}</li>
              <li>Server signing secret: {onlyOffice.data?.prerequisites.jwt_secret ? "Configured" : "Not configured"}</li>
              <li>ERP HTTPS origin: {onlyOffice.data?.prerequisites.erp_https ? "Configured" : "Not configured"}</li>
              <li>Document server callback HTTPS origin: {onlyOffice.data?.prerequisites.callback_https ? "Configured" : "Not configured"}</li>
              <li>Office editing: {onlyOffice.data?.editing_enabled ? "Enabled" : "Disabled by server configuration"}</li>
            </ul>}
            {!onlyOffice.isLoading && !onlyOffice.isError && <p className="text-sm">{onlyOffice.data?.editing_available
              ? "DOCX, XLSX, PPTX and CSV editing enabled."
              : "Editing setup is incomplete. The operator must configure the missing prerequisites and enable Office editing on the server."}</p>}
            <p className="text-sm text-muted-foreground">A successful health check confirms only that the server responds. Opening and saving a document also requires trusted HTTPS connections between your browser, the Office server and the ERP.</p>
            <Button variant="outline" disabled={busy || !onlyOffice.data?.prerequisites.document_server} onClick={() => void run(async () => {
              const result = await recordsApi<{ reachable: boolean; detail: string }>(token, "onlyoffice/health/", "POST", {});
              setNotice(result.detail);
            })}>Test server health</Button>
          </div>
        </ERPPanel>}
        {section === "microsoft" && <ERPPanel title="Outlook and Microsoft Office">
          <div className="space-y-4 p-4">
            {config.error && (
              <p role="alert">Connection settings could not be loaded.</p>
            )}
            <p className="text-sm">
              Import selected Outlook emails with their original attachments.
              Edit DOCX, XLSX and PPTX in Microsoft 365, then save changes as a
              new EDRMS version. Microsoft account access and licences are
              required.
            </p>
            <p className="text-sm">
              Status:{" "}
              {config.data?.connected
                ? "Account connection saved; use Test OneDrive connection to verify it"
                : "Your account is not connected"}
              . Server prerequisites:{" "}
              {config.data?.operator_ready
                ? "credentials present"
                : "operator setup needed"}
              .
            </p>
            {manager && (
              <>
                <label className={labelClass}>
                  Microsoft directory (tenant) ID
                  <Input
                    value={draft.directory_id}
                    onChange={(e) =>
                      setDraft({ ...draft, directory_id: e.target.value })
                    }
                  />
                </label>
                <label className={labelClass}>
                  Application (client) ID
                  <Input
                    value={draft.client_id}
                    onChange={(e) =>
                      setDraft({ ...draft, client_id: e.target.value })
                    }
                  />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={draft.outlook_enabled}
                    onChange={(e) =>
                      setDraft({ ...draft, outlook_enabled: e.target.checked })
                    }
                  />
                  Enable Outlook import
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={draft.office_enabled}
                    onChange={(e) =>
                      setDraft({ ...draft, office_enabled: e.target.checked })
                    }
                  />
                  Enable Microsoft Office editing
                </label>
                <p className="break-all text-xs text-muted-foreground">
                  Register a Web redirect URI in Microsoft Entra:{" "}
                  {config.data?.redirect_uri}. The operator supplies the client
                  secret and encryption key on the server. Saving settings
                  requires users to reconnect.
                </p>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      await recordsApi(
                        token,
                        "microsoft/settings/",
                        "POST",
                        draft,
                      );
                      await config.refetch();
                      setNotice(
                        "Organization settings saved. Reconnect your Microsoft account.",
                      );
                    })
                  }
                >
                  Save Microsoft settings
                </Button>
              </>
            )}
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={
                  busy ||
                  !config.data?.operator_ready ||
                  !(config.data?.outlook_enabled || config.data?.office_enabled)
                }
                onClick={() =>
                  void run(async () => {
                    const result = await recordsApi<{ url: string }>(
                      token,
                      "microsoft/connect/",
                      "POST",
                      {},
                    );
                    window.location.assign(result.url);
                  })
                }
              >
                {config.data?.connected
                  ? "Reconnect Microsoft account"
                  : "Connect Microsoft account"}
              </Button>
              {config.data?.connected && (
                <Button
                  variant="outline"
                  disabled={busy || !config.data.office_enabled}
                  onClick={() => void run(async () => {
                    const result = await recordsApi<{ note: string }>(token, "microsoft/office-health/");
                    setNotice(result.note);
                  })}
                >
                  Test OneDrive connection
                </Button>
              )}
              {config.data?.connected && (
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      await recordsApi(token, "microsoft/connect/", "DELETE");
                      setShowMail(false);
                      await config.refetch();
                    })
                  }
                >
                  Disconnect my account
                </Button>
              )}
              {author &&
                config.data?.connected &&
                config.data.outlook_enabled && (
                  <Button
                    variant="outline"
                    onClick={() => setShowMail(!showMail)}
                  >
                    {showMail ? "Hide" : "Browse"} Outlook emails
                  </Button>
                )}
            </div>
            {showMail && (
              <div className="space-y-3">
                <p className="text-xs text-muted-foreground">
                  Import creates a confidential incoming draft in your branch.
                  It does not send, delete or mark the message as read.
                </p>
                {messages.isLoading && <p>Loading mailbox…</p>}
                {messages.error && <p role="alert">{messages.error.message}</p>}
                <ERPDataTable
                  server
                  toolbar={false}
                  rows={messages.data?.results || []}
                  loading={messages.isLoading}
                  bounded
                  columns={[
                    {
                      key: "subject",
                      label: "Subject",
                      render: (m: Message) => (
                        <span className="font-medium">
                          {m.subject || "(No subject)"}
                        </span>
                      ),
                    },
                    {
                      key: "from",
                      label: "From",
                      render: (m: Message) => (
                        <span className="break-all">
                          {m.from?.emailAddress.address}
                        </span>
                      ),
                    },
                    {
                      key: "received",
                      label: "Received",
                      render: (m: Message) =>
                        new Date(m.receivedDateTime).toLocaleString(),
                    },
                  ]}
                  rowActions={(m) => (
                    <Button
                      size="sm"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          const result = await recordsApi<{ id: number }>(
                            token,
                            "microsoft/messages/",
                            "POST",
                            { message_id: m.id },
                          );
                          setNotice(
                            `Imported as draft #${result.id}. Open it from the repository to complete metadata and register.`,
                          );
                        })
                      }
                    >
                      Import email
                    </Button>
                  )}
                  emptyState="No messages on this page."
                />
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => p - 1)}
                  >
                    Previous
                  </Button>
                  <span>Page {page}</span>
                  <Button
                    variant="outline"
                    disabled={!messages.data?.has_more}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            )}
          </div>
        </ERPPanel>}
        {section === "clients" && manager && (
          <ERPListingScope>
            <ERPPanel title="External system document APIs">
              <div className="space-y-3 p-4">
                <ERPFilterBar
                  searchSlot={
                    <Input
                      aria-label="Search exchange clients"
                      placeholder="Search exchange clients…"
                      value={clientList.search}
                      onChange={(e) => clientList.setSearch(e.target.value)}
                    />
                  }
                />
                <p className="text-sm text-muted-foreground">
                  Keys use your current role and document access. Use a
                  dedicated integration user for unattended systems; a role
                  change invalidates its key.
                </p>
                {clients.isError && <p role="alert">{clients.error.message}</p>}
                <ERPDataTable
                  server
                  ordering={clientList.ordering}
                  onOrdering={clientList.setOrdering}
                  preferenceKey={`records-clients:${user?.id}:${user?.organization_id}`}
                  rows={clients.data?.results || []}
                  loading={clients.isLoading}
                  bounded
                  columns={[
                    {
                      key: "name",
                      label: "External system",
                      sortKey: "name",
                      render: (c: Client) => c.name,
                    },
                    {
                      key: "scope",
                      label: "Permitted actions",
                      render: (c: Client) => c.scopes.join(", "),
                    },
                  ]}
                  rowActions={(c) => (
                    <Button
                      variant="ghost"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await recordsApi(
                            token,
                            `integration-clients/${c.id}/`,
                            "DELETE",
                          );
                          await clients.refetch();
                        })
                      }
                    >
                      Revoke key
                    </Button>
                  )}
                  emptyState="No active exchange keys."
                />
                <ListingPagination
                  page={clientList.page}
                  pageSize={clientList.pageSize}
                  totalCount={clients.data?.count || 0}
                  onPage={clientList.setPage}
                  onPageSize={clientList.setPageSize}
                  wrap
                />
              </div>
            </ERPPanel>
          </ERPListingScope>
        )}
        {manager && <Dialog open={clientOpen} onOpenChange={setClientOpen}>
                <DialogContent><DialogHeader><DialogTitle>Add integration</DialogTitle></DialogHeader>
                <label className={labelClass}>
                  External system name
                  <Input
                    value={clientName}
                    onChange={(e) => setClientName(e.target.value)}
                  />
                </label>
                <div className="flex flex-wrap gap-4">
                  {["read", "capture", "archive", "link"].map((scope) => (
                    <label
                      className="flex items-center gap-2 text-sm"
                      key={scope}
                    >
                      <input
                        type="checkbox"
                        checked={scopes.includes(scope)}
                        onChange={(e) =>
                          setScopes((old) =>
                            e.target.checked
                              ? [...old, scope]
                              : old.filter((s) => s !== scope),
                          )
                        }
                      />
                      {scope}
                    </label>
                  ))}
                </div>
                <Button
                  disabled={busy || !clientName.trim() || !scopes.length}
                  onClick={() =>
                    void run(async () => {
                      const result = await recordsApi<{ api_key: string }>(
                        token,
                        "integration-clients/",
                        "POST",
                        { name: clientName, scopes },
                      );
                      setSecret(result.api_key);
                      setClientName("");
                      setClientOpen(false);
                      await clients.refetch();
                    })
                  }
                >
                  Issue scoped API key
                </Button>
                </DialogContent></Dialog>}
      </ERPWorkspacePage>
    </div>
  );
}
