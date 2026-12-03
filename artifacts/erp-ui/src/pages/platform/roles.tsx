import { moduleLabel } from "@/lib/system-labels";
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { useState, useEffect, useMemo } from "react";
import { useAuth } from "@/context/use-auth";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { useToast } from "@/hooks/use-toast";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  ShieldCheck,
  Plus,
  Trash2,
  UserMinus,
  Save,
  Users,
  Pencil,
  KeyRound,
  MoreHorizontal,
  UserPlus,
} from "lucide-react";
import { ERPPageHeader } from "@/components/erp/workspace/workspace-ui";
import { ERPListingScope } from "@/components/erp/listing/listing-scope";
import { ERPDataTable } from "@/components/erp/listing/data-table";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

const BASE = "/api/platform";

function extractApiErrorMessage(payload: any): string {
  if (!payload) return "The request could not be completed.";
  if (typeof payload === "string") return payload;
  if (typeof payload.message === "string" && payload.message.trim())
    return payload.message;
  if (typeof payload.detail === "string" && payload.detail.trim())
    return payload.detail;
  if (typeof payload.error === "string" && payload.error.trim())
    return payload.error;
  const errors = payload.errors;
  if (errors && typeof errors === "object") {
    const firstError = Object.values(errors).flat().find(Boolean);
    if (typeof firstError === "string" && firstError.trim()) return firstError;
  }
  return "The request could not be completed. Please review the selected role and try again.";
}

