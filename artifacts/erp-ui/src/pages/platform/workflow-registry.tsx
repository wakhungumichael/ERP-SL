import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import { SearchChoice } from "@/pages/records/experience";
import { ERPFilterBar } from "@/components/erp/listing/filter-bar";
import {
  ERPListingScope,
  ERPListingActions,
  ERPToolbarDock,
} from "@/components/erp/listing/listing-scope";
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Workflow,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import { ListingPagination } from "@/components/erp/listing/pagination";

type DocumentOption = {
  module: string;
  slug: string;
  type: string;
  label: string;
  trigger: string;
  route: string;
};
type WorkflowRecord = Record<string, any>;
type ApprovalStep = {
  id?: number;
  name: string;
  approval_group: string;
  assigned_user?: string;
  approval_mode?: string;
  required_approvals?: number;
};
type RoutingRule = {
  id?: number;
  from: number;
  to: number;
  name: string;
  field: string;
  operator: string;
  value: string;
};

const conditionOperators = [
  {
    value: "eq",
    label: "Equals",
    help: "The field exactly matches the value.",
  },
  {
    value: "neq",
    label: "Does not equal",
    help: "The field does not match the value.",
  },
  {
    value: "gt",
    label: "Greater than",
    help: "Useful for amount or quantity thresholds.",
  },
  {
    value: "gte",
    label: "Greater than or equal to",
    help: "Includes the exact threshold.",
  },
  {
    value: "lt",
    label: "Less than",
    help: "Routes lower-value records differently.",
  },
  {
    value: "lte",
    label: "Less than or equal to",
    help: "Includes the exact threshold.",
  },
  {
    value: "contains",
    label: "Contains text",
    help: "Matches part of a text value.",
  },
  {
    value: "in",
    label: "Is one of",
    help: "Use comma-separated values, for example draft,pending.",
  },
  {
    value: "is_true",
    label: "Is true",
    help: "For yes/no flags. No value is needed.",
  },
  {
    value: "is_false",
    label: "Is false",
    help: "For no/false flags. No value is needed.",
  },
];
const conditionFields = [
  {
    value: "estimated_total",
    label: "Requisition estimated total",
    description: "Estimated total used by native procurement approvals.",
  },
  {
    value: "context.total_amount",
    label: "Total amount",
    description: "Total document amount supplied when forwarding.",
  },
  {
    value: "context.charge",
    label: "Charge",
    description: "Charge or fee supplied by the record.",
  },
  {
    value: "context.status",
    label: "Record status",
    description: "Current document status.",
  },
  {
    value: "context.branch_id",
    label: "Branch ID",
    description: "Organization branch identifier.",
  },
  {
    value: "context.department",
    label: "Department",
    description: "Department code or name.",
  },
  {
    value: "context.is_urgent",
    label: "Urgent flag",
    description: "Boolean priority flag.",
  },
];

// This catalogue is intentionally broader than the currently wired detail pages. A document
// becomes operational only when it has a published binding and its module adds WorkflowForwardButton.
const documents: DocumentOption[] = [
  {
    module: "EDRMS",
    slug: "records",
    type: "document",
    label: "Repository document",
    trigger: "submit",
    route: "/records",
  },
  {
    module: "Weighbridge",
    slug: "weighbridge",
    type: "weighbridge_transaction",
    label: "Weighment Transaction",
    trigger: "submit",
    route: "/weighbridge/transactions",
  },
  {
    module: "Procurement",
    slug: "procurement",
    type: "procurement_requisition",
    label: "Procurement Requisition",
    trigger: "submit",
    route: "/procurement/requisitions",
  },
  {
    module: "Purchases",
    slug: "purchases",
    type: "purchase_order",
    label: "Purchase Order",
    trigger: "submit",
    route: "/procurement/purchase-orders",
  },
  {
    module: "Purchases",
    slug: "purchases",
    type: "goods_receipt",
    label: "Goods Receipt",
    trigger: "complete",
    route: "/procurement/receipts",
  },
  {
    module: "Sales",
    slug: "sales",
    type: "estimate",
    label: "Sales Estimate",
    trigger: "submit",
    route: "/sales/estimates",
  },
  {
    module: "Sales",
    slug: "sales",
    type: "sales_order",
    label: "Sales Order",
    trigger: "submit",
    route: "/sales/orders",
  },
  {
    module: "Sales",
    slug: "sales",
    type: "sales_invoice",
    label: "Sales Invoice",
    trigger: "submit",
    route: "/sales/invoices",
  },
  {
    module: "Accounting",
    slug: "accounting",
    type: "vendor_bill",
    label: "Vendor Bill",
    trigger: "submit",
    route: "/finance/payables",
  },
  {
    module: "Accounting",
    slug: "accounting",
    type: "payment_batch",
    label: "Payment Batch",
    trigger: "submit",
    route: "/finance/transactions",
  },
  {
    module: "Accounting",
    slug: "accounting",
    type: "journal_entry",
    label: "Journal Entry",
    trigger: "post",
    route: "/finance/transactions",
  },
  {
    module: "Inventory",
    slug: "inventory",
    type: "stock_adjustment",
    label: "Stock Adjustment",
    trigger: "submit",
    route: "/inventory/movements",
  },
  {
    module: "HR & Payroll",
    slug: "hr-payroll",
    type: "leave_request",
    label: "Leave Request",
    trigger: "submit",
    route: "/hr/staff",
  },
  {
    module: "CRM",
    slug: "crm",
    type: "opportunity",
    label: "CRM Opportunity",
    trigger: "submit",
    route: "/crm/opportunities",
  },
  {
    module: "Ticketing",
    slug: "ticketing",
    type: "service_ticket",
    label: "Service Ticket",
    trigger: "submit",
    route: "/ticketing/queue",
  },
  {
    module: "Projects & Tasks",
    slug: "projects-tasks",
    type: "project",
    label: "Project",
    trigger: "submit",
    route: "/projects",
  },
  {
    module: "Projects & Tasks",
    slug: "projects-tasks",
    type: "project_task",
    label: "Project Task",
    trigger: "submit",
    route: "/projects/tasks",
  },
];
const wizardSteps = [
  "Document",
  "General",
  "Approval",
  "Routing",
  "Notifications",
  "Review",
];
const blankForm = (document: DocumentOption) => ({
  name: `${document.label} Approval`,
  code: `${document.type.replaceAll("_", "-")}-approval`,
  description: "",
  trigger_event: document.trigger,
});

