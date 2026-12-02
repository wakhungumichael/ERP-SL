import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import { useWorkspaceTab } from "@/context/workspace-context";
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { useEffect, useRef, useState } from "react";
import { PDFPreviewDialog } from "@/components/documents/pdf-preview-dialog";
import { downloadRecord, Pick } from "@/pages/records/shared";
import {
  Bell,
  Check,
  Clock3,
  Eye,
  ExternalLink,
  Paperclip,
  RotateCcw,
  X,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearch } from "wouter";
import { useAuth } from "@/context/use-auth";
import { useToast } from "@/hooks/use-toast";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { apiErrorFromResponse, formatApiError } from "@/lib/api-errors";
import { ListingPagination } from "@/components/erp/listing/pagination";

type QueueTab =
  "requests" | "deferred" | "submitted" | "history" | "notifications";
const tabCopy: Record<
  QueueTab,
  { label: string; status?: string; scope?: string; empty: string }
> = {
  requests: {
    label: "Workflow requests",
    status: "pending",
    scope: "assigned",
    empty: "No workflow requests are waiting for your action.",
  },
  deferred: {
    label: "Deferred",
    status: "deferred",
    scope: "assigned",
    empty: "No deferred requests.",
  },
  submitted: {
    label: "My submissions",
    status: "all",
    scope: "submitted",
    empty: "You have not forwarded any workflow requests yet.",
  },
  history: {
    label: "My decisions",
    status: "all",
    scope: "decided",
    empty: "No completed workflow activity yet.",
  },
  notifications: {
    label: "Notifications",
    empty: "You have no notifications.",
  },
};

function displayWorkflowRole(role?: string | null) {
  if (!role) return role;
  // Old workflow history can contain an internal group key: tenant:<id>:<role>.
  const match = role.match(/^tenant:\d+:(.+)$/);
  return match?.[1] || role;
}

