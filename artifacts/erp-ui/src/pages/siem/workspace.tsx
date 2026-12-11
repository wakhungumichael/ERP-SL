import {
  CompactWorkspaceToolbar,
  WorkspaceIconButton,
  WorkspaceTableTools,
  WorkspaceToolSeparator,
} from "@/components/erp/workspace/compact-workspace";
import { ERPWorkspacePage } from "@/components/erp/workspace/workspace-page";
import { ERPPanel } from "@/components/erp/workspace/workspace-ui";
import { ERPListingScope } from "@/components/erp/listing/listing-scope";
import {
  ERPDataTable,
  type ERPTableColumn,
} from "@/components/erp/listing/data-table";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { downloadDocumentPdf } from "@/lib/document-download";
import { FileText, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import WazuhConnectionPanel from "./wazuh-connection";
import WazuhImportPanel from "./wazuh-import";
import SiemAnalysisPanel from "./analysis";
import ScaWorkspace from "./sca-snapshots";
import SiemReporting from "./reporting";
import SiemGovernance from "./governance";
import { TrainingAssessments } from "./operations";
import { VulnerabilityCollectionPanel, VulnerabilityRemediation } from "./vulnerability-management";
import { WazuhInventoryPanel, WazuhGroupsPanel } from "./wazuh-inventory";
import AgentManagement from "./agent-management";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Download,
  FlaskConical,
  Loader2,
  Monitor,
  Pause,
  Play,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  Siren,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useAuth } from "@/context/use-auth";
import { useWorkspace, useWorkspaceTab } from "@/context/workspace-context";
import { apiErrorFromResponse } from "@/lib/api-errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useToast } from "@/hooks/use-toast";

type Note = {
  id: string;
  created_at: string;
  author_name: string;
  text: string;
  from_status: string;
  to_status: string;
};
type Row = {
  id: string;
  is_synthetic?: boolean;
  hostname?: string;
  timestamp?: string;
  created_at?: string;
  updated_at?: string;
  severity?: string;
  description?: string;
  category?: string;
  username?: string;
  source_ip?: string;
  technique?: string;
  title?: string;
  name?: string;
  code?: string;
  rule_code?: string;
  status?: string;
  explanation?: string;
  evidence_count?: number;
  incident_id?: string | null;
  events?: Row[];
  notes?: Note[];
  agent_id?: string;
  operating_system?: string;
  ip_address?: string;
  department?: string;
  last_seen?: string;
  last_keep_alive?: string;
  inventory_synced_at?: string;
  groups?: string[];
  agent_version?: string;
  cluster_node?: string;
  reference?: string;
  software?: string;
  package_version?: string;
  cvss_score?: number | null;
  remediation_status?: string;
  assigned_to_name?: string;
  due_date?: string | null;
  recommendation?: string;
  threshold?: number;
  window_minutes?: number;
  enabled?: boolean;
  raw?: Record<string, unknown>;
};
type Listing = {
  count: number;
  next: string | null;
  previous: string | null;
  results: Row[];
};
type Dashboard = {
  tenant: { name: string; code: string };
  refreshed_at: string;
  inventory_synced_at?: string | null;
  vulnerabilities_synced_at?: string | null;
  metrics: Record<string, number>;
  definitions: Record<string, string>;
  severity: { severity: string; count: number }[];
  trend: { hour: string; count: number }[];
  categories: { category: string; count: number }[];
  departments: { endpoint__department: string; count: number }[];
  recent_events: Row[];
  recent_alerts: Row[];
};
type ModuleStatus = {
  modules: { name: string; status: string; detail: string }[];
};
const MODULE_WORKSPACES: Record<string, string> = {"File integrity monitoring": "fim", "SCA assessment alerts": "sca", "Complete SCA policy snapshots": "compliance", "MITRE ATT&CK coverage": "mitre", "Vulnerability management": "vulnerabilities", "Governance and scheduled reports": "reports", "Local behavior review": "hunting", "Threat intelligence": "intelligence", "Response playbooks": "response", "Notifications": "notifications", "Agent deployment": "deployment"};
const NAV = [
  ["overview", "Executive overview"],
  ["soc", "SOC dashboard"],
  ["events", "Events"],
  ["alerts", "Alerts"],
  ["incidents", "Incidents"],
  ["endpoints", "Endpoints"],
  ["groups", "Endpoint groups"],
  ["fim", "File integrity"],
  ["sca", "Configuration assessment"],
  ["mitre", "MITRE coverage"],
  ["vulnerabilities", "Vulnerabilities"],
  ["reports", "Reporting centre"],
  ["governance", "Control assurance"],
  ["rules", "Detections"],
  ["training", "Training lab"],
  ["integrations", "Integrations & roadmap"],
] as const;
type SiemView = (typeof NAV)[number][0];
const SIEM_MENU_ICONS: Record<string, typeof Activity> = {
  soc: Shield,
  events: Activity,
  alerts: ShieldAlert,
  incidents: Siren,
  endpoints: Monitor,
  groups: Monitor,
  fim: FileText,
  sca: CheckCircle2,
  mitre: Activity,
  vulnerabilities: ShieldAlert,
  reports: FileText,
  governance: CheckCircle2,
  rules: CheckCircle2,
  training: FlaskConical,
  integrations: RefreshCw,
};
const SIEM_MENU_DESCRIPTIONS: Record<string, string> = {
  soc: "Monitor operational priorities and detection activity.",
  events: "Review and search security event records.",
  alerts: "Triage detections and review supporting evidence.",
  incidents: "Track investigation, containment, and recovery.",
  endpoints: "Review endpoints observed by security monitoring.",
  groups: "Review Security engine endpoint group memberships and agent counts.",
  fim: "Investigate file changes and compare reported evidence.",
  sca: "Review configuration assessment alerts and remediation guidance.",
  mitre: "Explore reported techniques, tactics and source observations.",
  vulnerabilities: "Review current findings and remediation status.",
  reports: "Prepare management briefings, preserve report snapshots and schedule reviews.",
  governance: "Document control ownership, evidence and review decisions.",
  rules: "Review imported detections and ERP alert settings; changes here do not deploy Security engine rules.",
  training: "Practice investigations with safe training scenarios.",
  integrations: "Configure Security engine connections, imports, and roadmap.",
};
const STATES = [
  "new",
  "triage",
  "under_investigation",
  "containment",
  "eradication",
  "recovery",
  "resolved",
  "closed",
];
const selectClass =
  "h-9 rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const label = (value?: string) => (value ? value.replaceAll("_", " ") : "—");
const date = (value?: string) =>
  value ? new Date(value).toLocaleString() : "—";