function request(token: string, path: string, method = "GET", body?: object) {
  return fetch(`/api/platform${path}`, {
    method,
    headers: {
      Authorization: `Token ${token}`,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  }).then(async (response) => {
    const text = await response.text();
    let json: any = {};
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = {};
    }
    if (!response.ok)
      throw new Error(json?.message || json?.detail || "Request failed.");
    return json?.data ?? json;
  });
}

export default function WorkflowRegistry() {
  const { token } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [roleSearch, setRoleSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [selectedDocument, setSelectedDocument] = useState<DocumentOption>(
    documents[0],
  );
  const [form, setForm] = useState(blankForm(documents[0]));
  const [approvalSteps, setApprovalSteps] = useState<ApprovalStep[]>([
    { name: "Initial Review", approval_group: "" },
  ]);
  const [routingRules, setRoutingRules] = useState<RoutingRule[]>([]);
  const [editing, setEditing] = useState<WorkflowRecord | null>(null);
  const workflowsQuery = useQuery({
    queryKey: ["workflow-registry", page, pageSize, search, status],
    enabled: !!token,
    queryFn: () => {
      const params = new URLSearchParams({
        page: String(page),
        page_size: String(pageSize),
      });
      if (search.trim()) params.set("search", search.trim());
      if (status !== "all") params.set("status", status);
      return request(token!, `/workflows/definitions/?${params}`);
    },
  });
  const workflowCountsQuery = useQuery({
    queryKey: ["workflow-registry", "counts"],
    enabled: !!token,
    queryFn: async () => {
      const countFor = async (workflowStatus?: string) => {
        const params = new URLSearchParams({ page_size: "1" });
        if (workflowStatus) params.set("status", workflowStatus);
        const data = await request(token!, `/workflows/definitions/?${params}`);
        return Number(data?.count ?? 0);
      };
      const [total, active, draft, inactive] = await Promise.all([
        countFor(),
        countFor("published"),
        countFor("draft"),
        countFor("inactive"),
      ]);
      return { total, active, draft, attention: draft + inactive };
    },
  });
  const groupsQuery = useQuery({
    queryKey: ["workflow-groups"],
    enabled: !!token,
    queryFn: () => request(token!, "/roles/?page_size=500"),
  });
  const workflows: WorkflowRecord[] =
    workflowsQuery.data?.results ?? workflowsQuery.data ?? [];
  const groups: WorkflowRecord[] =
    groupsQuery.data?.results ?? groupsQuery.data ?? [];
  const filteredGroups = useMemo(
    () =>
      groups.filter((group) =>
        `${group.display_name || ""} ${group.name || ""}`
          .toLowerCase()
          .includes(roleSearch.toLowerCase()),
      ),
    [groups, roleSearch],
  );
  const totalWorkflows = Number(workflowsQuery.data?.count ?? workflows.length);
  const counts = workflowCountsQuery.data ?? {
    total: totalWorkflows,
    active: 0,
    draft: 0,
    attention: 0,
  };

  const beginNew = () => {
    setSelectedDocument(documents[0]);
    setForm(blankForm(documents[0]));
    setApprovalSteps([{ name: "Initial Review", approval_group: "" }]);
    setRoutingRules([]);
    setEditing(null);
    setStep(0);
    setRoleSearch("");
    setOpen(true);
  };
  const beginEdit = (workflow: WorkflowRecord) => {
    const binding = workflow.entity_bindings?.[0];
    const document =
      documents.find((item) => item.type === workflow.entity_type) ||
      documents[0];
    const nodes = (workflow.nodes || [])
      .filter((item: WorkflowRecord) =>
        ["approval", "review", "task"].includes(item.node_type),
      )
      .sort(
        (a: WorkflowRecord, b: WorkflowRecord) => a.step_order - b.step_order,
      );
    setSelectedDocument({
      ...document,
      slug: binding?.module_slug || document.slug,
      label: binding?.entity_label || document.label,
      route: binding?.route_path || document.route,
    });
    setForm({
      name: workflow.name,
      code: workflow.code,
      description: workflow.description || "",
      trigger_event: workflow.trigger_event,
    });
    setApprovalSteps(
      nodes.length
        ? nodes.map((node: WorkflowRecord) => ({
            id: node.id,
            name: node.name,
            approval_group: node.approval_group
              ? String(node.approval_group)
              : "",
            assigned_user: node.assigned_user ? String(node.assigned_user) : "",
            approval_mode: node.approval_mode || "single",
            required_approvals: node.required_approvals || 1,
          }))
        : [{ name: "Initial Review", approval_group: "" }],
    );
    setRoutingRules(
      (workflow.transitions || [])
        .filter(
          (route: WorkflowRecord) =>
            route.condition_operator && route.condition_operator !== "always",
        )
        .map((route: WorkflowRecord) => ({
          id: route.id,
          from: nodes.findIndex(
            (node: WorkflowRecord) => node.id === route.from_node,
          ),
          to: nodes.findIndex(
            (node: WorkflowRecord) => node.id === route.to_node,
          ),
          name: route.name,
          field: route.condition_field,
          operator: route.condition_operator,
          value: route.condition_value || "",
        }))
        .filter((rule: RoutingRule) => rule.from >= 0 && rule.to >= 0),
    );
    setEditing(workflow);
    setStep(0);
    setRoleSearch("");
    setOpen(true);
  };
  const save = useMutation<unknown, Error, boolean>({
    mutationFn: async (publish) => {
      const payload = {
        code: form.code,
        name: form.name,
        description: form.description,
        entity_type: selectedDocument.type,
        trigger_event: form.trigger_event,
        scope: "document",
        status: "draft",
        is_active: false,
      };
      const workflow = editing
        ? await request(
            token!,
            `/workflows/definitions/${editing.id}/`,
            "PATCH",
            payload,
          )
        : await request(token!, "/workflows/definitions/", "POST", payload);
      const binding = editing?.entity_bindings?.[0];
      const bindingPayload = {
        workflow: workflow.id,
        module_slug: selectedDocument.slug,
        entity_type: selectedDocument.type,
        entity_label: selectedDocument.label,
        route_path: selectedDocument.route,
        api_base_path: "",
        trigger_events: [form.trigger_event],
        is_primary: true,
        is_active: true,
      };
      if (binding)
        await request(
          token!,
          `/workflows/entity-bindings/${binding.id}/`,
          "PATCH",
          bindingPayload,
        );
      else
        await request(
          token!,
          "/workflows/entity-bindings/",
          "POST",
          bindingPayload,
        );
      const nodes = await Promise.all(
        approvalSteps.map(async (approvalStep, index) => {
          const nodePayload = {
            workflow: workflow.id,
            code: `${
              approvalStep.name
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, "-")
                .replace(/(^-|-$)/g, "") || "approval"
            }-${index + 1}`,
            name: approvalStep.name,
            node_type: "approval",
            step_order: index + 1,
            is_initial: index === 0,
            approval_group: approvalStep.approval_group
              ? Number(approvalStep.approval_group)
              : null,
            assigned_user: approvalStep.assigned_user
              ? Number(approvalStep.assigned_user)
              : null,
            approval_mode: approvalStep.assigned_user
              ? "single"
              : approvalStep.approval_mode || "single",
            required_approvals: approvalStep.required_approvals || 1,
            min_amount: 0,
            notify_dashboard: true,
            allow_quick_action: true,
            sla_hours: 0,
            is_active: true,
          };
          return approvalStep.id
            ? request(
                token!,
                `/workflows/nodes/${approvalStep.id}/`,
                "PATCH",
                nodePayload,
              )
            : request(token!, "/workflows/nodes/", "POST", nodePayload);
        }),
      );
      const currentTransitions = editing?.transitions || [];
      await Promise.all(
        nodes.slice(0, -1).map((node: WorkflowRecord, index: number) => {
          const nextNode = nodes[index + 1];
          const exists = currentTransitions.some(
            (route: WorkflowRecord) =>
              route.from_node === node.id && route.to_node === nextNode.id,
          );
          return exists
            ? Promise.resolve()
            : request(token!, "/workflows/transitions/", "POST", {
                workflow: workflow.id,
                from_node: node.id,
                to_node: nextNode.id,
                name: `Continue to ${nextNode.name}`,
                transition_key: `step-${index + 2}`,
                decision: "approve",
                priority: index + 1,
                is_default: true,
                condition_operator: "always",
                is_active: true,
              });
        }),
      );
      const savedConditionIds = new Set(
        routingRules.filter((rule) => rule.id).map((rule) => rule.id),
      );
      await Promise.all(
        currentTransitions
          .filter(
            (route: WorkflowRecord) =>
              route.condition_operator !== "always" &&
              !savedConditionIds.has(route.id),
          )
          .map((route: WorkflowRecord) =>
            request(token!, `/workflows/transitions/${route.id}/`, "DELETE"),
          ),
      );
      const removedNodeIds = (editing?.nodes || [])
        .filter(
          (node: WorkflowRecord) =>
            ["approval", "review", "task"].includes(node.node_type) &&
            !approvalSteps.some((approvalStep) => approvalStep.id === node.id),
        )
        .map((node: WorkflowRecord) => node.id);
      await Promise.all(
        removedNodeIds.map((nodeId: number) =>
          request(token!, `/workflows/nodes/${nodeId}/`, "DELETE"),
        ),
      );
      await Promise.all(
        routingRules
          .filter((rule) => nodes[rule.from] && nodes[rule.to])
          .map((rule, index) => {
            const routePayload = {
              workflow: workflow.id,
              from_node: nodes[rule.from].id,
              to_node: nodes[rule.to].id,
              name: rule.name || `Conditional route to ${nodes[rule.to].name}`,
              transition_key: `condition-${rule.from + 1}-${rule.to + 1}-${index + 1}`,
              decision: "approve",
              priority: index + 1,
              is_default: false,
              condition_field: rule.field,
              condition_operator: rule.operator,
              condition_value: rule.value,
              is_active: true,
            };
            return rule.id
              ? request(
                  token!,
                  `/workflows/transitions/${rule.id}/`,
                  "PATCH",
                  routePayload,
                )
              : request(
                  token!,
                  "/workflows/transitions/",
                  "POST",
                  routePayload,
                );
          }),
      );
      if (publish)
        await request(
          token!,
          `/workflows/definitions/${workflow.id}/publish/`,
          "POST",
        );
      return workflow;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["workflow-registry"] });
      toast({ title: "Workflow saved" });
      setOpen(false);
    },
    onError: (error) =>
      toast({
        title: "Workflow could not be saved",
        description: error.message,
        variant: "destructive",
      }),
  });
  const action = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      request(token!, `/workflows/definitions/${id}/${name}/`, "POST"),
    onSuccess: (result, variables) => {
      queryClient.invalidateQueries({ queryKey: ["workflow-registry"] });
      if (variables.name === "duplicate") beginEdit(result);
      else toast({ title: "Workflow updated" });
    },
    onError: (error: Error) =>
      toast({
        title: "Workflow action failed",
        description: error.message,
        variant: "destructive",
      }),
  });
  const chooseDocument = (type: string) => {
    const next = documents.find((item) => item.type === type) || documents[0];
    setSelectedDocument(next);
    if (!editing) setForm(blankForm(next));
  };

  return (
    <ERPListingScope>
      {
        <div className="space-y-5 p-6">
          <div className="flex flex-col gap-4 border-b pb-5 md:flex-row md:items-end md:justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[.16em] text-primary">
                <Workflow className="h-4 w-4" /> Platform Administration
              </div>
              <ERPPageTitle className="mt-1 text-3xl font-semibold">Workflow Center</ERPPageTitle>
              <p className="mt-1 text-sm text-muted-foreground">
                Configure reusable approval routes for ERP documents and
                activate forwarding from supported record pages.
              </p>
            </div>
            <ERPListingActions>
              <Button onClick={beginNew}>
                <Plus className="mr-2 h-4 w-4" />
                New Workflow
              </Button>
            </ERPListingActions>
          </div>
          <ERPToolbarDock />
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ["Total Workflows", counts.total],
              ["Published", counts.active],
              ["Drafts", counts.draft],
              ["Require Attention", counts.attention],
            ].map(([label, count]) => (
              <Card key={String(label)}>
                <CardContent className="p-4">
                  <div className="text-2xl font-semibold">{count}</div>
                  <div className="text-sm text-muted-foreground">{label}</div>
                </CardContent>
              </Card>
            ))}
          </div>
          <Card>
            <CardContent className="p-0">
              <ERPFilterBar
                searchSlot={
                  <div className="relative flex-1">
                    <Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" />
                    <Input
                      className="pl-9"
                      placeholder="Search workflows"
                      value={search}
                      onChange={(event) => {
                        setSearch(event.target.value);
                        setPage(1);
                      }}
                    />
                  </div>
                }
                filterSlot={
                  <>
                    {" "}
                    <></>
                    <Select
                      value={status}
                      onValueChange={(value) => {
                        setStatus(value);
                        setPage(1);
                      }}
                    >
                      <SelectTrigger className="w-full md:w-44">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">All statuses</SelectItem>
                        <SelectItem value="published">Published</SelectItem>
                        <SelectItem value="draft">Draft</SelectItem>
                        <SelectItem value="inactive">Inactive</SelectItem>
                        <SelectItem value="archived">Archived</SelectItem>
                      </SelectContent>
                    </Select>{" "}
                  </>
                }
              />
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Workflow</TableHead>
                    <TableHead>Module</TableHead>
                    <TableHead>Document Type</TableHead>
                    <TableHead>Version</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Steps</TableHead>
                    <TableHead>Updated</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {workflows.map((workflow) => (
                    <TableRow key={workflow.id}>
                      <TableCell className="font-medium">
                        {workflow.name}
                      </TableCell>
                      <TableCell>
                        {workflow.entity_bindings?.[0]?.module_slug || "-"}
                      </TableCell>
                      <TableCell>
                        {workflow.entity_bindings?.[0]?.entity_label ||
                          workflow.entity_type}
                      </TableCell>
                      <TableCell>
                        {workflow.version ||
                          `${workflow.version_major || 1}.${workflow.version_minor || 0}`}
                      </TableCell>
                      <TableCell>
                        <span className="rounded-full border px-2 py-1 text-xs capitalize">
                          {workflow.status || "published"}
                        </span>
                      </TableCell>
                      <TableCell>{workflow.nodes?.length || 0}</TableCell>
                      <TableCell>
                        {new Date(workflow.updated_at).toLocaleDateString()}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-1">
                          <Button
                            size="icon"
                            variant="ghost"
                            title={
                              workflow.status === "published"
                                ? "Create draft revision"
                                : "Edit workflow"
                            }
                            onClick={() =>
                              workflow.status === "published"
                                ? action.mutate({
                                    id: workflow.id,
                                    name: "duplicate",
                                  })
                                : beginEdit(workflow)
                            }
                          >
                            {workflow.status === "published" ? (
                              <Copy className="h-4 w-4" />
                            ) : (
                              <Pencil className="h-4 w-4" />
                            )}
                          </Button>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button size="icon" variant="ghost">
                                <MoreHorizontal className="h-4 w-4" />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              {workflow.status !== "published" &&
                              workflow.status !== "archived" ? (
                                <DropdownMenuItem
                                  onSelect={() => beginEdit(workflow)}
                                >
                                  Edit draft
                                </DropdownMenuItem>
                              ) : null}
                              {workflow.status !== "published" &&
                              workflow.status !== "archived" ? (
                                <DropdownMenuItem
                                  onSelect={() =>
                                    action.mutate({
                                      id: workflow.id,
                                      name: "validate",
                                    })
                                  }
                                >
                                  Validate configuration
                                </DropdownMenuItem>
                              ) : null}
                              {workflow.status !== "published" &&
                              workflow.status !== "archived" ? (
                                <DropdownMenuItem
                                  onSelect={() =>
                                    action.mutate({
                                      id: workflow.id,
                                      name: "publish",
                                    })
                                  }
                                >
                                  Publish workflow
                                </DropdownMenuItem>
                              ) : null}
                              {workflow.status === "published" ? (
                                <DropdownMenuItem
                                  onSelect={() =>
                                    action.mutate({
                                      id: workflow.id,
                                      name: "deactivate",
                                    })
                                  }
                                >
                                  Deactivate
                                </DropdownMenuItem>
                              ) : null}
                              <DropdownMenuSeparator />
                              <DropdownMenuItem
                                className="text-destructive"
                                onSelect={() =>
                                  action.mutate({
                                    id: workflow.id,
                                    name: "archive",
                                  })
                                }
                              >
                                Archive workflow
                              </DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                  {!workflowsQuery.isLoading && !workflows.length ? (
                    <TableRow>
                      <TableCell
                        colSpan={8}
                        className="py-14 text-center text-muted-foreground"
                      >
                        No workflows match these filters.
                      </TableCell>
                    </TableRow>
                  ) : null}
                </TableBody>
              </Table>
              <ListingPagination
                page={page}
                pageSize={pageSize}
                totalCount={totalWorkflows}
                onPage={setPage}
                onPageSize={setPageSize}
              />
            </CardContent>
          </Card>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
              <DialogHeader>
                <DialogTitle>
                  {editing
                    ? `Edit ${editing.status === "draft" ? "Draft" : "Workflow"}`
                    : "Create Workflow"}
                  : {wizardSteps[step]}
                </DialogTitle>
              </DialogHeader>
              <div className="flex items-center gap-1 overflow-x-auto border-b pb-4">
                {wizardSteps.map((label, index) => (
                  <button
                    key={label}
                    type="button"
                    onClick={() => index <= step && setStep(index)}
                    className={`shrink-0 rounded-full px-3 py-2 text-xs ${index === step ? "bg-primary text-primary-foreground" : index < step ? "bg-primary/10 text-primary" : "text-muted-foreground"}`}
                  >
                    {index + 1}. {label}
                  </button>
                ))}
              </div>
              {step === 0 ? (
                <div className="space-y-4">
                  <p className="text-sm text-muted-foreground">
                    Select a document type. Its published workflow enables the
                    reusable forward-for-approval action wherever that
                    document’s record page supports it.
                  </p>
                  <div className="grid max-h-[48vh] gap-3 overflow-y-auto pr-1 sm:grid-cols-2">
                    {documents.map((item) => (
                      <button
                        key={item.type}
                        type="button"
                        onClick={() => chooseDocument(item.type)}
                        className={`rounded-xl border p-4 text-left ${selectedDocument.type === item.type ? "border-primary bg-primary/5" : "hover:bg-muted/50"}`}
                      >
                        <div className="text-xs uppercase text-muted-foreground">
                          {item.module}
                        </div>
                        <div className="mt-1 font-medium">{item.label}</div>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {item.route}
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
              {step === 1 ? (
                <div className="grid gap-4">
                  <div>
                    <Label>Workflow Name</Label>
                    <Input
                      value={form.name}
                      onChange={(event) =>
                        setForm({ ...form, name: event.target.value })
                      }
                    />
                  </div>
                  <div>
                    <Label>Description</Label>
                    <Textarea
                      value={form.description}
                      onChange={(event) =>
                        setForm({ ...form, description: event.target.value })
                      }
                    />
                  </div>
                  <div className="grid gap-4 md:grid-cols-2">
                    <div>
                      <Label>Document</Label>
                      <Input value={selectedDocument.label} disabled />
                    </div>
                    <div>
                      <Label>Trigger Event</Label>
                      <Select
                        value={form.trigger_event}
                        onValueChange={(value) =>
                          setForm({ ...form, trigger_event: value })
                        }
                      >
                        <SelectTrigger>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="submit">Submit</SelectItem>
                          <SelectItem value="complete">Complete</SelectItem>
                          <SelectItem value="post">Post</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                </div>
              ) : null}
              {step === 2 ? (
                <div className="grid gap-4">
                  <div className="flex items-center justify-between">
                    <p className="text-sm text-muted-foreground">
                      Add each ordered approval step. Roles can be searched and
                      scrolled even in large role libraries.
                    </p>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        setApprovalSteps([
                          ...approvalSteps,
                          {
                            name: `Approval Step ${approvalSteps.length + 1}`,
                            approval_group: "",
                          },
                        ])
                      }
                    >
                      <Plus className="mr-1 h-4 w-4" />
                      Add step
                    </Button>
                  </div>
                  {approvalSteps.map((approvalStep, index) => (
                    <div
                      key={approvalStep.id || index}
                      className="grid gap-3 rounded-lg border p-4 md:grid-cols-[auto_1fr_1fr_auto]"
                    >
                      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-primary/10 font-semibold text-primary">
                        {index + 1}
                      </div>
                      <div>
                        <Label>Step Name</Label>
                        <Input
                          value={approvalStep.name}
                          onChange={(event) =>
                            setApprovalSteps(
                              approvalSteps.map((item, itemIndex) =>
                                itemIndex === index
                                  ? { ...item, name: event.target.value }
                                  : item,
                              ),
                            )
                          }
                        />
                      </div>
                      <div>
                        <Label>Approver Role / Committee</Label>
                        <Select
                          value={approvalStep.approval_group}
                          onValueChange={(value) =>
                            setApprovalSteps(
                              approvalSteps.map((item, itemIndex) =>
                                itemIndex === index
                                  ? {
                                      ...item,
                                      approval_group: value,
                                      assigned_user: "",
                                    }
                                  : item,
                              ),
                            )
                          }
                        >
                          <SelectTrigger>
                            <SelectValue placeholder="Search and select role" />
                          </SelectTrigger>
                          <SelectContent className="max-h-[22rem]">
                            <div className="sticky top-0 bg-popover p-2">
                              <Input
                                value={roleSearch}
                                onChange={(event) =>
                                  setRoleSearch(event.target.value)
                                }
                                placeholder="Search roles..."
                              />
                            </div>
                            <div className="max-h-64 overflow-y-auto">
                              {filteredGroups.map((group) => (
                                <SelectItem
                                  key={group.id}
                                  value={String(group.id)}
                                >
                                  {group.display_name || group.name}
                                </SelectItem>
                              ))}
                            </div>
                          </SelectContent>
                        </Select>
                      </div>
                      {selectedDocument.slug === "records" && (
                        <div className="space-y-3 md:col-span-2">
                          <SearchChoice
                            kind="user"
                            label={`Assigned officer for step ${index + 1} (or choose a role)`}
                            value={approvalStep.assigned_user}
                            onChange={(value) =>
                              setApprovalSteps(
                                approvalSteps.map((item, i) =>
                                  i === index
                                    ? {
                                        ...item,
                                        assigned_user: value,
                                        approval_group: value
                                          ? ""
                                          : item.approval_group,
                                        approval_mode: value
                                          ? "single"
                                          : item.approval_mode,
                                      }
                                    : item,
                                ),
                              )
                            }
                          />
                          {!approvalStep.assigned_user && (
                            <div>
                              <Label>Approval requirement</Label>
                              <Select
                                value={approvalStep.approval_mode || "single"}
                                onValueChange={(value) =>
                                  setApprovalSteps(
                                    approvalSteps.map((item, i) =>
                                      i === index
                                        ? {
                                            ...item,
                                            approval_mode: value,
                                            required_approvals:
                                              item.required_approvals || 1,
                                          }
                                        : item,
                                    ),
                                  )
                                }
                              >
                                <SelectTrigger
                                  aria-label={`Approval requirement for step ${index + 1}`}
                                >
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value="single">
                                    One approver
                                  </SelectItem>
                                  <SelectItem value="any_one">
                                    Any one group member
                                  </SelectItem>
                                  <SelectItem value="all_members">
                                    Every group member
                                  </SelectItem>
                                  <SelectItem value="quorum">
                                    A specified number of group members
                                  </SelectItem>
                                </SelectContent>
                              </Select>
                              {approvalStep.approval_mode === "quorum" && (
                                <label className="mt-2 grid gap-1 text-sm">
                                  Required distinct approvals
                                  <Input
                                    type="number"
                                    min="1"
                                    value={approvalStep.required_approvals || 1}
                                    onChange={(event) =>
                                      setApprovalSteps(
                                        approvalSteps.map((item, i) =>
                                          i === index
                                            ? {
                                                ...item,
                                                required_approvals: Number(
                                                  event.target.value,
                                                ),
                                              }
                                            : item,
                                        ),
                                      )
                                    }
                                  />
                                </label>
                              )}
                              <p className="mt-2 text-xs text-muted-foreground">
                                Group members review the same pinned version.
                                The next stage waits for every member or the
                                configured vote count. Distinct workflow
                                branches that split and rejoin are not
                                supported.
                              </p>
                            </div>
                          )}
                        </div>
                      )}
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="self-end text-destructive"
                        disabled={approvalSteps.length === 1}
                        onClick={() =>
                          setApprovalSteps(
                            approvalSteps.filter(
                              (_, itemIndex) => itemIndex !== index,
                            ),
                          )
                        }
                      >
                        Remove
                      </Button>
                    </div>
                  ))}
                </div>
              ) : null}
              {step === 3 ? (
                <div className="space-y-5">
                  <div className="rounded-xl border bg-muted/20 p-4">
                    <div className="font-medium">How routing works</div>
                    <p className="mt-1 text-sm text-muted-foreground">
                      Every step continues to the next step by default. Add a
                      condition to route a matching record to a later step
                      first; if it does not match, the normal route continues.
                    </p>
                  </div>
                  <div className="rounded-xl border p-4">
                    <div className="mb-3 font-medium">
                      Available condition fields
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {conditionFields.map((field) => (
                        <div
                          key={field.value}
                          className="rounded-md border bg-background p-2"
                        >
                          <div className="text-sm font-medium">
                            {field.label}
                          </div>
                          <div className="font-mono text-xs text-primary">
                            {field.value}
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            {field.description}
                          </div>
                        </div>
                      ))}
                    </div>
                    <div className="mt-3 text-xs text-muted-foreground">
                      Operators:{" "}
                      {conditionOperators
                        .map((operator) => operator.label)
                        .join(", ")}
                      .
                    </div>
                  </div>
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="font-medium">Conditional branches</div>
                      <p className="text-sm text-muted-foreground">
                        Use these to skip or escalate to a later approval step.
                      </p>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={approvalSteps.length < 2}
                      onClick={() =>
                        setRoutingRules([
                          ...routingRules,
                          {
                            from: 0,
                            to: 1,
                            name: "",
                            field: "context.total_amount",
                            operator: "gte",
                            value: "",
                          },
                        ])
                      }
                    >
                      <Plus className="mr-1 h-4 w-4" />
                      Add condition
                    </Button>
                  </div>
                  {routingRules.length ? (
                    routingRules.map((rule, index) => (
                      <div
                        key={rule.id || `new-${index}`}
                        className="grid gap-3 rounded-xl border p-4 md:grid-cols-2"
                      >
                        <div>
                          <Label>From step</Label>
                          <Select
                            value={String(rule.from)}
                            onValueChange={(value) =>
                              setRoutingRules(
                                routingRules.map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, from: Number(value) }
                                    : item,
                                ),
                              )
                            }
                          >
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {approvalSteps.map((item, itemIndex) => (
                                <SelectItem
                                  key={itemIndex}
                                  value={String(itemIndex)}
                                >
                                  {itemIndex + 1}. {item.name}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        <div>
                          <Label>Route to step</Label>
                          <Select
                            value={String(rule.to)}
                            onValueChange={(value) =>
                              setRoutingRules(
                                routingRules.map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, to: Number(value) }
                                    : item,
                                ),
                              )
                            }
                          >
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {approvalSteps.map((item, itemIndex) => (
                                <SelectItem
                                  key={itemIndex}
                                  value={String(itemIndex)}
                                  disabled={itemIndex <= rule.from}
                                >
                                  {itemIndex + 1}. {item.name}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        <div>
                          <Label>Field</Label>
                          <Select
                            value={rule.field}
                            onValueChange={(value) =>
                              setRoutingRules(
                                routingRules.map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, field: value }
                                    : item,
                                ),
                              )
                            }
                          >
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {conditionFields.map((field) => (
                                <SelectItem
                                  key={field.value}
                                  value={field.value}
                                >
                                  {field.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        <div>
                          <Label>Operator</Label>
                          <Select
                            value={rule.operator}
                            onValueChange={(value) =>
                              setRoutingRules(
                                routingRules.map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, operator: value }
                                    : item,
                                ),
                              )
                            }
                          >
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {conditionOperators.map((operator) => (
                                <SelectItem
                                  key={operator.value}
                                  value={operator.value}
                                >
                                  {operator.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        <div>
                          <Label>Comparison value</Label>
                          <Input
                            disabled={["is_true", "is_false"].includes(
                              rule.operator,
                            )}
                            value={rule.value}
                            onChange={(event) =>
                              setRoutingRules(
                                routingRules.map((item, itemIndex) =>
                                  itemIndex === index
                                    ? { ...item, value: event.target.value }
                                    : item,
                                ),
                              )
                            }
                            placeholder={
                              rule.operator === "in" ? "draft,pending" : "50000"
                            }
                          />
                        </div>
                        <div className="flex items-end justify-between gap-3">
                          <div>
                            <Label>Route label</Label>
                            <Input
                              value={rule.name}
                              onChange={(event) =>
                                setRoutingRules(
                                  routingRules.map((item, itemIndex) =>
                                    itemIndex === index
                                      ? { ...item, name: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                              placeholder="High value escalation"
                            />
                          </div>
                          <Button
                            type="button"
                            variant="ghost"
                            className="text-destructive"
                            onClick={() =>
                              setRoutingRules(
                                routingRules.filter(
                                  (_, itemIndex) => itemIndex !== index,
                                ),
                              )
                            }
                          >
                            Remove
                          </Button>
                        </div>
                      </div>
                    ))
                  ) : (
                    <div className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">
                      No conditional branches. This workflow will move through
                      every approval step in order.
                    </div>
                  )}
                </div>
              ) : null}
              {step === 4 ? (
                <div className="space-y-3 rounded-xl border p-6 text-sm">
                  <div className="font-medium">
                    In-app notifications are enabled
                  </div>
                  <p className="text-muted-foreground">
                    When a record is forwarded or moves to a new step, users in
                    the configured role receive a notification and see it in
                    Workflow Requests. Defer and resume actions remain available
                    to the current approver.
                  </p>
                </div>
              ) : null}
              {step === 5 ? (
                <div className="space-y-5">
                  <div className="rounded-xl border bg-muted/20 p-4">
                    <div className="text-xs font-semibold uppercase tracking-wide text-primary">
                      Current workflow preview
                    </div>
                    <div className="mt-1 text-lg font-semibold">
                      {form.name}
                    </div>
                    <div className="mt-1 text-sm text-muted-foreground">
                      {selectedDocument.module} / {selectedDocument.label} /
                      starts on {form.trigger_event}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-stretch gap-2">
                    {approvalSteps.map((approvalStep, index) => (
                      <div
                        key={approvalStep.id || index}
                        className="flex items-center gap-2"
                      >
                        <div className="min-w-44 rounded-xl border bg-background p-4">
                          <div className="text-xs font-semibold text-primary">
                            STEP {index + 1}
                          </div>
                          <div className="mt-1 font-medium">
                            {approvalStep.name}
                          </div>
                          <div className="mt-1 text-xs text-muted-foreground">
                            {groups.find(
                              (group) =>
                                String(group.id) ===
                                approvalStep.approval_group,
                            )?.display_name ||
                              groups.find(
                                (group) =>
                                  String(group.id) ===
                                  approvalStep.approval_group,
                              )?.name ||
                              "Role required"}
                          </div>
                        </div>
                        {index < approvalSteps.length - 1 ? (
                          <ChevronRight className="h-5 w-5 text-primary" />
                        ) : null}
                      </div>
                    ))}
                  </div>
                  <div className="rounded-xl border p-4">
                    <div className="font-medium">Conditional routes</div>
                    {routingRules.length ? (
                      <div className="mt-3 space-y-2">
                        {routingRules.map((rule, index) => (
                          <div
                            key={rule.id || index}
                            className="rounded-md bg-muted p-3 text-sm"
                          >
                            If <span className="font-mono">{rule.field}</span>{" "}
                            {conditionOperators
                              .find(
                                (operator) => operator.value === rule.operator,
                              )
                              ?.label.toLowerCase()}{" "}
                            <span className="font-semibold">
                              {rule.value || "true/false"}
                            </span>
                            , route from Step {rule.from + 1} to Step{" "}
                            {rule.to + 1}.
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="mt-2 text-sm text-muted-foreground">
                        No conditional routes. Every request follows all
                        configured steps in sequence.
                      </p>
                    )}
                  </div>
                </div>
              ) : null}
              <DialogFooter className="mt-6 flex-row justify-between sm:justify-between">
                <Button
                  variant="outline"
                  onClick={() => (step ? setStep(step - 1) : setOpen(false))}
                >
                  <ChevronLeft className="mr-1 h-4 w-4" />
                  {step ? "Back" : "Cancel"}
                </Button>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    onClick={() => save.mutate(false)}
                    disabled={save.isPending || !form.name}
                  >
                    Save Draft
                  </Button>
                  {step < wizardSteps.length - 1 ? (
                    <Button onClick={() => setStep(step + 1)}>
                      Next <ChevronRight className="ml-1 h-4 w-4" />
                    </Button>
                  ) : (
                    <Button
                      onClick={() => save.mutate(true)}
                      disabled={
                        save.isPending ||
                        approvalSteps.some(
                          (approvalStep) =>
                            !approvalStep.name ||
                            (!approvalStep.approval_group &&
                              !approvalStep.assigned_user) ||
                            (approvalStep.approval_mode === "quorum" &&
                              (!Number.isInteger(
                                approvalStep.required_approvals,
                              ) ||
                                Number(approvalStep.required_approvals) < 1)),
                        )
                      }
                    >
                      <CheckCircle2 className="mr-1 h-4 w-4" />
                      Publish
                    </Button>
                  )}
                </div>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </div>
      }
    </ERPListingScope>
  );
}