export default function WorkflowApprovals() {
  const isActive = useWorkspaceTab()?.active !== false;
  const { token } = useAuth();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const routeSearch = useSearch();
  const [tab, setTab] = useState<QueueTab>(() => {
    const initial = new URLSearchParams(routeSearch).get("tab");
    return initial && initial in tabCopy ? (initial as QueueTab) : "requests";
  });
  const [acting, setActing] = useState<number | null>(null);
  const [reviewing, setReviewing] = useState<any>(null);
  const [reviewTab, setReviewTab] = useState("summary");
  const [reviewComment, setReviewComment] = useState("");
  const [deferReason, setDeferReason] = useState("");
  const [delegateUser, setDelegateUser] = useState("");
  const [delegateSearch, setDelegateSearch] = useState("");
  const [preview, setPreview] = useState<{ name: string; url: string } | null>(
    null,
  );
  const requestedItem = new URLSearchParams(routeSearch).get("item");
  const openedItem = useRef<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const config = tabCopy[tab];
  const queue = useQuery({
    queryKey: ["workflow-approvals", tab, page, pageSize, token, requestedItem],
    enabled: !!token && isActive && tab !== "notifications",
    queryFn: async () => {
      const params = new URLSearchParams({
        status: requestedItem ? "all" : config.status || "pending",
        scope: config.scope || "assigned",
        page: String(page),
        page_size: String(pageSize),
        ...(requestedItem ? { item: requestedItem } : {}),
      });
      const response = await fetch(`/api/platform/workflows/inbox/?${params}`, {
        headers: { Authorization: `Token ${token}` },
      });
      if (!response.ok)
        throw await apiErrorFromResponse(
          response,
          "Unable to load workflow requests.",
        );
      const body = await response.json();
      return body?.data ?? body;
    },
  });
  const notifications = useQuery({
    queryKey: ["workflow-notifications", page, pageSize, token],
    enabled: !!token && isActive,
    queryFn: async () => {
      const response = await fetch(
        `/api/platform/notifications/?page=${page}&page_size=${pageSize}`,
        {
          headers: { Authorization: `Token ${token}` },
        },
      );
      if (!response.ok)
        throw await apiErrorFromResponse(
          response,
          "Unable to load notifications.",
        );
      const body = await response.json();
      return body?.data ?? body;
    },
  });
  const subject = useQuery({
    queryKey: ["workflow-subject", reviewing?.id, token],
    enabled: !!token && isActive && !!reviewing?.id,
    queryFn: async () => {
      const response = await fetch(
        `/api/platform/workflows/inbox/${reviewing.id}/subject/`,
        { headers: { Authorization: `Token ${token}` } },
      );
      if (!response.ok)
        throw await apiErrorFromResponse(
          response,
          "Unable to load workflow review details.",
        );
      const body = await response.json();
      return body?.data ?? body;
    },
  });
  const items = (queue.data?.results ?? []).filter(
    (item: any) =>
      tab !== "history" ||
      ["approved", "rejected", "completed"].includes(item.status),
  );
  useEffect(() => {
    if (
      isActive &&
      requestedItem &&
      openedItem.current !== requestedItem &&
      items.length
    ) {
      setReviewing(items[0]);
      setReviewTab("summary");
      setReviewComment("");
      setDeferReason("");
      openedItem.current = requestedItem;
    }
  }, [requestedItem, items, isActive]);
  const notificationItems = notifications.data?.results ?? [];
  const queuePagination = queue.data?.pagination ?? {
    page,
    total_pages: 1,
    total_count: items.length,
  };
  const notificationPagination = notifications.data?.pagination ?? {
    page,
    total_pages: 1,
    total_count: notificationItems.length,
  };
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["workflow-approvals"] });
    queryClient.invalidateQueries({ queryKey: ["workflow-notifications"] });
    queryClient.invalidateQueries({ queryKey: ["dashboard-widget-inbox"] });
    queryClient.invalidateQueries({ queryKey: ["workflow-subject"] });
  };
  const act = async (
    id: number,
    decision:
      "approve" | "reject" | "defer" | "resume" | "comment" | "delegate",
  ) => {
    const reason = decision === "defer" ? deferReason.trim() : "";
    if (decision === "defer" && !reason) return;
    setActing(id);
    try {
      const response = await fetch(
        `/api/platform/workflows/inbox/${id}/action/`,
        {
          method: "POST",
          headers: {
            Authorization: `Token ${token}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            decision,
            reason,
            comment: reviewComment,
            user_id: decision === "delegate" ? Number(delegateUser) : undefined,
          }),
        },
      );
      if (!response.ok)
        throw await apiErrorFromResponse(
          response,
          "The workflow action could not be completed.",
        );
      const body = await response.json();
      toast({ title: body?.message || "Workflow updated" });
      setReviewComment("");
      setDeferReason("");
      if (decision !== "comment") setReviewing(null);
      refresh();
      queryClient.invalidateQueries({ queryKey: ["records"] });
    } catch (error) {
      toast({
        title: "Workflow action failed",
        description: formatApiError(error),
        variant: "destructive",
      });
    } finally {
      setActing(null);
    }
  };
  const markRead = async (id?: number) => {
    try {
      const response = await fetch("/api/platform/notifications/", {
        method: "POST",
        headers: {
          Authorization: `Token ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(
          id ? { action: "read", id } : { action: "read_all" },
        ),
      });
      if (!response.ok)
        throw await apiErrorFromResponse(
          response,
          "Unable to update the notification.",
        );
      refresh();
    } catch (error) {
      toast({
        title: "Notification update failed",
        description: formatApiError(error),
        variant: "destructive",
      });
    }
  };
  const snapshot =
    subject.data?.subject?.fields ??
    reviewing?.metadata?.context?.record_snapshot ??
    {};
  const snapshotRows = Object.entries(snapshot).filter(
    ([, value]) => value !== "" && value !== null && value !== undefined,
  );
  const subjectAttachments = Array.isArray(subject.data?.subject?.attachments)
    ? subject.data.subject.attachments
    : [];
  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 p-4 md:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="mb-2 flex items-center gap-2 text-xs font-bold uppercase tracking-[0.16em] text-primary">
            <Bell className="h-4 w-4" /> Workflow runtime
          </div>
          <ERPPageTitle className="text-3xl font-semibold tracking-tight">
            Workflow Requests
          </ERPPageTitle>
          <p className="mt-1 text-sm text-muted-foreground">
            Review records assigned to your currently selected workflow role.
            Source-module list filters do not restrict this approval queue.
          </p>
        </div>
      </div>
      <Tabs
        value={tab}
        onValueChange={(value) => {
          setTab(value as QueueTab);
          setPage(1);
        }}
      >
        <TabsList className="h-auto flex-wrap justify-start gap-1 bg-muted/60 p-1">
          {(Object.keys(tabCopy) as QueueTab[]).map((value) => (
            <TabsTrigger key={value} value={value}>
              {tabCopy[value].label}
              {value === "notifications" && notifications.data?.unread_count
                ? ` (${notifications.data.unread_count})`
                : ""}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      {tab === "notifications" ? (
        <>
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <div>
                <CardTitle>System notifications</CardTitle>
                <CardDescription>
                  Workflow assignments, decisions, and follow-up reminders.
                </CardDescription>
              </div>
              {notifications.data?.unread_count ? (
                <Button variant="outline" size="sm" onClick={() => markRead()}>
                  Mark all read
                </Button>
              ) : null}
            </CardHeader>
            <CardContent className="p-0">
              {notifications.isLoading ? (
                <div className="p-8 text-sm text-muted-foreground">
                  Loading notifications...
                </div>
              ) : notificationItems.length === 0 ? (
                <div className="p-10 text-center text-sm text-muted-foreground">
                  {config.empty}
                </div>
              ) : (
                <div className="divide-y">
                  {notificationItems.map((notice: any, index: number) => (
                    <div
                      key={notice.id}
                      className={`flex gap-3 p-5 ${notice.is_read ? "" : "bg-primary/5"}`}
                    >
                      <Bell className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold tabular-nums text-muted-foreground">
                            #{(page - 1) * pageSize + index + 1}
                          </span>
                          <p className="font-medium">{notice.title}</p>
                          {!notice.is_read && <Badge>New</Badge>}
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">
                          {notice.message}
                        </p>
                        <p className="mt-2 text-xs text-muted-foreground">
                          {new Date(notice.created_at).toLocaleString()}
                        </p>
                      </div>
                      <div className="flex shrink-0 gap-2">
                        {notice.route_path && (
                          <Link href={notice.route_path}>
                            <Button size="sm" variant="outline">
                              Open
                            </Button>
                          </Link>
                        )}
                        {!notice.is_read && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => markRead(notice.id)}
                          >
                            Read
                          </Button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
          <ListingPagination
            page={notificationPagination.page}
            pageSize={pageSize}
            totalCount={notificationPagination.total_count}
            onPage={setPage}
            onPageSize={setPageSize}
          />
        </>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Records shown</CardDescription>
                <CardTitle className="text-3xl">
                  {queuePagination.total_count}
                </CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Selected queue</CardDescription>
                <CardTitle className="text-lg">{config.label}</CardTitle>
              </CardHeader>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Unread notifications</CardDescription>
                <CardTitle className="text-3xl">
                  {notifications.data?.unread_count ?? 0}
                </CardTitle>
              </CardHeader>
            </Card>
          </div>
          <Card>
            <CardContent className="p-0">
              {queue.isLoading ? (
                <div className="p-8 text-sm text-muted-foreground">
                  Loading workflow requests...
                </div>
              ) : items.length === 0 ? (
                <div className="p-10 text-center text-sm text-muted-foreground">
                  {config.empty}
                </div>
              ) : (
                <div className="divide-y">
                  {items.map((item: any, index: number) => (
                    <div
                      key={item.id}
                      className="flex flex-col gap-4 p-5 lg:flex-row lg:items-center lg:justify-between"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold tabular-nums text-muted-foreground">
                            #{(page - 1) * pageSize + index + 1}
                          </span>
                          <h2 className="font-semibold">{item.title}</h2>
                          <Badge variant="outline">
                            {item.reference || item.entity_type}
                          </Badge>
                          <Badge
                            variant={
                              item.status === "pending"
                                ? "default"
                                : "secondary"
                            }
                          >
                            {item.status}
                          </Badge>
                        </div>
                        <p className="mt-2 text-sm text-muted-foreground">
                          {item.detail || "No additional details supplied."}
                        </p>
                        <p className="mt-2 text-xs text-muted-foreground">
                          {item.workflow_name || "Workflow"} ·{" "}
                          {displayWorkflowRole(item.assigned_group_name) ||
                            item.assigned_user_name ||
                            "Assigned approver"}
                          {item.defer_reason
                            ? ` · Deferred: ${item.defer_reason}`
                            : ""}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setReviewing(item);
                            setReviewTab("summary");
                            setReviewComment("");
                            setDeferReason("");
                          }}
                        >
                          <Eye className="mr-1 h-3.5 w-3.5" />
                          Review
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
          <ListingPagination
            page={queuePagination.page}
            pageSize={pageSize}
            totalCount={queuePagination.total_count}
            onPage={setPage}
            onPageSize={setPageSize}
          />
        </>
      )}
      <PDFPreviewDialog
        title={preview?.name || "Review evidence"}
        url={preview?.url || ""}
        token={token}
        open={!!preview && isActive}
        onOpenChange={(open) => {
          if (!open) setPreview(null);
        }}
        onDownload={() => {
          if (preview)
            void downloadRecord(token, preview.url, preview.name).catch(
              (error) =>
                toast({
                  title: "Download failed",
                  description: error.message,
                  variant: "destructive",
                }),
            );
        }}
      />
      <Dialog
        open={!!reviewing && isActive}
        onOpenChange={(open) => !open && setReviewing(null)}
      >
        <DialogContent className="max-h-[90dvh] max-w-4xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {reviewing?.reference || reviewing?.title || "Workflow request"}
            </DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            {reviewing?.detail || "No additional details supplied."}
          </p>
          {subject.isError && (
            <p role="alert" className="text-sm text-destructive">
              {subject.error.message}{" "}
              <Button variant="outline" onClick={() => subject.refetch()}>
                Retry review details
              </Button>
            </p>
          )}
          {subject.data?.records_review && (
            <p className="text-sm" role="status">
              Approvals recorded: {subject.data.records_review.votes} /{" "}
              {subject.data.records_review.required}. Decisions apply to the
              version shown below.
            </p>
          )}
          <Tabs value={reviewTab} onValueChange={setReviewTab}>
            <TabsList className="grid w-full grid-cols-3">
              <TabsTrigger value="summary">Summary</TabsTrigger>
              <TabsTrigger value="history">History</TabsTrigger>
              <TabsTrigger value="comments">Comments</TabsTrigger>
            </TabsList>
            {reviewTab === "summary" ? (
              <div className="mt-4 space-y-4">
                <div className="grid gap-3 rounded-lg border bg-muted/30 p-3 sm:grid-cols-2">
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Current approval stage
                    </div>
                    <div className="mt-1 font-medium">
                      {subject.data?.current_stage ||
                        reviewing?.workflow_name ||
                        "Workflow review"}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      Approver role
                    </div>
                    <div className="mt-1 font-medium">
                      {displayWorkflowRole(subject.data?.current_role) ||
                        displayWorkflowRole(reviewing?.assigned_group_name) ||
                        reviewing?.assigned_user_name ||
                        "Unassigned"}
                    </div>
                  </div>
                </div>
                {subject.isLoading ? (
                  <div className="rounded-lg border border-dashed p-5 text-sm text-muted-foreground">
                    Loading current record details...
                  </div>
                ) : null}
                {snapshotRows.length ? (
                  <div className="grid gap-3 sm:grid-cols-2">
                    {snapshotRows.map(([key, value]) => (
                      <div key={key} className="rounded-lg border p-3">
                        <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          {key.replace(/_/g, " ")}
                        </div>
                        <div className="mt-1 font-medium">{String(value)}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed p-5 text-sm text-muted-foreground">
                    This older request has no saved document snapshot. You can
                    still review its workflow history and take a decision.
                  </div>
                )}
                {subjectAttachments.length ? (
                  <div className="rounded-lg border border-primary/20 bg-primary/5 p-3">
                    <div className="flex items-center gap-2 text-sm font-medium">
                      <Paperclip className="h-4 w-4 text-primary" /> Evidence
                      attachments
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {subjectAttachments.map(
                        (attachment: any, index: number) =>
                          attachment.authenticated ? (
                            <div
                              key={`${attachment.url}-${index}`}
                              className="flex flex-wrap items-center gap-2"
                            >
                              <span className="text-sm">
                                Version {attachment.version}: {attachment.name}
                              </span>
                              {attachment.name
                                ?.toLowerCase()
                                .endsWith(".pdf") && (
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="outline"
                                  onClick={() => setPreview(attachment)}
                                >
                                  Preview submitted PDF
                                </Button>
                              )}
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={async () => {
                                  try {
                                    await downloadRecord(
                                      token,
                                      attachment.url,
                                      attachment.name,
                                    );
                                  } catch (error) {
                                    toast({
                                      title: "Evidence unavailable",
                                      description: (error as Error).message,
                                      variant: "destructive",
                                    });
                                  }
                                }}
                              >
                                Download submitted file
                              </Button>
                            </div>
                          ) : (
                            <a
                              key={`${attachment.url}-${index}`}
                              href={attachment.url}
                              target="_blank"
                              rel="noreferrer"
                            >
                              <Button type="button" size="sm" variant="outline">
                                <ExternalLink className="mr-1 h-3.5 w-3.5" />
                                {attachment.name ||
                                  attachment.label ||
                                  "View evidence"}
                              </Button>
                            </a>
                          ),
                      )}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}
            {reviewTab === "history" ? (
              <div className="mt-4 space-y-3">
                {(subject.data?.workflow_history || []).length ? (
                  (subject.data.workflow_history as any[]).map(
                    (event, index) => (
                      <div
                        key={`${event.at}-${index}`}
                        className="rounded-lg border p-3"
                      >
                        <div className="flex justify-between gap-3">
                          <span className="font-medium capitalize">
                            {event.action}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {event.at
                              ? new Date(event.at).toLocaleString()
                              : ""}
                          </span>
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">
                          {event.actor}
                          {event.role
                            ? ` · ${displayWorkflowRole(event.role)}`
                            : ""}
                          {event.stage ? ` · ${event.stage}` : ""}
                        </p>
                        {event.comment ? (
                          <p className="mt-2 text-sm">{event.comment}</p>
                        ) : null}
                      </div>
                    ),
                  )
                ) : (
                  <div className="rounded-lg border border-dashed p-5 text-sm text-muted-foreground">
                    No workflow activity has been recorded yet.
                  </div>
                )}
              </div>
            ) : null}
            {reviewTab === "comments" ? (
              <div className="mt-4 space-y-4">
                <div className="space-y-3">
                  {(subject.data?.workflow_history || []).filter(
                    (event: any) => event.comment,
                  ).length ? (
                    (subject.data.workflow_history as any[])
                      .filter((event) => event.comment)
                      .map((event, index) => (
                        <div
                          key={`${event.at}-${index}`}
                          className="rounded-lg border p-3"
                        >
                          <p className="text-sm">{event.comment}</p>
                          <p className="mt-2 text-xs text-muted-foreground">
                            {event.actor} ·{" "}
                            {event.at
                              ? new Date(event.at).toLocaleString()
                              : ""}
                          </p>
                        </div>
                      ))
                  ) : (
                    <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
                      No comments have been added yet.
                    </p>
                  )}
                </div>
                <Textarea
                  value={reviewComment}
                  onChange={(event) => setReviewComment(event.target.value)}
                  placeholder="Add a comment for the next approver or audit trail..."
                />
                <div className="flex justify-end">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => act(reviewing.id, "comment")}
                    disabled={!reviewComment.trim() || acting === reviewing.id}
                  >
                    Add comment
                  </Button>
                </div>
                {subject.data?.records_review?.can_delegate &&
                  reviewing?.status === "pending" &&
                  tab === "requests" && (
                    <div className="space-y-2 rounded-lg border p-3">
                      <Input
                        aria-label="Search delegation officer"
                        placeholder="Search officer by name"
                        value={delegateSearch}
                        onChange={(event) =>
                          setDelegateSearch(event.target.value)
                        }
                      />
                      <Pick
                        label="Delegate to officer"
                        value={delegateUser}
                        onChange={setDelegateUser}
                        choices={(subject.data.records_review.users || [])
                          .filter((item: { label: string }) =>
                            item.label
                              .toLowerCase()
                              .includes(delegateSearch.toLowerCase()),
                          )
                          .map((item: { id: number; label: string }) => ({
                            value: item.id,
                            label: item.label,
                          }))}
                      />
                      <p className="text-sm text-muted-foreground">
                        Explain the delegation in the comment above. Only an
                        unvoted single-approval stage can be delegated.
                      </p>
                      <Button
                        variant="outline"
                        disabled={
                          !delegateUser ||
                          !reviewComment.trim() ||
                          acting === reviewing.id
                        }
                        onClick={() => act(reviewing.id, "delegate")}
                      >
                        Delegate review
                      </Button>
                    </div>
                  )}
              </div>
            ) : null}
          </Tabs>
          {reviewing?.status === "pending" && tab === "requests" ? (
            <div className="flex flex-wrap justify-end gap-2 border-t pt-4">
              <label className="mb-2 w-full space-y-1 text-sm">
                <span>Reason for deferring (required to defer)</span>
                <Textarea
                  aria-label="Reason for deferring"
                  value={deferReason}
                  onChange={(event) => setDeferReason(event.target.value)}
                />
              </label>
              <Button
                onClick={() => act(reviewing.id, "approve")}
                disabled={
                  acting === reviewing.id ||
                  subject.isLoading ||
                  subject.isError
                }
              >
                <Check className="mr-1 h-3.5 w-3.5" />
                Approve
              </Button>
              <Button
                variant="outline"
                onClick={() => act(reviewing.id, "defer")}
                disabled={
                  !deferReason.trim() ||
                  acting === reviewing.id ||
                  subject.isLoading ||
                  subject.isError
                }
              >
                <Clock3 className="mr-1 h-3.5 w-3.5" />
                Defer
              </Button>
              <Button
                variant="outline"
                className="text-destructive"
                onClick={() => act(reviewing.id, "reject")}
                disabled={
                  acting === reviewing.id ||
                  subject.isLoading ||
                  subject.isError
                }
              >
                <X className="mr-1 h-3.5 w-3.5" />
                Reject
              </Button>
            </div>
          ) : null}
          {reviewing?.status === "deferred" ? (
            <div className="flex justify-end border-t pt-4">
              <Button
                onClick={() => act(reviewing.id, "resume")}
                disabled={
                  acting === reviewing.id ||
                  subject.isLoading ||
                  subject.isError
                }
              >
                <RotateCcw className="mr-1 h-3.5 w-3.5" />
                Resume
              </Button>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}