function api(token: string, path: string, method = "GET", body?: object) {
  return fetch(`${BASE}${path}`, {
    method,
    headers: {
      Authorization: `Token ${token}`,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  }).then(async (r) => {
    if (r.status === 204) return null;
    const j = await r.json();
    if (!r.ok) throw new Error(extractApiErrorMessage(j));
    return j;
  });
}

// ── Types ──────────────────────────────────────────────────────────────────────

interface ContentType {
  id: number;
  app_label: string;
  model: string;
}
interface Perm {
  id: number;
  name: string;
  codename: string;
  content_type: ContentType;
}
interface Role {
  id: number;
  name: string;
  display_name?: string;
  scope?: "system" | "tenant";
  is_system?: boolean;
  is_editable?: boolean;
  is_assignable?: boolean;
  permissions: Perm[];
}

interface RoleUser {
  id: number;
  username: string;
  first_name?: string;
  last_name?: string;
  email?: string;
  is_active: boolean;
  groups: Array<{ id: number; name: string }>;
}

// These administration endpoints cap page_size at 100. Follow every page so
// the directory and assignments include users beyond the first response.
async function directory<T>(
  token: string,
  resource: "roles" | "users",
  organizationId?: number,
): Promise<T[]> {
  const rows: T[] = [];
  for (let page = 1; ; page += 1) {
    const result = await api(token, `/${resource}/?page_size=100&page=${page}${organizationId ? `&tenant_id=${organizationId}` : ''}`);
    if (Array.isArray(result)) return result;
    rows.push(...(result.results ?? []));
    if (!result.next) return rows;
  }
}

// ── Config ────────────────────────────────────────────────────────────────────

const MODULE_LABELS: Record<string, string> = {
  SL_Weighbridge: "Weighbridge",
  SL_CRM: "CRM",
  SL_HR: "HR & Payroll",
  SL_Procurement: "Procurement",
  SL_Sales: "Sales",
  SL_Inventory: "Inventory",
  SL_Budgeting: "Budgeting & Commitments",
  SL_Ticketing: "Ticketing",
  SL_Projects: "Projects & Tasks",
  SL_Records: "Electronic Documents & Records",
  Accounting: "Accounting & Finance",
  Platform_Core: "Core & Workflows",
  auth: "User Management",
};
const MODULE_ORDER = [
  "SL_Weighbridge",
  "SL_CRM",
  "SL_HR",
  "SL_Procurement",
  "SL_Sales",
  "SL_Inventory",
  "Accounting",
  "SL_Budgeting",
  "SL_Ticketing",
  "SL_Projects",
  "SL_Records",
  "Platform_Core",
  "auth",
];
const HIDDEN_APPS = new Set(["admin", "authtoken", "sessions", "contenttypes"]);
const ACCOUNTING_CORE_MODELS = new Set([
  "account",
  "accountingperiod",
  "accountingperiodauditlog",
  "accountingpostingrule",
  "bankreconciliationsession",
  "bankstatementline",
  "financialyear",
  "journal",
  "journalentry",
  "journalentryline",
  // Manual invoices are stored in SL_Weighbridge for legacy reasons. Present
  // them in Finance so role administrators do not need Weighbridge access.
  "invoice",
  "invoiceline",
  "invoicecharge",
]);
const ACCOUNTING_WORKSPACE_PERMISSIONS = new Set([
  "can_access_finance_workspace",
  "can_view_finance_overview",
]);

// Action permissions that don't fit the add/change/delete/view CRUD pattern
const ACTION_CODENAMES: Record<string, string> = {
  can_view_workspace_dashboard: "Workspace Dashboard",
  can_access_finance_workspace: "Finance Workspace",
  can_view_erp_reports: "ERP Reports",
  can_view_weighbridge_overview: "Weighbridge Overview",
  can_view_sales_overview: "Sales Overview",
  can_view_inventory_overview: "Inventory Overview",
  can_view_finance_overview: "Finance Overview",
  can_view_crm_overview: "CRM Overview",
  can_view_ticketing_overview: "Ticketing Overview",
  can_view_manufacturing_overview: "Manufacturing Overview",
  can_view_retail_overview: "Retail Overview",
  can_view_services_overview: "Services Overview",
  can_view_procurement_overview: "Procurement Overview",
  can_view_budgeting_overview: "Budgeting Overview",
  can_view_hr_overview: "HR Overview",
  can_access_weighment_entry: "Weighment Entry",
  can_capture_first_weight: "First Weight",
  can_capture_second_weight: "Second Weight",
  can_view_live_weight: "Live Weight",
  can_manage_weighbridge_reports: "Reports",
  can_manage_weighbridge_settings: "Settings",
  can_manage_vehicle_presence: "Vehicle Presence",
  can_review_weighbridge_discrepancies: "Discrepancies",
  can_approve_pending_transactions: "Approve",
  can_recall_completed_transactions: "Recall",
  can_export_transaction: "Export",
  can_reprint_recent_weighbridge_receipts: "Receipt Reprint",
  can_view_customer_statements: "Customer Statements",
  view_project_dashboard: "Projects dashboard",
  assign_project_manager: "Assign project manager",
  manage_project_members: "Manage project members",
  close_project: "Close projects",
  export_project: "Export projects",
  view_own_projecttask: "View assigned and role tasks",
  view_all_projecttask: "View all active-branch tasks",
  assign_projecttask: "Assign tasks",
  deactivate_projecttask: "Deactivate / reactivate tasks",
  update_projecttask_progress: "Update task progress",
  complete_projecttask: "Complete tasks",
  reopen_projecttask: "Reopen tasks",
  export_projecttask: "Export tasks",
  create_projecttask_from_ticket: "Create tasks from tickets",
  publish_workflowdefinition: "Publish Workflow",
  archive_workflowdefinition: "Archive Workflow",
  duplicate_workflowdefinition: "Create Workflow Revision",
  manage_workflow_nodes: "Manage Approval Steps",
  manage_workflow_transitions: "Manage Workflow Routes",
  manage_workflow_conditions: "Manage Workflow Conditions",
  manage_workflow_assignments: "Manage Workflow Assignments",
  forward_workflow: "Forward for Approval",
  approve_workflow: "Review & Approve Workflows",
  view_tenant_audit_logs: "View Organization Audit Logs",
  view_global_audit_logs: "View Global Audit Logs",
  export_audit_logs: "Export Audit Logs",
  view_tenant_access_logs: "View Organization Access Logs",
  view_global_access_logs: "View Global Access Logs",
};

const CRUD_ACTIONS = ["view", "add", "change", "delete"] as const;
const CRUD_LABELS: Record<string, string> = {
  view: "View",
  add: "Add",
  change: "Edit",
  delete: "Delete",
};

const AUDIT_PERMISSION_CODES = [
  "view_tenant_audit_logs",
  "view_tenant_access_logs",
  "export_audit_logs",
  "view_global_audit_logs",
  "view_global_access_logs",
];

function permissionDisplay(permission: Perm): string {
  // Project task view rights have different scopes, so a generic "View" label
  // is not enough for an administrator deciding what a role may see.
  if (permission.codename === "view_projecttask") {
    return "View tasks in joined projects";
  }
  return (
    ACTION_CODENAMES[permission.codename] ??
    CRUD_LABELS[
      extractCrudAction(
        permission.codename,
        permission.content_type.model,
      ) as keyof typeof CRUD_LABELS
    ] ??
    permission.name
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function extractCrudAction(codename: string, model: string): string | null {
  // Scoped view rights are separate actions, not replacements for model View.
  // For example, view_own_projecttask must not overwrite view_projecttask.
  for (const action of CRUD_ACTIONS)
    if (codename === `${action}_${model}`) return action;
  return null;
}

function modelDisplayFromPerm(perm: Perm): string {
  if (
    perm.content_type.app_label === "SL_Weighbridge" &&
    perm.content_type.model === "customer"
  ) {
    return "Weighbridge Customers";
  }
  if (
    perm.content_type.app_label === "SL_Sales" &&
    perm.content_type.model === "salescustomer"
  ) {
    return "Sales Customers";
  }
  if (
    perm.content_type.app_label === "SL_Projects" &&
    perm.content_type.model === "projecttask"
  )
    return "Project tasks";
  // "Can view vehicle type" → "Vehicle type" → capitalise first
  const match = perm.name.match(/^Can (?:add|change|delete|view) (.+)$/i);
  const raw = match ? match[1] : perm.content_type.model;
  return raw.charAt(0).toUpperCase() + raw.slice(1);
}

interface ModelGroup {
  model: string;
  display: string;
  perms: Record<string, Perm>; // action → Perm
  actions: Perm[]; // action permissions (approve/recall/export)
}

interface ModuleSection {
  appLabel: string;
  label: string;
  models: ModelGroup[];
  standaloneActions: Perm[]; // action perms not tied to a model group
}

function buildSections(allPerms: Perm[]): ModuleSection[] {
  const byApp: Record<string, Perm[]> = {};
  for (const p of allPerms) {
    const sourceApp = p.content_type.app_label;
    const app =
      (sourceApp === "Platform_Core" &&
        (ACCOUNTING_CORE_MODELS.has(p.content_type.model) ||
          ACCOUNTING_WORKSPACE_PERMISSIONS.has(p.codename))) ||
      (sourceApp === "SL_Weighbridge" &&
        ACCOUNTING_CORE_MODELS.has(p.content_type.model))
        ? "Accounting"
        : sourceApp;
    if (HIDDEN_APPS.has(app)) continue;
    if (!byApp[app]) byApp[app] = [];
    byApp[app].push(p);
  }

  const sections: ModuleSection[] = [];
  const orderedApps = [
    ...MODULE_ORDER.filter((a) => byApp[a]),
    ...Object.keys(byApp).filter((a) => !MODULE_ORDER.includes(a)),
  ];

  for (const appLabel of orderedApps) {
    const perms = byApp[appLabel] ?? [];
    const modelMap: Record<string, ModelGroup> = {};
    const standaloneActions: Perm[] = [];

    for (const p of perms) {
      const action = extractCrudAction(p.codename, p.content_type.model);
      if (action) {
        const model = p.content_type.model;
        if (!modelMap[model]) {
          modelMap[model] = {
            model,
            display: modelDisplayFromPerm(p),
            perms: {},
            actions: [],
          };
        }
        modelMap[model].perms[action] = p;
        // Fix display from the first CRUD perm encountered
        modelMap[model].display = modelDisplayFromPerm(p);
      } else {
        // Keep every custom permission visible. Core workflow and audit rights
        // must not disappear simply because they are outside CRUD naming.
        const model = p.content_type.model;
        if (modelMap[model]) {
          modelMap[model].actions.push(p);
        } else {
          standaloneActions.push(p);
        }
      }
    }

    // After building modelMap, attach standalone action perms that share a model
    for (const p of standaloneActions) {
      const model = p.content_type.model;
      if (modelMap[model]) {
        modelMap[model].actions.push(p);
      }
    }
    const filteredStandalone = standaloneActions.filter(
      (p) => !modelMap[p.content_type.model],
    );

    sections.push({
      appLabel,
      label: MODULE_LABELS[appLabel] ?? moduleLabel(appLabel),
      models: Object.values(modelMap).sort((a, b) =>
        a.display.localeCompare(b.display),
      ),
      standaloneActions: filteredStandalone,
    });
  }

  return sections;
}

function roleLabel(role: Role) {
  return role.display_name || role.name;
}

// ── Sub-components ────────────────────────────────────────────────────────────

function CreateRoleDialog({
  open,
  onClose,
  organizationId,
}: {
  open: boolean;
  onClose: () => void;
  organizationId?: number;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [name, setName] = useState("");

  const mutation = useMutation({
    mutationFn: () => api(token!, `/roles/${organizationId ? `?tenant_id=${organizationId}` : ''}`, "POST", { name }),
    onSuccess: () => {
      toast({ title: "Role created" });
      qc.invalidateQueries({ queryKey: ["roles"] });
      setName("");
      onClose();
    },
    onError: (e: any) =>
      toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  return (
    <Dialog open={open} onOpenChange={onClose}>
      <DialogContent className="max-w-sm">
        <DialogHeader>
          <DialogTitle>Create New Role</DialogTitle>
        </DialogHeader>
        <div className="space-y-1.5 py-2">
          <Label>Role name</Label>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Cashier, Supervisor…"
            onKeyDown={(e) =>
              e.key === "Enter" && name.trim() && mutation.mutate()
            }
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={() => mutation.mutate()}
            disabled={!name.trim() || mutation.isPending}
          >
            {mutation.isPending ? "Creating…" : "Create"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function PermissionMatrix({
  role,
  allPerms,
  onSaved,
  onDirtyChange,
  onSavingChange,
}: {
  role: Role;
  allPerms: Perm[];
  onSaved: () => void;
  onDirtyChange: (dirty: boolean) => void;
  onSavingChange: (saving: boolean) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const editable = role.is_editable !== false;

  const sections = useMemo(() => buildSections(allPerms), [allPerms]);

  // Track selected permission IDs as a Set (local state, save on demand)
  const [selected, setSelected] = useState<Set<number>>(
    new Set(role.permissions.map((p) => p.id)),
  );
  const [dirty, setDirty] = useState(false);
  const [permissionSearch, setPermissionSearch] = useState("");

  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);

  // Reset when role changes
  useEffect(() => {
    // The API only returns modules included in this organization's plan. Do
    // not retain legacy or inactive-module permissions when saving a role.
    const allowedIds = new Set(allPerms.map((permission) => permission.id));
    setSelected(
      new Set(
        role.permissions
          .filter((permission) => allowedIds.has(permission.id))
          .map((permission) => permission.id),
      ),
    );
    setDirty(false);
  }, [role.id, allPerms]);

  const toggle = (id: number) => {
    setSelected((prev) => {
      const n = new Set(prev);
      n.has(id) ? n.delete(id) : n.add(id);
      return n;
    });
    setDirty(true);
  };

  // Toggle all CRUD for a model row
  const toggleModel = (group: ModelGroup) => {
    const ids = [
      ...Object.values(group.perms).map((p) => p.id),
      ...group.actions.map((p) => p.id),
    ];
    const allOn = ids.every((id) => selected.has(id));
    setSelected((prev) => {
      const n = new Set(prev);
      if (allOn) ids.forEach((id) => n.delete(id));
      else ids.forEach((id) => n.add(id));
      return n;
    });
    setDirty(true);
  };

  // Toggle all for a module section
  const toggleModule = (section: ModuleSection) => {
    const ids: number[] = [];
    section.models.forEach((g) => {
      Object.values(g.perms).forEach((p) => ids.push(p.id));
      g.actions.forEach((p) => ids.push(p.id));
    });
    section.standaloneActions.forEach((p) => ids.push(p.id));
    const allOn = ids.every((id) => selected.has(id));
    setSelected((prev) => {
      const n = new Set(prev);
      if (allOn) ids.forEach((id) => n.delete(id));
      else ids.forEach((id) => n.add(id));
      return n;
    });
    setDirty(true);
  };

  const enablePermissionCodes = (section: ModuleSection, codes: string[]) => {
    const enabledIds = [
      ...section.models.flatMap((group) => [
        ...Object.values(group.perms),
        ...group.actions,
      ]),
      ...section.standaloneActions,
    ]
      .filter((permission) => codes.includes(permission.codename))
      .map((permission) => permission.id);
    if (enabledIds.length === 0) {
      toast({
        title: "Audit permissions are not available yet",
        description:
          "Apply the latest Platform_Core migrations, refresh this page, then try again.",
        variant: "destructive",
      });
      return;
    }
    setSelected((prev) => new Set([...prev, ...enabledIds]));
    setDirty(true);
    toast({
      title: `${enabledIds.length} permission${enabledIds.length === 1 ? "" : "s"} selected`,
      description: "Save Permissions to apply this role access.",
    });
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      api(token!, `/roles/${role.id}/`, "PATCH", {
        permission_ids: Array.from(selected),
      }),
    onSuccess: () => {
      toast({ title: "Permissions saved" });
      setDirty(false);
      onSaved();
    },
    onError: (e: any) =>
      toast({ title: "Error", description: e.message, variant: "destructive" }),
  });

  useEffect(
    () => onSavingChange(saveMutation.isPending),
    [saveMutation.isPending, onSavingChange],
  );

  return (
    <div className="space-y-4">
      {!editable && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          This shared role can be assigned inside the tenant, but only a super
          admin can change its permissions.
        </div>
      )}
      <div className="rounded-xl border bg-muted/10 p-4">
        <p className="font-semibold text-sm">Search permissions</p>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Open a module to manage its record and workflow permissions.
        </p>
        <Input
          value={permissionSearch}
          onChange={(event) => setPermissionSearch(event.target.value)}
          className="mt-3 max-w-xl"
          placeholder="Search all permissions..."
        />
      </div>
      <Accordion
        type="multiple"
        defaultValue={sections.length ? [sections[0].appLabel] : []}
        className="rounded-xl border bg-card px-4"
      >
        {sections.map((section) => {
          const sectionIds: number[] = [];
          section.models.forEach((g) => {
            Object.values(g.perms).forEach((p) => sectionIds.push(p.id));
            g.actions.forEach((p) => sectionIds.push(p.id));
          });
          section.standaloneActions.forEach((p) => sectionIds.push(p.id));
          const sectionAllOn =
            sectionIds.length > 0 && sectionIds.every((id) => selected.has(id));
          const searchTerm = permissionSearch.trim().toLowerCase();
          const matchesSearch = (group: ModelGroup) =>
            !searchTerm ||
            [
              group.display,
              ...Object.values(group.perms).map((permission) =>
                permissionDisplay(permission),
              ),
              ...group.actions.map((permission) =>
                permissionDisplay(permission),
              ),
            ]
              .join(" ")
              .toLowerCase()
              .includes(searchTerm);
          const visibleModels = section.models.filter(matchesSearch);
          const visibleStandalone = section.standaloneActions.filter(
            (permission) =>
              !searchTerm ||
              `${permissionDisplay(permission)} ${permission.codename}`
                .toLowerCase()
                .includes(searchTerm),
          );
          const permissionsByCode = new Map(
            [
              ...section.models.flatMap((group) => [
                ...Object.values(group.perms),
                ...group.actions,
              ]),
              ...section.standaloneActions,
            ].map((permission) => [permission.codename, permission]),
          );
          const auditPermissions = AUDIT_PERMISSION_CODES.map((code) =>
            permissionsByCode.get(code),
          ).filter((permission): permission is Perm => Boolean(permission));

          return (
            <AccordionItem
              key={section.appLabel}
              value={section.appLabel}
              className="border-border"
            >
              <AccordionTrigger className="py-4 hover:no-underline">
                <span className="flex items-center gap-3">
                  <span className="font-semibold">{section.label}</span>
                  <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">
                    {sectionIds.filter((id) => selected.has(id)).length}/
                    {sectionIds.length} enabled
                  </span>
                </span>
              </AccordionTrigger>
              <AccordionContent className="pb-5">
                <div className="rounded-xl border bg-muted/10 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="font-semibold text-sm">
                        {section.label} access
                      </p>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        Choose what this role can do. Select a whole record type
                        for full access, then refine individual capabilities.
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs text-muted-foreground">
                        {sectionIds.filter((id) => selected.has(id)).length}/
                        {sectionIds.length} enabled
                      </span>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!editable}
                        onClick={() => toggleModule(section)}
                      >
                        {sectionAllOn ? "Clear module" : "Enable module"}
                      </Button>
                    </div>
                  </div>
                </div>

                {section.appLabel === "SL_Projects" && (
                  <section className="mt-3 rounded-xl border border-sky-200 bg-sky-50/40 p-4 text-sm text-slate-700">
                    <h3 className="font-semibold text-slate-900">
                      Projects &amp; Tasks access guide
                    </h3>
                    <ul className="mt-2 space-y-1 text-xs leading-5">
                      <li>
                        <strong>Project View</strong> opens the Projects
                        register and project details.{" "}
                        <strong>Projects dashboard</strong> opens Overview. Task
                        viewing does not grant either page.
                      </li>
                      <li>
                        <strong>View tasks in joined projects</strong> shows
                        tasks in projects the user belongs to, manages, or owns,
                        plus their assigned work. This enables the All Tasks
                        register without granting access to unrelated projects.
                      </li>
                      <li>
                        <strong>My Tasks</strong> stays limited to work assigned
                        directly to the user, shared with them, or assigned to
                        their selected role.
                      </li>
                      <li>
                        <strong>View assigned and role tasks</strong> grants
                        personal task access without access to teammates'
                        project tasks.
                      </li>
                      <li>
                        <strong>View all active-branch tasks</strong> separately
                        grants access to every task in the selected branch.
                        Other branches and organizations stay restricted.
                      </li>
                    </ul>
                  </section>
                )}

                {section.appLabel === "Platform_Core" && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/40 p-4">
                    <p className="text-sm font-semibold">
                      Core access shortcuts
                    </p>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      These add the common governance rights. You can still
                      refine any individual permission below.
                    </p>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!editable}
                        onClick={() =>
                          enablePermissionCodes(section, [
                            "approve_workflow",
                            "view_workflowinboxitem",
                            "view_workflowentitybinding",
                          ])
                        }
                      >
                        Enable workflow reviewer
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!editable}
                        onClick={() =>
                          enablePermissionCodes(section, [
                            "view_workflowdefinition",
                            "add_workflowdefinition",
                            "change_workflowdefinition",
                            "publish_workflowdefinition",
                            "manage_workflow_nodes",
                            "manage_workflow_transitions",
                            "manage_workflow_conditions",
                            "manage_workflow_assignments",
                            "manage_workflow_steps",
                            "manage_workflow_routes",
                          ])
                        }
                      >
                        Enable workflow designer
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!editable}
                        onClick={() =>
                          enablePermissionCodes(section, [
                            "view_tenant_audit_logs",
                            "view_tenant_access_logs",
                            "export_audit_logs",
                          ])
                        }
                      >
                        Enable audit reviewer
                      </Button>
                    </div>
                  </div>
                )}

                {section.appLabel === "Platform_Core" && (
                  <section className="mt-3 rounded-xl border bg-card p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold">
                          Audit & access logs
                        </h3>
                        <p className="mt-0.5 text-xs text-muted-foreground">
                          Choose whether this role can review organization
                          evidence, access activity, exports, or platform-wide
                          logs.
                        </p>
                      </div>
                      <span className="text-xs text-muted-foreground">
                        {
                          auditPermissions.filter((permission) =>
                            selected.has(permission.id),
                          ).length
                        }
                        /{auditPermissions.length} selected
                      </span>
                    </div>
                    {auditPermissions.length > 0 ? (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {auditPermissions.map((permission) => (
                          <label
                            key={permission.id}
                            className="flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm hover:bg-muted/30"
                          >
                            <Checkbox
                              checked={selected.has(permission.id)}
                              onCheckedChange={() =>
                                editable && toggle(permission.id)
                              }
                              disabled={!editable}
                              className="border-amber-400 data-[state=checked]:bg-amber-500 data-[state=checked]:border-amber-500"
                            />
                            {ACTION_CODENAMES[permission.codename] ??
                              permission.name}
                          </label>
                        ))}
                      </div>
                    ) : (
                      <p className="mt-3 rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground">
                        Audit permissions will appear after the latest Platform
                        Core migrations are applied.
                      </p>
                    )}
                  </section>
                )}

                {visibleStandalone.length > 0 && (
                  <section className="mt-3 rounded-xl border bg-card p-4">
                    <h3 className="text-sm font-semibold">
                      Workspace & special access
                    </h3>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {visibleStandalone.map((permission) => (
                        <label
                          key={permission.id}
                          className="flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm hover:bg-muted/30"
                        >
                          <Checkbox
                            checked={selected.has(permission.id)}
                            onCheckedChange={() =>
                              editable && toggle(permission.id)
                            }
                            disabled={!editable}
                            className="border-amber-400 data-[state=checked]:bg-amber-500 data-[state=checked]:border-amber-500"
                          />
                          {ACTION_CODENAMES[permission.codename] ??
                            permission.name}
                        </label>
                      ))}
                    </div>
                  </section>
                )}

                <div className="mt-3 grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
                  {visibleModels.map((group) => {
                    const permissions = [
                      ...Object.values(group.perms),
                      ...group.actions,
                    ];
                    const rowIds = permissions.map(
                      (permission) => permission.id,
                    );
                    const rowAllOn =
                      rowIds.length > 0 &&
                      rowIds.every((id) => selected.has(id));
                    const rowSomeOn = rowIds.some((id) => selected.has(id));
                    const renderPermission = (permission: Perm) => (
                      <label
                        key={permission.id}
                        className="flex min-w-0 cursor-pointer items-start gap-2 rounded-md px-2 py-2 text-sm leading-5 hover:bg-muted/40 has-[:disabled]:cursor-not-allowed"
                      >
                        <Checkbox
                          checked={selected.has(permission.id)}
                          onCheckedChange={() =>
                            editable && toggle(permission.id)
                          }
                          disabled={!editable}
                          className="mt-0.5 shrink-0"
                        />
                        <span className="min-w-0 break-words">
                          {permissionDisplay(permission)}
                        </span>
                      </label>
                    );
                    return (
                      <section
                        key={group.model}
                        aria-label={`${group.display} permissions`}
                        className="min-w-0 rounded-xl border bg-card p-4"
                      >
                        <div className="flex items-start justify-between gap-3 border-b pb-3">
                          <label className="flex min-w-0 cursor-pointer items-start gap-2 text-left">
                            <Checkbox
                              checked={
                                rowAllOn
                                  ? true
                                  : rowSomeOn
                                    ? "indeterminate"
                                    : false
                              }
                              onCheckedChange={() =>
                                editable && toggleModel(group)
                              }
                              disabled={!editable}
                              aria-label={`Select all ${group.display} permissions`}
                              className="mt-0.5 shrink-0"
                            />
                            <span className="font-semibold text-sm leading-6">
                              {group.display}
                            </span>
                          </label>
                          <span className="shrink-0 text-xs leading-6 text-muted-foreground">
                            {rowIds.filter((id) => selected.has(id)).length}/
                            {rowIds.length}
                          </span>
                        </div>
                        {Object.keys(group.perms).length > 0 && (
                          <div className="pt-3">
                            <p className="px-2 text-xs font-medium text-muted-foreground">
                              Record access
                            </p>
                            <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1">
                              {CRUD_ACTIONS.map((action) => group.perms[action])
                                .filter(Boolean)
                                .map(renderPermission)}
                            </div>
                          </div>
                        )}
                        {group.actions.length > 0 && (
                          <div className="mt-3 border-t pt-3">
                            <p className="px-2 text-xs font-medium text-muted-foreground">
                              Special actions
                            </p>
                            <div className="mt-1 grid grid-cols-1 gap-x-3 gap-y-1 sm:grid-cols-2">
                              {[...group.actions]
                                .sort((a, b) =>
                                  permissionDisplay(a).localeCompare(
                                    permissionDisplay(b),
                                  ),
                                )
                                .map(renderPermission)}
                            </div>
                          </div>
                        )}
                      </section>
                    );
                  })}
                </div>
                {visibleModels.length === 0 &&
                  visibleStandalone.length === 0 && (
                    <div className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">
                      No permissions match this search.
                    </div>
                  )}
              </AccordionContent>
            </AccordionItem>
          );
        })}
      </Accordion>

      {/* Sticky save bar */}
      <div
        className={`sticky bottom-0 bg-background border-t pt-3 pb-1 flex items-center justify-between gap-3 transition-opacity ${dirty ? "opacity-100" : "opacity-40 pointer-events-none"}`}
      >
        <p className="text-xs text-muted-foreground">
          {selected.size} permission{selected.size !== 1 ? "s" : ""} selected
          {dirty && (
            <span className="ml-1.5 text-amber-600 font-medium">
              · unsaved changes
            </span>
          )}
        </p>
        <Button
          size="sm"
          className="gap-1.5"
          onClick={() => saveMutation.mutate()}
          disabled={!editable || !dirty || saveMutation.isPending}
        >
          <Save className="h-3.5 w-3.5" />
          {saveMutation.isPending ? "Saving…" : "Save Permissions"}
        </Button>
      </div>
    </div>
  );
}

// ── Members Panel ─────────────────────────────────────────────────────────────

function AssignUsersPanel({
  role,
  onChanged,
  organizationId,
}: {
  role: Role;
  onChanged: () => void;
  organizationId?: number;
}) {
  const { token, refreshUser } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [removeTarget, setRemoveTarget] = useState<RoleUser | null>(null);
  const users = useQuery({
    queryKey: ["users-for-roles", "directory", organizationId],
    queryFn: () => directory<RoleUser>(token!, "users", organizationId),
    enabled: !!token,
  });
  const assigned = (user: RoleUser) =>
    user.groups.some((group) => group.id === role.id);
  const changeAssignment = useMutation({
    mutationFn: async ({
      user,
      remove,
    }: {
      user: RoleUser;
      remove: boolean;
    }) => {
      // Fetch current memberships before removal so the user's other roles
      // are retained rather than using an old directory snapshot.
      const current: RoleUser = remove
        ? await api(token!, `/users/${user.id}/`)
        : user;
      return api(token!, `/users/${user.id}/assign-roles/`, "POST", {
        group_ids: remove
          ? current.groups
              .filter((group) => group.id !== role.id)
              .map((group) => group.id)
          : [role.id],
        replace_existing: remove,
      });
    },
    onSuccess: (_data, { remove }) => {
      toast({
        title: remove ? "User removed from role" : "User assigned to role",
      });
      setRemoveTarget(null);
      for (const key of ["users-for-roles", "users", "users-all"]) {
        void qc.invalidateQueries({ queryKey: [key] });
      }
      void refreshUser();
      onChanged();
    },
    onError: (error: Error) =>
      toast({
        title: "Assignment failed",
        description: error.message,
        variant: "destructive",
      }),
  });

  return (
    <>
      <p className="text-sm text-muted-foreground">
        Assign users to {roleLabel(role)} while keeping their existing roles.
        {role.is_assignable === false &&
          " This protected role cannot be assigned here."}
      </p>
      {users.isError ? (
        <div role="alert" className="space-y-3">
          <p>{users.error.message}</p>
          <Button variant="outline" onClick={() => void users.refetch()}>
            Retry users
          </Button>
        </div>
      ) : (
        <ERPDataTable<RoleUser>
          label={`Users for ${roleLabel(role)}`}
          preferenceKey="platform-role-users"
          rows={users.data ?? []}
          loading={users.isLoading}
          emptyState="No users found."
          columns={[
            {
              key: "name",
              label: "User",
              render: (user) => (
                <div className="min-w-[5rem]">
                  <p className="font-medium">
                    {[user.first_name, user.last_name]
                      .filter(Boolean)
                      .join(" ") || user.username}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {user.username}
                  </p>
                  {!user.is_active && (
                    <p className="text-xs text-muted-foreground sm:hidden">
                      Inactive
                    </p>
                  )}
                </div>
              ),
            },
            {
              key: "email",
              label: "Email",
              headerClassName: "hidden md:table-cell",
              cellClassName: "hidden md:table-cell",
              render: (user) => user.email || "—",
            },
            {
              key: "status",
              label: "Status",
              headerClassName: "hidden sm:table-cell",
              cellClassName: "hidden sm:table-cell",
              render: (user) => (user.is_active ? "Active" : "Inactive"),
            },
            {
              key: "assignment",
              label: "Role assignment",
              headerClassName: "hidden md:table-cell",
              cellClassName: "hidden md:table-cell",
              render: (user) => (assigned(user) ? "Assigned" : "Not assigned"),
            },
          ]}
          rowActions={(user) => (
            <Button
              variant="outline"
              size="sm"
              disabled={
                role.is_assignable === false ||
                changeAssignment.isPending ||
                (!user.is_active && !assigned(user))
              }
              aria-label={
                assigned(user)
                  ? `Remove ${user.username} from ${roleLabel(role)}`
                  : `Assign ${user.username} to ${roleLabel(role)}`
              }
              onClick={() =>
                assigned(user)
                  ? setRemoveTarget(user)
                  : changeAssignment.mutate({ user, remove: false })
              }
            >
              {assigned(user) ? (
                <UserMinus className="mr-1.5 h-4 w-4" />
              ) : (
                <UserPlus className="mr-1.5 h-4 w-4" />
              )}
              {assigned(user) ? "Remove" : "Assign user"}
            </Button>
          )}
        />
      )}
      <AlertDialog
        open={!!removeTarget}
        onOpenChange={(open) =>
          !open && !changeAssignment.isPending && setRemoveTarget(null)
        }
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove user from role?</AlertDialogTitle>
            <AlertDialogDescription>
              Remove {removeTarget?.username} from {roleLabel(role)}? Their
              other roles will be retained.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={changeAssignment.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              disabled={changeAssignment.isPending}
              onClick={(event) => {
                event.preventDefault();
                if (removeTarget)
                  changeAssignment.mutate({ user: removeTarget, remove: true });
              }}
            >
              {changeAssignment.isPending ? "Removing…" : "Remove user"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

type RoleAction = { kind: "permissions" | "users" | "rename"; role: Role };

export default function Roles({ organizationId, embedded = false }: { organizationId?: number; embedded?: boolean } = {}) {
  const { token, refreshUser } = useAuth();
  const { toast } = useToast();
  const qc = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [action, setAction] = useState<RoleAction | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Role | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [permissionDirty, setPermissionDirty] = useState(false);
  const [permissionSaving, setPermissionSaving] = useState(false);
  const roles = useQuery({
    queryKey: ["roles", "directory", organizationId],
    queryFn: () => directory<Role>(token!, "roles", organizationId),
    enabled: !!token,
  });
  const permissions = useQuery({
    queryKey: ["all-permissions"],
    queryFn: () => api(token!, "/permissions/"),
    enabled: !!token && action?.kind === "permissions",
  });
  const allPerms: Perm[] = Array.isArray(permissions.data)
    ? permissions.data
    : (permissions.data?.results ?? []);
  const refreshRoles = () => void qc.invalidateQueries({ queryKey: ["roles"] });
  const deleteRole = useMutation({
    mutationFn: (id: number) => api(token!, `/roles/${id}/`, "DELETE"),
    onSuccess: () => {
      toast({ title: "Role deleted" });
      setDeleteTarget(null);
      refreshRoles();
      for (const key of ["users", "users-all", "users-for-roles"])
        void qc.invalidateQueries({ queryKey: [key] });
      void refreshUser();
    },
    onError: (error: Error) =>
      toast({
        title: "Delete failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const renameRole = useMutation({
    mutationFn: () =>
      api(token!, `/roles/${action!.role.id}/`, "PATCH", {
        name: renameValue.trim(),
      }),
    onSuccess: () => {
      toast({ title: "Role renamed" });
      setAction(null);
      refreshRoles();
      for (const key of ["users", "users-all", "users-for-roles"])
        void qc.invalidateQueries({ queryKey: [key] });
      void refreshUser();
    },
    onError: (error: Error) =>
      toast({
        title: "Rename failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const openAction = (kind: RoleAction["kind"], role: Role) => {
    setPermissionDirty(false);
    setPermissionSaving(false);
    setRenameValue(roleLabel(role));
    setAction({ kind, role });
  };
  const closeAction = () => {
    if (permissionSaving || renameRole.isPending) return;
    const dirty =
      action?.kind === "permissions"
        ? permissionDirty
        : action?.kind === "rename" && renameValue !== roleLabel(action.role);
    if (
      dirty &&
      !window.confirm("Leave this page and discard unsaved changes?")
    )
      return;
    setAction(null);
  };
  const actionTitle = action
    ? `${action.kind === "permissions" ? "Permissions" : action.kind === "users" ? "Assign users" : "Rename role"} · ${roleLabel(action.role)}`
    : "";

  return (
    <ERPListingScope>
      <div className="space-y-5">
        <ERPPageHeader
          title={embedded ? undefined : "Roles & Permissions"}
          description={embedded ? undefined : "Manage roles, permissions and user assignments."}
          actions={
            <>
              <Button onClick={() => setShowCreate(true)} className="gap-1.5">
                <Plus className="h-4 w-4" /> New Role
              </Button>
            </>
          }
        />
        {roles.isError ? (
          <div role="alert" className="rounded-lg border p-5">
            <p>Roles could not be loaded. {roles.error.message}</p>
            <Button
              variant="outline"
              onClick={() => void roles.refetch()}
              className="mt-3"
            >
              Retry roles
            </Button>
          </div>
        ) : (
          <ERPDataTable<Role>
            label="Role directory"
            preferenceKey="platform-roles"
            rows={roles.data ?? []}
            loading={roles.isLoading}
            emptyState="No roles found. Create a role to get started."
            columns={[
              {
                key: "name",
                label: "Role",
                render: (role) => (
                  <button
                    type="button"
                    className="inline-flex items-center gap-2 text-left font-medium text-primary hover:underline"
                    onClick={() => openAction("permissions", role)}
                  >
                    <ShieldCheck className="h-4 w-4 shrink-0" />{" "}
                    {roleLabel(role)}
                  </button>
                ),
              },
              {
                key: "scope",
                label: "Scope",
                headerClassName: "hidden sm:table-cell",
                cellClassName: "hidden sm:table-cell",
                render: (role) =>
                  role.scope === "tenant" ? "Organization" : "Shared system",
              },
              {
                key: "permissions",
                label: "Permissions",
                render: (role) => role.permissions.length,
              },
              {
                key: "access",
                label: "Management",
                headerClassName: "hidden lg:table-cell",
                cellClassName: "hidden lg:table-cell",
                render: (role) =>
                  role.is_editable === false ? "Protected" : "Editable",
              },
            ]}
            rowActions={(role) => (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Actions for ${roleLabel(role)}`}
                    className="gap-1.5"
                  >
                    Actions <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem
                    onSelect={() => openAction("permissions", role)}
                  >
                    <KeyRound /> Permissions
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={role.is_assignable === false}
                    onSelect={() => openAction("users", role)}
                  >
                    <Users /> Assign users
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={role.is_editable === false}
                    onSelect={() => openAction("rename", role)}
                  >
                    <Pencil /> Rename
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    disabled={role.is_editable === false}
                    className="text-destructive focus:text-destructive"
                    onSelect={() => setDeleteTarget(role)}
                  >
                    <Trash2 /> Delete
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          />
        )}
        <CreateRoleDialog
          organizationId={organizationId}
          open={showCreate}
          onClose={() => setShowCreate(false)}
        />
        {action && (
          <Dialog
            open
            presentation="page"
            dirtyTracking="caller"
            onOpenChange={(open) => !open && closeAction()}
          >
            <DialogContent>
              <DialogHeader>
                <DialogTitle>{actionTitle}</DialogTitle>
              </DialogHeader>
              {action.kind === "permissions" &&
                (permissions.isLoading ? (
                  <p>Loading permissions…</p>
                ) : permissions.isError ? (
                  <div role="alert">
                    <p>{permissions.error.message}</p>
                    <Button
                      variant="outline"
                      onClick={() => void permissions.refetch()}
                    >
                      Retry permissions
                    </Button>
                  </div>
                ) : (
                  <PermissionMatrix
                    key={action.role.id}
                    role={action.role}
                    allPerms={allPerms}
                    onDirtyChange={setPermissionDirty}
                    onSavingChange={setPermissionSaving}
                    onSaved={() => {
                      setAction(null);
                      refreshRoles();
                      void refreshUser();
                    }}
                  />
                ))}
              {action.kind === "users" && (
                <AssignUsersPanel role={action.role} onChanged={refreshRoles} organizationId={organizationId} />
              )}
              {action.kind === "rename" && (
                <form
                  id="rename-role"
                  className="max-w-lg space-y-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (renameValue.trim() && action.role.is_editable !== false)
                      renameRole.mutate();
                  }}
                >
                  <Label htmlFor="role-name">Role name</Label>
                  <Input
                    id="role-name"
                    value={renameValue}
                    onChange={(event) => setRenameValue(event.target.value)}
                    disabled={
                      action.role.is_editable === false || renameRole.isPending
                    }
                  />
                </form>
              )}
              <DialogFooter>
                <Button
                  variant="outline"
                  onClick={closeAction}
                  disabled={permissionSaving || renameRole.isPending}
                >
                  Done
                </Button>
                {action.kind === "rename" && (
                  <Button
                    type="submit"
                    form="rename-role"
                    disabled={
                      action.role.is_editable === false ||
                      !renameValue.trim() ||
                      renameRole.isPending
                    }
                  >
                    {renameRole.isPending ? "Saving…" : "Save role name"}
                  </Button>
                )}
              </DialogFooter>
            </DialogContent>
          </Dialog>
        )}
        <AlertDialog
          open={!!deleteTarget}
          onOpenChange={(open) =>
            !open && !deleteRole.isPending && setDeleteTarget(null)
          }
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                Delete {deleteTarget ? roleLabel(deleteTarget) : "role"}?
              </AlertDialogTitle>
              <AlertDialogDescription>
                Users will lose the permissions granted by this role. Their
                other roles will be retained. This action cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={deleteRole.isPending}>
                Cancel
              </AlertDialogCancel>
              <AlertDialogAction
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                disabled={deleteRole.isPending}
                onClick={(event) => {
                  event.preventDefault();
                  if (deleteTarget) deleteRole.mutate(deleteTarget.id);
                }}
              >
                {deleteRole.isPending ? "Deleting…" : "Delete role"}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </ERPListingScope>
  );
}
