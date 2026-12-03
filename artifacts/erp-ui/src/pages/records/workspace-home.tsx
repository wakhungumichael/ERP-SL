import { CompactWorkspaceHeading, CompactWorkspaceTabs, CompactWorkspaceToolbar, WorkspaceIconButton, WorkspaceTableTools } from '@/components/erp/workspace/compact-workspace';
import { FilePlus2 } from 'lucide-react';
import { useLocation } from 'wouter';
import { ERPPageTitle } from "@/components/erp/workspace/page-title";
import { useEffect, useState } from "react";
import { Link } from "wouter";
import { AlignJustify } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { hasPermission } from "@/lib/permissions";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { ScanDocument } from "./scan";
import { useRecords } from "./shared";
import {
  recentDocumentIds,
  recentHistoryEvent,
  recentHistoryKey,
} from "./recent-history";

type Workspace = {
  today: string;
  counts: {
    drafts: number;
    assigned: number;
    approvals: number;
    overdue: number;
  };
  attention: {
    id: number;
    title: string;
    subtitle: string;
    date: string | null;
    overdue: boolean;
    href: string;
  }[];
  attention_count: number;
  recent: { id: number; title: string }[];
};

export default function WorkspaceHome() {
  const { user } = useAuth();
  const [, navigate] = useLocation();
  const active = useWorkspaceTab()?.active !== false;
  const historyKey = recentHistoryKey(user);
  const [recent, setRecent] = useState<number[]>(() =>
    recentDocumentIds(historyKey),
  );
  const [expanded, setExpanded] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [historyOpen, setHistoryOpen] = useState(false);
  useEffect(() => {
    const refresh = () => setRecent(recentDocumentIds(historyKey));
    refresh();
    window.addEventListener(recentHistoryEvent, refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(recentHistoryEvent, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, [historyKey, active]);
  const query = useRecords<Workspace>(
    `workspace/?${new URLSearchParams({ recent: recent.join(","), page: String(page), page_size: expanded ? String(pageSize) : "4" })}`,
  );
  const today =
    query.data?.today ||
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Africa/Nairobi",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  const dateValue = (value: string) => new Date(`${value}T12:00:00`);
  const fullDate = new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(dateValue(today));
  const taskDate = (date: string | null, overdue: boolean) =>
    overdue
      ? "Overdue"
      : !date
        ? ""
        : date === today
          ? "Today"
          : new Intl.DateTimeFormat("en-GB", {
              day: "numeric",
              month: "short",
            }).format(dateValue(date));
  const canCapture = hasPermission(user, "SL_Records.add_document");
  const metrics = [
    {
      label: "My drafts",
      key: "drafts",
      href: "/records?mine=true&record_status=draft",
    },
    {
      label: "Assigned to me",
      key: "assigned",
      href: "/records/registry?assigned_to_me=true&pending=true",
    },
    {
      label: "Pending approvals",
      key: "approvals",
      href: "/workflows/approvals",
    },
    {
      label: "Overdue",
      key: "overdue",
      href: "/records/registry?assigned_to_me=true&overdue=true",
    },
  ] as const;
  return (
    <section className="records-home" aria-label="My records workspace">
      <CompactWorkspaceHeading title="My workspace" tabs={<CompactWorkspaceTabs label="My workspace sections" value="overview" onChange={value => navigate(({overview:'/records/home',drafts:'/records?mine=true&record_status=draft',assigned:'/records/registry?assigned_to_me=true',approvals:'/workflows/approvals'} as Record<string,string>)[value])} items={[{value:'overview',label:'Overview'},{value:'drafts',label:'My drafts'},{value:'assigned',label:'Assigned to me'},{value:'approvals',label:'Pending approvals'}]} />} />
      <CompactWorkspaceToolbar label="My workspace controls" actions={<WorkspaceTableTools columns={false} onRefresh={() => { void query.refetch(); }} />}>
        {canCapture && <><WorkspaceIconButton label="Add document" asChild><Link href="/records?capture=upload"><FilePlus2 aria-hidden="true" /></Link></WorkspaceIconButton><ScanDocument iconOnly /></>}
        <time className="ml-2 text-xs text-muted-foreground" dateTime={today}>{fullDate}</time>
      </CompactWorkspaceToolbar>
      {query.isError && (
        <div role="alert" className="records-home-error">
          Workspace could not be loaded.{" "}
          <button onClick={() => query.refetch()}>Try again</button>
        </div>
      )}
      <div className="records-home-metrics">
        {metrics.map((metric) => (
          <Link
            key={metric.key}
            href={metric.href}
            className={`records-home-metric ${metric.key === "overdue" ? "records-home-overdue" : ""}`}
          >
            <span>{metric.label}</span>
            <strong aria-live="polite">
              {query.isError ? "—" : (query.data?.counts[metric.key] ?? "…")}
            </strong>
          </Link>
        ))}
      </div>
      <div className="records-home-columns">
        <section
          className="records-home-panel records-home-attention"
          aria-labelledby="records-attention-title"
        >
          <div className="records-home-panel-heading">
            <h2 id="records-attention-title">Requires my attention</h2>
            <button
              className="records-home-text-link"
              onClick={() => {
                setExpanded((value) => !value);
                setPage(1);
              }}
            >
              {expanded ? "View less" : "View all"}
            </button>
          </div>
          {query.isLoading ? (
            <p className="records-home-empty" role="status">
              Loading your work…
            </p>
          ) : !query.data?.attention.length ? (
            <p className="records-home-empty">
              {query.isError
                ? "Your work is temporarily unavailable."
                : "You're all caught up."}
            </p>
          ) : (
            <ul className="records-home-task-list">
              {query.data.attention.map((task) => (
                <li key={task.id}>
                  <Link href={task.href} className="records-home-task">
                    <span className="records-home-task-icon" aria-hidden="true">
                      <AlignJustify strokeWidth={1.4} />
                    </span>
                    <span className="records-home-task-copy">
                      <strong>{task.title}</strong>
                      <span>{task.subtitle}</span>
                    </span>
                    <span
                      className={`records-home-task-date ${task.overdue ? "records-home-late" : ""}`}
                    >
                      {taskDate(task.date, task.overdue)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {expanded && query.data && query.data.attention_count > 25 && (
            <ListingPagination
              page={page}
              pageSize={pageSize}
              totalCount={query.data.attention_count}
              onPage={setPage}
              onPageSize={setPageSize}
            />
          )}
        </section>
        <aside className="records-home-side">
          <section
            className="records-home-panel records-home-quick"
            aria-labelledby="records-quick-title"
          >
            <h2 id="records-quick-title">Quick actions</h2>
            {canCapture ? (
              <div className="records-home-quick-links">
                <Link href="/records?capture=upload">
                  <span aria-hidden="true">+</span> Upload document
                </Link>
                <ScanDocument className="records-home-scan" />
                <Link href="/records/registry?capture=upload">
                  <span aria-hidden="true">+</span> Register correspondence
                </Link>
              </div>
            ) : (
              <p className="records-home-empty">
                Your role has no capture actions.
              </p>
            )}
          </section>
          <section
            className="records-home-panel records-home-recent"
            aria-labelledby="records-recent-title"
          >
            <h2 id="records-recent-title">Recently viewed</h2>
            {query.data?.recent.length ? (
              <ul>
                {query.data.recent.slice(0, 2).map((document) => (
                  <li key={document.id}>
                    <Link
                      href={`/records/${document.id}?return=%2Frecords%2Fhome`}
                    >
                      {document.title}
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="records-home-empty">
                {query.isLoading
                  ? "Loading…"
                  : "Documents you open appear here."}
              </p>
            )}
            <button
              className="records-home-text-link"
              onClick={() => setHistoryOpen(true)}
            >
              View history
            </button>
          </section>
        </aside>
      </div>
      <Dialog open={historyOpen && active} onOpenChange={setHistoryOpen}>
        <DialogContent className="max-h-[80dvh] overflow-auto">
          <DialogHeader>
            <DialogTitle>Recently viewed documents</DialogTitle>
          </DialogHeader>
          {query.data?.recent.length ? (
            <ul className="divide-y">
              {query.data.recent.map((document) => (
                <li className="py-3" key={document.id}>
                  <Link
                    className="font-medium hover:underline"
                    href={`/records/${document.id}?return=%2Frecords%2Fhome`}
                  >
                    {document.title}
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p>No recently viewed documents in this browser.</p>
          )}
          <Button variant="outline" onClick={() => setHistoryOpen(false)}>
            Close history
          </Button>
        </DialogContent>
      </Dialog>
    </section>
  );
}