const SEVERITY_STYLE: Record<string, string> = {
  critical: "border-red-500/30 bg-red-500/15 text-red-700 dark:text-red-300",
  high: "border-orange-500/30 bg-orange-500/15 text-orange-700 dark:text-orange-300",
  medium:
    "border-amber-500/30 bg-amber-500/15 text-amber-700 dark:text-amber-300",
  low: "border-blue-500/30 bg-blue-500/15 text-blue-700 dark:text-blue-300",
  informational: "border-slate-500/20 bg-slate-500/10 text-muted-foreground",
};
function Severity({ value }: { value?: string }) {
  return (
    <span
      className={`inline-flex rounded border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${SEVERITY_STYLE[value ?? ""] ?? SEVERITY_STYLE.informational}`}
    >
      {label(value)}
    </span>
  );
}
function Empty({
  text = "No records match the selected filters. Adjust the filters or check the data source configuration in Integrations.",
}: {
  text?: string;
}) {
  return (
    <div className="flex flex-col items-center gap-3 p-12 text-center text-sm text-muted-foreground">
      <Shield className="h-9 w-9 opacity-30" />
      <p>{text}</p>
    </div>
  );
}
function Panel({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return <ERPPanel title={title} actions={action}>{children}</ERPPanel>;
}
function SiemActionLink({
  to,
  className,
  children,
  title,
}: {
  to: string;
  className: string;
  children: ReactNode;
  title?: string;
}) {
  const workspace = useWorkspace();
  return (
    <button
      type="button"
      title={title}
      className={className}
      onClick={() => workspace?.open(to)}
    >
      {children}
    </button>
  );
}
function Bars({
  rows,
  onClick,
}: {
  rows: { name: string; count: number }[];
  onClick?: (name: string) => void;
}) {
  const max = Math.max(1, ...rows.map((row) => row.count));
  return (
    <div className="space-y-4 p-5">
      {rows.length ? (
        rows.map((row) => (
          <button
            disabled={!onClick}
            onClick={() => onClick?.(row.name)}
            className="block w-full text-left disabled:opacity-100"
            key={row.name}
          >
            <div className="mb-1.5 flex justify-between gap-4 text-xs">
              <span className="capitalize">{label(row.name)}</span>
              <span className="font-mono tabular-nums">
                {row.count.toLocaleString()}
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-blue-500"
                style={{ width: `${(row.count / max) * 100}%` }}
              />
            </div>
          </button>
        ))
      ) : (
        <Empty text="No events in the selected period." />
      )}
    </div>
  );
}

function SiemContent({ view = "overview", pageTitle }: { view?: SiemView; pageTitle?: string }) {
  const { token, user, role } = useAuth();
  const can = (permission: string) =>
    role === "superadmin" ||
    role === "tenant_admin" ||
    (Array.isArray(user?.permissions) &&
      user.permissions.includes(`SL_SIEM.${permission}`));
  const canGenerate = role === "superadmin" || role === "tenant_admin";
  const workspaceTab = useWorkspaceTab();
  const workspace = useWorkspace();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [hours, setHours] = useState("24");
  const [source, setSource] = useState<"wazuh" | "simulation">("wazuh");
  const [severity, setSeverity] = useState("");
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [eventStart, setEventStart] = useState("");
  const [eventEnd, setEventEnd] = useState("");
  const [eventCategory, setEventCategory] = useState("");
  const [agentId, setAgentId] = useState("");
  const [eventUsername, setEventUsername] = useState("");
  const [eventSourceIp, setEventSourceIp] = useState("");
  const [mitreTechnique, setMitreTechnique] = useState("");
  const [department, setDepartment] = useState("");
  const [operatingSystem, setOperatingSystem] = useState("");
  const [ipAddress, setIpAddress] = useState("");
  const [findingReference, setFindingReference] = useState("");
  const [software, setSoftware] = useState("");
  const [ruleCode, setRuleCode] = useState("");
  const [ruleEnabled, setRuleEnabled] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [status, setStatus] = useState("");
  const [endpointGroup, setEndpointGroup] = useState("");
  const [orderings, setOrderings] = useState<Record<string, string>>({});
  const ordering =
    orderings[view] ??
    (view === "events" || view === "overview" || view === "soc"
      ? "-timestamp"
      : view === "endpoints"
        ? "hostname"
        : "-created_at");
  const onOrdering = (value: string) => {
    setOrderings((previous) => ({ ...previous, [view]: value }));
    setPage(1);
  };
  const [exporting, setExporting] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(true);
  const [selected, setSelected] = useState<Row | null>(null);
  const [note, setNote] = useState("");
  const [incidentStatus, setIncidentStatus] = useState("");
  const [scenario, setScenario] = useState("weekday");
  const scope = [
    token,
    user?.organization_id,
    user?.active_membership_id,
    user?.active_role_group_name,
  ];
  const active = Boolean(token && (!workspaceTab || workspaceTab.active));
  const isDashboard = view === "overview" || view === "soc";
  const isAnalysis = view === "fim" || view === "sca" || view === "mitre";
  const isListing = [
    "events",
    "alerts",
    "incidents",
    "endpoints",
    "vulnerabilities",
    "rules",
  ].includes(view);
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);
  useEffect(() => {
    setPage(1);
    setSelected(null);
    setNote("");
    setStatus("");
    setEndpointGroup("");
    setSearch("");
    setSeverity("");
  }, [view, source, user?.organization_id, user?.active_membership_id]);
  const filters = new URLSearchParams({
    source,
    hours,
    severity,
    search: debouncedSearch,
    status,
    group: view === "endpoints" ? endpointGroup : "",
    ordering,
  });
  if (isListing || isDashboard) {
    const isoDateTime = (value: string) =>
      value && Number.isFinite(new Date(value).getTime())
        ? new Date(value).toISOString()
        : "";
    const advancedFilters: Record<string, string> = {
      start: isoDateTime(eventStart),
      end: isoDateTime(eventEnd),
      category: eventCategory.trim(),
      agent_id: agentId.trim(),
      username: eventUsername.trim(),
      source_ip: eventSourceIp.trim(),
      technique: mitreTechnique.trim(),
      department: department.trim(),
      operating_system: operatingSystem.trim(),
      ip_address: ipAddress.trim(),
      reference: findingReference.trim(),
      software: software.trim(),
      rule_code: ruleCode.trim(),
      enabled: ruleEnabled,
    };
    Object.entries(advancedFilters).forEach(([key, value]) => {
      if (value) filters.set(key, value);
    });
  }
  const request = async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(`/api/siem/${path}${path.includes("?") ? "&" : "?"}source=${source}`, {
      ...init,
      headers: {
        Authorization: `Token ${token}`,
        "Content-Type": "application/json",
        ...init?.headers,
      },
    });
    if (!response.ok) throw await apiErrorFromResponse(response);
    return response.json() as Promise<T>;
  };
  const dashboard = useQuery({
    queryKey: ["siem", "dashboard", ...scope, filters.toString()],
    enabled: active && isDashboard,
    queryFn: ({ signal }) =>
      request<Dashboard>(`dashboard/?${filters}`, { signal }),
    refetchInterval: active && refresh ? (source === "wazuh" ? 10_000 : 30_000) : false,
  });
  const listing = useQuery({
    queryKey: ["siem", view, ...scope, filters.toString(), page, pageSize],
    enabled: active && isListing,
    queryFn: ({ signal }) =>
      request<Listing>(
        `${view}/?${filters}&page=${page}&page_size=${pageSize}`,
        { signal },
      ),
    refetchInterval:
      active && refresh && ["alerts", "events", "vulnerabilities"].includes(view) ? (source === "wazuh" ? 10_000 : 30_000) : false,
  });
  const moduleStatus = useQuery({
    queryKey: ["siem", "status", ...scope],
    enabled: active && ["integrations", "training"].includes(view),
    queryFn: ({ signal }) => request<ModuleStatus>("status/", { signal }),
  });
  const detail = useQuery({
    queryKey: ["siem", "detail", ...scope, view, selected?.id],
    enabled: active && Boolean(selected) && ["alerts", "events"].includes(view),
    queryFn: ({ signal }) =>
      request<Row>(`${view}/${selected?.id}/`, { signal }),
  });
  const mutate = useMutation({
    mutationFn: ({
      path,
      body,
      method = "POST",
    }: {
      path: string;
      body: Record<string, unknown>;
      method?: string;
    }) =>
      request<Record<string, unknown>>(path, {
        method,
        body: JSON.stringify(body),
      }),
    onSuccess: async (_, variables) => {
      await queryClient.invalidateQueries({ queryKey: ["siem"] });
      setSelected(null);
      setNote("");
      toast({
        title:
          variables.path === "simulation/"
            ? "Synthetic scenario generated"
            : "Security workspace updated",
        description: "Changes were saved to the active organization.",
      });
    },
    onError: (error: Error) =>
      toast({
        title: "Action could not be completed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const generate = (training = false) => {
    setSource("simulation");
    mutate.mutate({
      path: "simulation/",
      body: {
        count: training ? 8 : 240,
        scenario: training ? "brute_force" : scenario,
      },
    });
  };
  const exportReport = async (format: "csv" | "pdf") => {
    setExporting(format);
    try {
      const dataset = isListing ? view : "events";
      const params = new URLSearchParams(filters);
      params.set("dataset", dataset);
      params.set("download", format);
      params.set("search", search.trim());
      const response = await fetch(`/api/siem/events/export/?${params}`, {
        headers: { Authorization: `Token ${token}` },
      });
      if (!response.ok) throw await apiErrorFromResponse(response);
      const filename = `sl-siem-${source === "simulation" ? "simulation" : "security"}-${dataset}.${format}`;
      if (format === "pdf")
        return await downloadDocumentPdf(response, filename);
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      toast({
        title: "Report export failed",
        description: (error as Error).message,
        variant: "destructive",
      });
    } finally {
      setExporting(null);
    }
  };
  const data = dashboard.data;
  const error = isDashboard
    ? dashboard.error
    : isListing
      ? listing.error
      : isAnalysis ? null : moduleStatus.error;
  const loading = isDashboard
    ? dashboard.isLoading
    : isListing
      ? listing.isLoading
      : isAnalysis ? false : moduleStatus.isLoading;
  const current = detail.data ?? selected;
  const open = (row: Row) => {
    setSelected(row);
    setNote("");
    setIncidentStatus(row.status ?? "new");
  };
  const title =
    pageTitle ?? NAV.find((item) => item[0] === view)?.[1] ?? "Security workspace";
  const Metric = ({
    metric,
    name,
    target,
    icon: Icon,
    tone = "text-blue-500",
  }: {
    metric: string;
    name: string;
    target: string;
    icon: typeof Shield;
    tone?: string;
  }) => (
    <SiemActionLink
      to={`/siem/${target}`}
      className="group rounded-xl border bg-card p-4 transition hover:border-blue-500/50 hover:shadow-sm"
      title={data?.definitions[metric] ?? name}
    >
      <div className="flex justify-between gap-3">
        <span className="text-xs text-muted-foreground">{name}</span>
        <Icon className={`h-4 w-4 ${tone}`} />
      </div>
      <div className="mt-3 flex items-end justify-between">
        <span className="text-3xl font-semibold tracking-tight tabular-nums">
          {source === "wazuh" && ((metric === "critical_findings" && !data?.vulnerabilities_synced_at) || (!data?.inventory_synced_at && ["active_endpoints", "disconnected_endpoints"].includes(metric)))
            ? <span className="text-base">Not collected</span>
            : data?.metrics[metric]?.toLocaleString() ?? "—"}
        </span>
        <ArrowUpRight className="h-4 w-4 text-muted-foreground transition group-hover:text-blue-500" />
      </div>
    </SiemActionLink>
  );

  return (
    <div className="siem-workspace">
    <ERPWorkspacePage
      title={title}
      description={`SL SIEM · ${data?.tenant.name ?? String(user?.organization_name ?? "Active organization")} · workspace ${user?.organization_id ?? ""}`}
    >
      {!["integrations", "training"].includes(view) && <CompactWorkspaceToolbar
        label="SIEM search and report controls"
        actions={
          <WorkspaceTableTools
            columns={isListing}
            onRefresh={() =>
              queryClient.invalidateQueries({ queryKey: ["siem"] })
            }
          />
        }
      >
        <select aria-label="Security data source" className={selectClass} value={source}
          onChange={(event) => setSource(event.target.value as "wazuh" | "simulation")}>
          <option value="wazuh">Security data</option><option value="simulation">Simulation</option>
        </select>
        {view === "endpoints" && <Input className="max-w-xs" aria-label="Filter endpoint group" placeholder="Exact Security engine group name…" value={endpointGroup} onChange={event => { setEndpointGroup(event.target.value); setPage(1); }} />}
        {(isDashboard || isListing) && (
          <>
            <WorkspaceIconButton
              label="Download PDF report"
              disabled={Boolean(exporting) || Boolean(error)}
              onClick={() => exportReport("pdf")}
            >
              <FileText />
            </WorkspaceIconButton>
            <WorkspaceIconButton
              label="Export CSV"
              disabled={Boolean(exporting) || Boolean(error)}
              onClick={() => exportReport("csv")}
            >
              <Download />
            </WorkspaceIconButton>
            <WorkspaceToolSeparator />
            <div className="compact-workspace-search">
              <Input
                aria-label="Search security records"
                placeholder="Search host, user, description or reference..."
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            {(isDashboard || view === "events") && (
              <select
                aria-label="Event time range"
                className={selectClass}
                value={hours}
                onChange={(event) => {
                  setHours(event.target.value);
                  setPage(1);
                }}
              >
                <option value="24">Last 24 hours</option>
                <option value="168">Last 7 days</option>
                <option value="720">Last 30 days</option>
              </select>
            )}
            {view !== "endpoints" && (
              <select
                aria-label="Security severity"
                className={selectClass}
                value={severity}
                onChange={(event) => {
                  setSeverity(event.target.value);
                  setPage(1);
                }}
              >
                <option value="">All severities</option>
                {Object.keys(SEVERITY_STYLE).map((value) => (
                  <option key={value} value={value}>
                    {label(value)}
                  </option>
                ))}
              </select>
            )}
            {["endpoints", "alerts", "incidents", "vulnerabilities"].includes(
              view,
            ) && (
              <select
                aria-label="Record status"
                className={selectClass}
                value={status}
                onChange={(event) => {
                  setStatus(event.target.value);
                  setPage(1);
                }}
              >
                <option value="">All statuses</option>
                {(view === "endpoints"
                  ? ["active", "disconnected", "pending", "never_connected", "unknown"]
                  : view === "alerts"
                    ? ["new", "investigating", "escalated", "dismissed"]
                    : view === "incidents"
                      ? STATES
                      : ["open", "resolved"]
                ).map((value) => (
                  <option key={value} value={value}>
                    {label(value)}
                  </option>
                ))}
              </select>
            )}
            {(search || severity || status || eventStart || eventEnd || eventCategory ||
              agentId || eventUsername || eventSourceIp || mitreTechnique || department ||
              operatingSystem || ipAddress || findingReference || software || ruleCode || ruleEnabled) && (
              <WorkspaceIconButton
                label="Clear SIEM filters"
                onClick={() => {
                  setSearch("");
                  setSeverity("");
                  setStatus("");
                  setEventStart("");
                  setEventEnd("");
                  setEventCategory("");
                  setAgentId("");
                  setEventUsername("");
                  setEventSourceIp("");
                  setMitreTechnique("");
                  setDepartment("");
                  setOperatingSystem("");
                  setIpAddress("");
                  setFindingReference("");
                  setSoftware("");
                  setRuleCode("");
                  setRuleEnabled("");
                  setPage(1);
                }}
              >
                <X />
              </WorkspaceIconButton>
            )}
            {(isDashboard || view === "events") && (
              <WorkspaceIconButton
                label={
                  refresh
                    ? "Pause automatic refresh"
                    : "Resume automatic refresh"
                }
                onClick={() => setRefresh(!refresh)}
              >
                {refresh ? <Pause /> : <Play />}
              </WorkspaceIconButton>
            )}
            {exporting && (
              <span
                role="status"
                className="inline-flex items-center gap-2 text-xs text-muted-foreground"
              >
                <Loader2 className="h-3 w-3 animate-spin" />
                Preparing {exporting.toUpperCase()}...
              </span>
            )}
          </>
        )}
      </CompactWorkspaceToolbar>}
      {["endpoints", "groups", "integrations"].includes(view) && <WazuhInventoryPanel source={source} />}
      {view === "vulnerabilities" && source === "wazuh" && <VulnerabilityCollectionPanel />}
      {view === "groups" && <WazuhGroupsPanel source={source} />}
      {(view === "groups" || view === "endpoints") && <AgentManagement source={source} mode={view} />}
      {(isListing || isDashboard) && (
        <details className="rounded-lg border bg-card px-3 py-2">
          <summary className="cursor-pointer text-xs font-medium">
            Advanced filters
          </summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="space-y-1 text-xs">
              <span className="block">From</span>
              <Input
                aria-label="Event start time"
                type="datetime-local"
                value={eventStart}
                onChange={(event) => {
                  setEventStart(event.target.value);
                  setPage(1);
                }}
              />
            </label>
            <label className="space-y-1 text-xs">
              <span className="block">To</span>
              <Input
                aria-label="Event end time"
                type="datetime-local"
                value={eventEnd}
                onChange={(event) => {
                  setEventEnd(event.target.value);
                  setPage(1);
                }}
              />
            </label>
            {["events", "alerts", "incidents", "rules", "overview", "soc"].includes(view) && (
              <label className="space-y-1 text-xs">
                <span className="block">Category</span>
                <Input
                  aria-label="Detection category filter"
                  placeholder="Category"
                  value={eventCategory}
                  onChange={(event) => {
                    setEventCategory(event.target.value);
                    setPage(1);
                  }}
                />
              </label>
            )}
            {["events", "alerts", "incidents", "endpoints", "vulnerabilities", "overview", "soc"].includes(view) && (
              <label className="space-y-1 text-xs">
                <span className="block">Agent ID</span>
                <Input
                  aria-label="Agent ID filter"
                  placeholder="Agent ID"
                  value={agentId}
                  onChange={(event) => {
                    setAgentId(event.target.value);
                    setPage(1);
                  }}
                />
              </label>
            )}
            {["events", "alerts", "incidents", "overview", "soc"].includes(view) && (
              <label className="space-y-1 text-xs">
              <span className="block">Username</span>
              <Input
                aria-label="Event username filter"
                placeholder="Username"
                value={eventUsername}
                onChange={(event) => {
                  setEventUsername(event.target.value);
                  setPage(1);
                }}
              />
              </label>
            )}
            {["events", "alerts", "incidents", "overview", "soc"].includes(view) && (
              <label className="space-y-1 text-xs">
              <span className="block">Source IP</span>
              <Input
                aria-label="Event source IP filter"
                placeholder="IPv4 or IPv6"
                value={eventSourceIp}
                onChange={(event) => {
                  setEventSourceIp(event.target.value);
                  setPage(1);
                }}
              />
              </label>
            )}
            {["events", "alerts", "incidents", "rules", "overview", "soc"].includes(view) && (
              <label className="space-y-1 text-xs">
              <span className="block">MITRE technique</span>
              <Input
                aria-label="MITRE technique filter"
                placeholder="e.g. T1110"
                value={mitreTechnique}
                onChange={(event) => {
                  setMitreTechnique(event.target.value);
                  setPage(1);
                }}
              />
              </label>
            )}
            {["endpoints", "alerts", "incidents", "vulnerabilities"].includes(view) && (
              <>
                <label className="space-y-1 text-xs">
                  <span className="block">Department</span>
                  <Input aria-label="Department filter" value={department} onChange={(event) => setDepartment(event.target.value)} />
                </label>
                <label className="space-y-1 text-xs">
                  <span className="block">Operating system</span>
                  <Input aria-label="Operating system filter" value={operatingSystem} onChange={(event) => setOperatingSystem(event.target.value)} />
                </label>
                <label className="space-y-1 text-xs">
                  <span className="block">Endpoint IP address</span>
                  <Input aria-label="Endpoint IP filter" value={ipAddress} onChange={(event) => setIpAddress(event.target.value)} />
                </label>
              </>
            )}
            {["alerts", "incidents", "rules"].includes(view) && (
              <label className="space-y-1 text-xs">
                <span className="block">Detection rule code</span>
                <Input aria-label="Detection rule code filter" value={ruleCode} onChange={(event) => setRuleCode(event.target.value)} />
              </label>
            )}
            {view === "vulnerabilities" && (
              <>
                <label className="space-y-1 text-xs">
                  <span className="block">Finding reference</span>
                  <Input aria-label="Finding reference filter" value={findingReference} onChange={(event) => setFindingReference(event.target.value)} />
                </label>
                <label className="space-y-1 text-xs">
                  <span className="block">Software</span>
                  <Input aria-label="Software filter" value={software} onChange={(event) => setSoftware(event.target.value)} />
                </label>
              </>
            )}
            {view === "rules" && (
              <label className="space-y-1 text-xs">
                <span className="block">Rule status</span>
                <select aria-label="Rule enabled filter" className={selectClass} value={ruleEnabled} onChange={(event) => setRuleEnabled(event.target.value)}>
                  <option value="">All rules</option>
                  <option value="true">Enabled</option>
                  <option value="false">Disabled</option>
                </select>
              </label>
            )}
          </div>
        </details>
      )}
      {view === "overview" && (
        <section aria-label="SIEM modules" className="space-y-3">
          <h2 className="text-sm font-semibold">SIEM modules</h2>
          <nav className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {NAV.filter(([target]) => target !== "overview").map(
              ([target, name]) => {
                const Icon = SIEM_MENU_ICONS[target];
                return (
                  <button
                    key={target}
                    type="button"
                    onClick={() => workspace?.open(`/siem/${target}`)}
                    className="group flex min-h-24 items-start gap-3 rounded-xl border bg-card p-4 transition hover:border-blue-500/50 hover:bg-muted/30 hover:shadow-sm"
                  >
                    <span className="rounded-lg bg-blue-500/10 p-2 text-blue-600 dark:text-blue-400">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2 text-sm font-medium">
                        {name}
                        <ArrowUpRight className="h-4 w-4 shrink-0 text-muted-foreground transition group-hover:text-blue-500" />
                      </span>
                      <span className="mt-1 block text-xs leading-relaxed text-muted-foreground">
                        {SIEM_MENU_DESCRIPTIONS[target]}
                      </span>
                    </span>
                  </button>
                );
              },
            )}
          </nav>
        </section>
      )}
      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/30 bg-red-500/10 p-4 text-sm"
        >
          <p className="font-semibold">
            Unable to load this security workspace
          </p>
          <p className="mt-1">{error.message}</p>
          <p className="mt-2 text-xs text-muted-foreground">
            Use an organization with SIEM enabled and an authorized role.
            Administrators also need an explicit organization membership.
          </p>
          <Button
            className="mt-3"
            size="sm"
            variant="outline"
            onClick={() =>
              queryClient.invalidateQueries({ queryKey: ["siem"] })
            }
          >
            Try again
          </Button>
        </div>
      )}
      {loading && (
        <div className="flex items-center gap-3 p-10 text-sm text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" />
          Loading organization security data…
        </div>
      )}
      {!error && !loading && isDashboard && data && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Metric
              metric="events"
              name="Security events · selected period"
              target="events"
              icon={Activity}
            />
            <Metric
              metric="open_alerts"
              name="Open alerts · all time"
              target="alerts"
              icon={ShieldAlert}
              tone="text-orange-500"
            />
            <Metric
              metric="open_incidents"
              name="Open incidents · all time"
              target="incidents"
              icon={Siren}
              tone="text-red-500"
            />
            <Metric
              metric="critical_findings"
              name="Critical findings · current"
              target="vulnerabilities"
              icon={Shield}
              tone="text-red-500"
            />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <Panel
                title="Security event activity"
                action={
                  <SiemActionLink to="/siem/events" className="text-xs text-blue-500">
                    Explore events ↗
                  </SiemActionLink>
                }
              >
                {data.trend.length ? (
                  <div className="h-64 p-4">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart
                        data={data.trend.map((row) => ({
                          ...row,
                          time: new Date(row.hour).toLocaleString(undefined, {
                            month: "short",
                            day: "numeric",
                            hour: "2-digit",
                          }),
                        }))}
                      >
                        <defs>
                          <linearGradient
                            id="siem-blue"
                            x1="0"
                            y1="0"
                            x2="0"
                            y2="1"
                          >
                            <stop
                              offset="0%"
                              stopColor="#3b82f6"
                              stopOpacity={0.35}
                            />
                            <stop
                              offset="100%"
                              stopColor="#3b82f6"
                              stopOpacity={0.02}
                            />
                          </linearGradient>
                        </defs>
                        <CartesianGrid
                          strokeDasharray="3 3"
                          vertical={false}
                          stroke="currentColor"
                          opacity={0.08}
                        />
                        <XAxis
                          dataKey="time"
                          tick={{ fontSize: 10 }}
                          minTickGap={40}
                        />
                        <YAxis
                          allowDecimals={false}
                          tick={{ fontSize: 10 }}
                          width={30}
                        />
                        <Tooltip
                          contentStyle={{
                            background: "var(--background)",
                            borderRadius: 8,
                            fontSize: 12,
                          }}
                        />
                        <Area
                          isAnimationActive={false}
                          type="monotone"
                          dataKey="count"
                          name="Security events"
                          stroke="#3b82f6"
                          strokeWidth={2}
                          fill="url(#siem-blue)"
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <Empty />
                )}
              </Panel>
            </div>
            <Panel title="Events by severity">
              <Bars
                rows={data.severity.map((row) => ({
                  name: row.severity,
                  count: row.count,
                }))}
                onClick={(name) => setSeverity(name)}
              />
            </Panel>
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Panel title="Endpoint connectivity">
              {source === "wazuh" && !data.inventory_synced_at ? <div className="space-y-3 p-5">
                <p className="text-sm font-medium">Connectivity not collected</p>
                <p className="text-xs leading-relaxed text-muted-foreground">{data.metrics.endpoints} endpoints have been observed in security alerts. Agent online status, operating system inventory and monitoring coverage require a separate inventory feed.</p>
                <SiemActionLink to="/siem/endpoints" className="inline-flex text-xs font-medium text-blue-500">Review observed endpoints</SiemActionLink>
              </div> : <div className="p-5">
                <div className="flex items-center gap-3">
                  <div className="rounded-xl bg-blue-500/10 p-3">
                    <Monitor className="h-7 w-7 text-blue-500" />
                  </div>
                  <div>
                    <span className="text-3xl font-semibold">
                      {data.metrics.active_endpoints}
                      <span className="text-lg text-muted-foreground">
                        {" "}
                        / {data.metrics.endpoints}
                      </span>
                    </span>
                    <p className="text-xs text-muted-foreground">
                      {source === "simulation" ? "Active synthetic endpoints" : `Active agents · inventory read ${date(data.inventory_synced_at ?? undefined)}`}
                    </p>
                  </div>
                </div>
                <div className="mt-5 h-2 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-emerald-500"
                    style={{
                      width: `${data.metrics.endpoints ? (data.metrics.active_endpoints / data.metrics.endpoints) * 100 : 0}%`,
                    }}
                  />
                </div>
                <div className="mt-3 flex justify-between text-xs">
                  <span className="text-emerald-600 dark:text-emerald-400">
                    {data.metrics.active_endpoints} active
                  </span>
                  <span className="text-muted-foreground">
                    {data.metrics.disconnected_endpoints} disconnected
                  </span>
                </div>
                <p className="mt-4 text-xs text-muted-foreground">
                  Current inventory snapshot. Expected asset population is not
                  configured; monitoring coverage is not calculated.
                </p>
                <SiemActionLink
                  to="/siem/endpoints"
                  className="mt-4 inline-flex text-xs font-medium text-blue-500"
                >
                  Review endpoint inventory ↗
                </SiemActionLink>
              </div>}
            </Panel>
            <Panel
              title={
                view === "soc" ? "Detection categories" : "Events by department"
              }
            >
              <Bars
                rows={
                  view === "soc"
                    ? data.categories.map((row) => ({
                        name: row.category,
                        count: row.count,
                      }))
                    : data.departments.map((row) => ({
                        name: row.endpoint__department,
                        count: row.count,
                      }))
                }
              />
            </Panel>
            <Panel
              title="Investigation queue"
              action={
                <SiemActionLink to="/siem/alerts" className="text-xs text-blue-500">
                  All alerts ↗
                </SiemActionLink>
              }
            >
              <div className="divide-y">
                {data.recent_alerts.length ? (
                  data.recent_alerts.map((row) => (
                    <SiemActionLink
                      to="/siem/alerts"
                      key={row.id}
                      className="block p-4 hover:bg-muted/40"
                    >
                      <div className="mb-2 flex justify-between gap-2">
                        <Severity value={row.severity} />
                        <span className="text-[10px] uppercase text-muted-foreground">
                          {row.status}
                        </span>
                      </div>
                      <p className="text-xs font-medium">{row.title}</p>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {row.hostname} · {row.evidence_count} evidence events
                      </p>
                    </SiemActionLink>
                  ))
                ) : (
                  <Empty text="No triggered alerts yet." />
                )}
              </div>
            </Panel>
          </div>
          <Panel
            title={
              view === "soc"
                ? "Latest security event stream"
                : "Recent security observations"
            }
            action={
              <SiemActionLink to="/siem/events" className="text-xs text-blue-500">
                View all ↗
              </SiemActionLink>
            }
          >
            <EventTable rows={data.recent_events} onSelect={open} dashboard />
          </Panel>
          {source === "simulation" && <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed bg-muted/20 p-4">
            <div>
              <p className="text-sm font-medium">
                Explore a synthetic monitoring scenario
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Adds 240 stored events and evaluates enabled rules. Existing
                records are preserved.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label="Simulation scenario"
                className={selectClass}
                value={scenario}
                onChange={(e) => setScenario(e.target.value)}
              >
                <option value="weekday">Weekday monitoring</option>
                <option value="weekend">Weekend monitoring</option>
              </select>
              <Button
                size="sm"
                disabled={mutate.isPending || !canGenerate}
                onClick={() => generate()}
              >
                <FlaskConical className="mr-2 h-4 w-4" />
                Generate scenario
              </Button>
            </div>
          </div>}
        </>
      )}
      {!error && !loading && isListing && listing.data && (
        <section className="space-y-0">
          <div className="flex items-center justify-between py-2 text-xs text-muted-foreground">
            <span>{listing.data.count.toLocaleString()} matching records</span>
            <span>Filters apply to PDF and CSV</span>
          </div>
          {view === "events" ? (
            <EventTable
              rows={listing.data.results}
              onSelect={open}
              ordering={ordering}
              onOrdering={onOrdering}
              preferenceKey={`siem-events:${user?.id}:${user?.organization_id}`}
            />
          ) : (
            <RecordTable
              view={view}
              rows={listing.data.results}
              onSelect={open}
              ordering={ordering}
              onOrdering={onOrdering}
              preferenceKey={`siem-${view}:${user?.id}:${user?.organization_id}`}
              pending={mutate.isPending || !can("change_detectionrule")}
              onToggle={(row) =>
                mutate.mutate({
                  path: `rules/${row.id}/`,
                  method: "PATCH",
                  body: { enabled: !row.enabled },
                })
              }
            />
          )}
          <ListingPagination
            page={page}
            pageSize={pageSize}
            totalCount={listing.data.count}
            onPage={setPage}
            onPageSize={(value) => {
              setPageSize(value);
              setPage(1);
            }}
            wrap
          />
        </section>
      )}
      {isAnalysis && (view === "sca" ? <ScaWorkspace source={source} /> : <SiemAnalysisPanel key={view} kind={view} source={source} />)}
      {view === "reports" && <SiemReporting source={source} />}
      {view === "governance" && <SiemGovernance source={source} />}
      {view === "training" && <TrainingAssessments source={source} />}
      {view === "incidents" && <div className="mb-4"><Button size="sm" variant="outline" onClick={() => workspace?.open('/siem/response')}>Response playbooks</Button></div>}
      {!error && !loading && view === "training" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <Panel title="Exercise 01 · Investigate repeated failed sign-ins">
              <div className="space-y-5 p-6">
                <div className="inline-flex items-center gap-2 rounded-full bg-blue-500/10 px-3 py-1 text-xs text-blue-600 dark:text-blue-300">
                  <FlaskConical className="h-3 w-3" />
                  Benign synthetic exercise
                </div>
                <p className="text-sm text-muted-foreground">
                  Follow one detection from source evidence to an incident. The
                  generator records fictional login failures; it sends no login
                  requests to any system.
                </p>
                <ol className="space-y-4">
                  {[
                    "Generate the training scenario: eight failed sign-ins for one fictional endpoint and user.",
                    "Open Alerts and locate Repeated authentication failures (SL-AUTH-001).",
                    "Inspect the triggering events, source IP and MITRE technique T1110.",
                    "Create an incident, move it to Triage and record your investigation note.",
                  ].map((text, i) => (
                    <li className="flex gap-3 text-sm" key={text}>
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">
                        {i + 1}
                      </span>
                      <span>{text}</span>
                    </li>
                  ))}
                </ol>
                <Button
                  disabled={mutate.isPending || !canGenerate}
                  onClick={() => generate(true)}
                >
                  <Play className="mr-2 h-4 w-4" />
                  Generate training scenario
                </Button>
                <p className="text-xs text-muted-foreground">
                  Uses this organization's synthetic workspace. Separate
                  participant sandboxes remain separate deployment work. Versioned knowledge assessments and completion history are available above.
                </p>
              </div>
            </Panel>
          </div>
          <Panel title="Expected evidence">
            <div className="space-y-4 p-5 text-sm">
              <p>
                <span className="text-muted-foreground">Method</span>
                <br />
                Deterministic threshold rule
              </p>
              <p>
                <span className="text-muted-foreground">Threshold</span>
                <br />5 events in 15 minutes
              </p>
              <p>
                <span className="text-muted-foreground">Grouping</span>
                <br />
                Endpoint + user + source IP
              </p>
              <p>
                <span className="text-muted-foreground">Expected outcome</span>
                <br />A high-severity alert with linked evidence
              </p>
              <SiemActionLink to="/siem/alerts" className="inline-flex text-blue-500">
                Open the alert queue ↗
              </SiemActionLink>
            </div>
          </Panel>
        </div>
      )}
      {!error && !loading && view === "integrations" && moduleStatus.data && (
        <div className="space-y-5">
          <WazuhConnectionPanel />
          <WazuhImportPanel onImported={() => setSource("wazuh")} />
          <Panel title="Security engine connection boundary">
            <div className="grid gap-5 p-6 md:grid-cols-3">
              {[
                [
                  "Security manager",
                  "Agent status, inventory and supported configuration data.",
                ],
                [
                  "Security data index",
                  "Live alert search and event aggregations.",
                ],
                [
                  "PostgreSQL",
                  "Shared ERP core, investigations, simulation records and normalized imported alert events.",
                ],
              ].map(([name, text]) => (
                <div key={name}>
                  <h3 className="text-sm font-semibold">{name}</h3>
                  <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
                    {text}
                  </p>
                </div>
              ))}
            </div>
            <p className="border-t px-6 py-4 text-xs text-amber-700 dark:text-amber-300">
              Automatic alert ingestion, endpoint inventory, and local FIM, SCA and MITRE analysis are available.
              Review the worker status above to confirm current ingestion. SCA views separate complete policy snapshots from assessment alert history.
              Complete raw-log archives and endpoint response commands require separate integrations.
            </p>
          </Panel>
          <Panel title="Implementation status">
            <div className="divide-y">
              {moduleStatus.data.modules.map((module) => (
                <div
                  key={module.name}
                  className="flex flex-wrap items-start justify-between gap-3 px-5 py-4"
                >
                  <div>
                    <h3 className="text-sm font-medium">{module.name}</h3>
                    <p className="mt-1 max-w-3xl text-xs leading-relaxed text-muted-foreground">
                      {module.detail}
                    </p>
                    {MODULE_WORKSPACES[module.name] && <SiemActionLink to={`/siem/${MODULE_WORKSPACES[module.name]}`} className="mt-2 inline-flex text-xs font-medium text-blue-600">Open workspace →</SiemActionLink>}
                  </div>
                  <span
                    className={`rounded-full px-3 py-1 text-[10px] font-semibold uppercase ${module.status === "implemented" ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300" : module.status === "simulated" ? "bg-amber-500/10 text-amber-700 dark:text-amber-300" : "bg-muted text-muted-foreground"}`}
                  >
                    {module.status}
                  </span>
                </div>
              ))}
            </div>
          </Panel>
        </div>
      )}
      <Dialog
        open={Boolean(selected)}
        onOpenChange={(value) => {
          if (!value) setSelected(null);
        }}
      >
        <DialogContent className="max-h-[88vh] overflow-y-auto sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>
              {selected?.title ??
                selected?.description ??
                selected?.hostname ??
                selected?.name ??
                selected?.reference ??
                "Security record"}
            </DialogTitle>
            <DialogDescription>
              Active organization only
            </DialogDescription>
          </DialogHeader>
          {detail.isLoading && (
            <p className="text-sm text-muted-foreground">Loading evidence…</p>
          )}
          {detail.error && (
            <p role="alert" className="text-sm text-red-500">
              {detail.error.message}
            </p>
          )}
          {current && (
            <div className="space-y-5">
              <div className="flex flex-wrap gap-3">
                <Severity value={current.severity} />
                {current.status && (
                  <span className="text-xs capitalize text-muted-foreground">
                    {label(current.status)}
                  </span>
                )}
                <span className="text-xs text-muted-foreground">
                  {current.hostname}
                </span>
              </div>
              {current.explanation && (
                <div className="rounded-lg bg-muted p-4 text-sm leading-relaxed">
                  {current.explanation}
                </div>
              )}
              {current.recommendation && (
                <p className="text-sm">{current.recommendation}</p>
              )}
              {view === "vulnerabilities" && <VulnerabilityRemediation key={`${source}:${current.id}`} findingId={current.id} source={source} />}
              {view === "alerts" && (
                <div className="flex flex-wrap gap-2">
                  <Button
                    disabled={
                      !can("add_incident") ||
                      !can("change_securityalert") ||
                      mutate.isPending ||
                      Boolean(current.incident_id) ||
                      detail.isError
                    }
                    onClick={() =>
                      mutate.mutate({
                        path: "incidents/",
                        body: { alert_id: current.id },
                      })
                    }
                  >
                    {current.incident_id
                      ? "Incident already created"
                      : "Create incident"}
                  </Button>
                  {!current.incident_id && (
                    <>
                      <Button
                        variant="outline"
                        disabled={
                          mutate.isPending ||
                          detail.isError ||
                          !can("change_securityalert")
                        }
                        onClick={() =>
                          mutate.mutate({
                            path: `alerts/${current.id}/`,
                            method: "PATCH",
                            body: { status: "investigating" },
                          })
                        }
                      >
                        Mark investigating
                      </Button>
                      <Button
                        variant="outline"
                        disabled={
                          mutate.isPending ||
                          detail.isError ||
                          !can("change_securityalert")
                        }
                        onClick={() =>
                          mutate.mutate({
                            path: `alerts/${current.id}/`,
                            method: "PATCH",
                            body: { status: "dismissed" },
                          })
                        }
                      >
                        Dismiss alert
                      </Button>
                    </>
                  )}
                </div>
              )}
              {current.events && (
                <Panel title="Triggering evidence">
                  <div className="divide-y">
                    {current.events.map((event) => (
                      <div key={event.id} className="px-4 py-3 text-xs">
                        <p className="font-medium">{event.description}</p>
                        <p className="mt-1 text-muted-foreground">
                          {date(event.timestamp)} · {event.username} ·{" "}
                          {event.source_ip} · {event.technique}
                        </p>
                      </div>
                    ))}
                  </div>
                </Panel>
              )}
              {view === "incidents" && (
                <>
                  <div className="space-y-3">
                    {current.notes?.map((item) => (
                      <div className="rounded-lg border p-3" key={item.id}>
                        <div className="flex justify-between gap-3 text-[11px] text-muted-foreground">
                          <span>{item.author_name}</span>
                          <span>{date(item.created_at)}</span>
                        </div>
                        <p className="my-2 whitespace-pre-wrap text-sm">
                          {item.text}
                        </p>
                        <p className="text-[10px] capitalize text-muted-foreground">
                          {label(item.from_status)} → {label(item.to_status)}
                        </p>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-3 border-t pt-4">
                    <label
                      className="block text-xs font-medium"
                      htmlFor="siem-incident-state"
                    >
                      Lifecycle stage
                    </label>
                    <select
                      id="siem-incident-state"
                      className={`${selectClass} w-full`}
                      value={incidentStatus}
                      onChange={(e) => setIncidentStatus(e.target.value)}
                    >
                      {STATES.filter(
                        (state) =>
                          state === current.status ||
                          state ===
                            STATES[
                              STATES.indexOf(current.status ?? "new") + 1
                            ] ||
                          (["closed", "resolved"].includes(
                            current.status ?? "",
                          ) &&
                            state === "triage"),
                      ).map((state) => (
                        <option key={state} value={state}>
                          {label(state)}
                        </option>
                      ))}
                    </select>
                    <label
                      htmlFor="siem-note"
                      className="block text-xs font-medium"
                    >
                      Investigation note (required)
                    </label>
                    <textarea
                      id="siem-note"
                      value={note}
                      maxLength={4000}
                      onChange={(e) => setNote(e.target.value)}
                      rows={3}
                      className="w-full rounded-md border bg-background p-3 text-sm"
                      placeholder="Record the evidence and reason for this update…"
                    />
                    <Button
                      disabled={
                        mutate.isPending ||
                        !note.trim() ||
                        !can("change_incident")
                      }
                      onClick={() =>
                        mutate.mutate({
                          path: `incidents/${current.id}/`,
                          method: "PATCH",
                          body: { status: incidentStatus, note },
                        })
                      }
                    >
                      <CheckCircle2 className="mr-2 h-4 w-4" />
                      Save investigation update
                    </Button>
                  </div>
                </>
              )}
              {view !== "incidents" && (
                <details className="rounded-lg border p-3">
                  <summary className="cursor-pointer text-xs font-medium">
                    Record JSON
                  </summary>
                  <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap break-all text-[11px] text-muted-foreground">
                    {JSON.stringify(current, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </ERPWorkspacePage>
    </div>
  );
}

export default function SiemWorkspace(props: { view?: SiemView; pageTitle?: string }) {
  return (
    <ERPListingScope>
      <SiemContent {...props} />
    </ERPListingScope>
  );
}

type TableProps = {
  rows: Row[];
  onSelect: (row: Row) => void;
  ordering?: string;
  onOrdering?: (value: string) => void;
  preferenceKey?: string;
};
function EventTable({
  rows,
  onSelect,
  ordering,
  onOrdering,
  preferenceKey,
}: TableProps & { dashboard?: boolean }) {
  const columns: ERPTableColumn<Row>[] = [
    {
      key: "timestamp",
      label: "Observed",
      sortKey: "timestamp",
      render: (row) => (
        <span className="whitespace-nowrap text-muted-foreground">
          {date(row.timestamp)}
        </span>
      ),
    },
    {
      key: "description",
      label: "Security event",
      render: (row) => (
        <div>
          <button
            onClick={() => onSelect(row)}
            className="text-left font-medium text-primary hover:underline"
          >
            {row.description}
          </button>
          <p className="mt-1 text-[10px] capitalize text-muted-foreground">
            {label(row.category)}
          </p>
        </div>
      ),
    },
    {
      key: "endpoint",
      label: "Endpoint / user",
      sortKey: "endpoint__hostname",
      render: (row) => (
        <div>
          {row.hostname}
          <p className="mt-1 text-[10px] text-muted-foreground">
            {row.username}
          </p>
        </div>
      ),
    },
    {
      key: "severity",
      label: "Severity",
      sortKey: "severity",
      render: (row) => <Severity value={row.severity} />,
    },
    {
      key: "technique",
      label: "MITRE technique",
      render: (row) => (
        <span className="font-mono text-muted-foreground">
          {row.technique || "—"}
        </span>
      ),
    },
  ];
  return (
    <ERPDataTable<Row>
      label="Security event register"
      rows={rows}
      columns={columns}
      ordering={ordering}
      onOrdering={onOrdering}
      onRowClick={onSelect}
      preferenceKey={preferenceKey}
      server
      toolbar={false}
      emptyState="No security events match these filters."
    />
  );
}
function RecordTable({
  view,
  rows,
  onSelect,
  onToggle,
  pending,
  ordering,
  onOrdering,
  preferenceKey,
}: TableProps & {
  view: string;
  onToggle: (row: Row) => void;
  pending: boolean;
}) {
  const first: ERPTableColumn<Row> = {
    key: "record",
    label:
      view === "endpoints"
        ? "Endpoint"
        : view === "rules"
          ? "Detection rule"
          : view === "vulnerabilities"
            ? "Finding"
            : "Investigation",
    sortKey:
      view === "endpoints"
        ? "hostname"
        : view === "rules"
          ? "name"
          : view === "vulnerabilities"
            ? "reference"
            : "title",
    render: (row) => (
      <div>
        <button
          onClick={() => onSelect(row)}
          className="text-left font-medium text-primary hover:underline"
        >
          {view === "endpoints"
            ? row.hostname
            : (row.title ?? row.name ?? row.reference)}
        </button>
        <p className="mt-1 text-[10px] text-muted-foreground">
          {row.rule_code ?? row.code ?? row.agent_id ?? "Security record"}
        </p>
      </div>
    ),
  };
  const severity: ERPTableColumn<Row> = {
    key: "severity",
    label: "Severity",
    sortKey: "severity",
    render: (row) => <Severity value={row.severity} />,
  };
  const status: ERPTableColumn<Row> = {
    key: "status",
    label: "Status",
    sortKey: "status",
    render: (row) => (
      <span
        className={
          row.status === "active" || row.status === "resolved"
            ? "capitalize text-emerald-700 dark:text-emerald-300"
            : "capitalize"
        }
      >
        {label(row.status)}
      </span>
    ),
  };
  const host: ERPTableColumn<Row> = {
    key: "hostname",
    label: "Endpoint",
    sortKey:
      view === "incidents" ? "alert__endpoint__hostname" : "endpoint__hostname",
    render: (row) => row.hostname,
  };
  const columns: ERPTableColumn<Row>[] =
    view === "endpoints"
      ? [
          first,
          {
            key: "os",
            label: "Operating system / IP",
            render: (row) => (
              <div>
                {row.operating_system}
                <p className="mt-1 font-mono text-[10px] text-muted-foreground">
                  {row.ip_address}
                </p>
              </div>
            ),
          },
          {
            key: "department",
            label: "Groups / department",
            render: (row) => <div>{row.groups?.join(", ") || "—"}<p className="text-xs text-muted-foreground">{row.department}</p></div>,
          },
          { key: "agent-version", label: "Version / cluster", render: (row) => <div>{row.agent_version || "—"}<p className="text-xs text-muted-foreground">{row.cluster_node}</p></div> },
          status,
          {
            key: "seen",
            label: "Last keep alive / observation",
            sortKey: "last_seen",
            render: (row) => date(row.inventory_synced_at ? row.last_keep_alive : row.last_seen),
          },
        ]
      : view === "rules"
        ? [
            first,
            {
              key: "category",
              label: "Category / technique",
              render: (row) => (
                <div className="capitalize">
                  {label(row.category)}
                  <p className="mt-1 font-mono text-[10px] text-muted-foreground">
                    {row.technique}
                  </p>
                </div>
              ),
            },
            severity,
            {
              key: "threshold",
              label: "Threshold",
              render: (row) =>
                `${row.threshold} events / ${row.window_minutes} min`,
            },
            {
              key: "enabled",
              label: "State",
              render: (row) => (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={pending}
                  onClick={(event) => {
                    event.stopPropagation();
                    onToggle(row);
                  }}
                >
                  {row.enabled ? "Enabled" : "Disabled"}
                </Button>
              ),
            },
          ]
        : view === "vulnerabilities"
          ? [
              first,
              host,
              {
                key: "software",
                label: "Software / version",
                render: (row) => <div>{row.software}<p className="text-xs text-muted-foreground">{row.package_version}</p></div>,
              },
              severity,
              { key: "cvss", label: "CVSS", render: row => row.cvss_score ?? "—" },
              status,
              { key: "remediation", label: "Remediation / owner", render: row => <div>{label(row.remediation_status)}<p className="text-xs text-muted-foreground">{row.assigned_to_name || "Unassigned"}{row.due_date ? ` · ${row.due_date}` : ""}</p></div> },
            ]
          : [
              first,
              host,
              severity,
              status,
              {
                key: "context",
                label: view === "alerts" ? "Evidence" : "Updated",
                sortKey: view === "incidents" ? "updated_at" : undefined,
                render: (row) =>
                  view === "alerts"
                    ? `${row.evidence_count ?? 0} events`
                    : date(row.updated_at),
              },
            ];
  return (
    <ERPDataTable<Row>
      label="Security records register"
      rows={rows}
      columns={columns}
      ordering={ordering}
      onOrdering={onOrdering}
      onRowClick={onSelect}
      preferenceKey={preferenceKey}
      server
      toolbar={false}
      emptyState="No records match these filters."
    />
  );
}
