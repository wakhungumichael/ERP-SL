import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { useQueries } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Folder,
  PanelLeftClose,
} from "lucide-react";
import { useWorkspaceDisplay } from "@/components/erp/workspace/compact-workspace";
import { useAuth } from "@/context/use-auth";
import { useWorkspaceTab } from "@/context/workspace-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { recordsApi, Pick } from "./shared";
import { useDebounced } from "./experience";

type Node = {
  id: number;
  name: string;
  code: string;
  parent: number | null;
  has_children: boolean;
};
type Page = { count: number; next: string | null; results: Node[] };
type Row = { node?: Node; level: number; parent: string; more?: boolean; path: number[] };

export function FilePlanExplorer({
  selected,
  choose,
  close,
  presentation = "default",
}: {
  selected?: string;
  choose: (id: string) => void;
  close?: () => void;
  presentation?: "default" | "repository" | "configuration";
}) {
  const { token, user } = useAuth();
  const enabled = useWorkspaceTab()?.active !== false;
  const scope = `records-file-plan:${user?.id}:${user?.organization_id}:${user?.active_role_group_name}${presentation === "configuration" ? ":configuration" : ""}`;
  return (
    <Explorer
      key={scope}
      {...{ selected, choose, close, token, enabled, scope, presentation }}
    />
  );
}

function Explorer({
  selected,
  choose,
  close,
  token,
  enabled,
  scope,
  presentation,
}: {
  selected?: string;
  choose: (id: string) => void;
  close?: () => void;
  token: string | null;
  enabled: boolean;
  scope: string;
  presentation: "default" | "repository" | "configuration";
}) {
  function stored() {
    try {
      return JSON.parse(localStorage.getItem(scope) || "{}");
    } catch {
      return {};
    }
  }
  const [width, setWidth] = useState(() =>
    Math.min(380, Math.max(200, Number(stored().width) || 260)),
  );
  const [expanded, setExpanded] = useState<string[]>(() => {
    const value = stored().expanded;
    return Array.isArray(value)
      ? value
          .filter((id: unknown) => typeof id === "string" && /^\d+$/.test(id))
          .slice(0, 100)
      : [];
  });
  const [search, setSearch] = useState("");
  const query = useDebounced(search);
  const [pages, setPages] = useState<Record<string, number>>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(() =>
    [25, 50, 100].includes(stored().pageSize) ? stored().pageSize : 25,
  );
  const [scroll, setScroll] = useState(0);
  const [active, setActive] = useState(0);
  const viewport = useRef<HTMLDivElement>(null);
  const [viewportHeight, setViewportHeight] = useState(360);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setViewportHeight(element.clientHeight));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const drag = useRef<{ x: number; width: number } | null>(null);
  const id = useId().replace(/:/g, "");
  useEffect(() => {
    try {
      localStorage.setItem(
        scope,
        JSON.stringify({ width, expanded, pageSize }),
      );
    } catch {
      /* Optional preferences. */
    }
  }, [scope, width, expanded, pageSize]);
  useEffect(() => {
    setPages({});
    setPage(1);
  }, [query, pageSize]);
  useEffect(() => {
    setScroll(0);
    setActive(0);
    if (viewport.current) viewport.current.scrollTop = 0;
  }, [query, page, pageSize]);
  const specs = useMemo(
    () => [
      { parent: "", page, size: pageSize },
      ...(!query ? expanded : []).flatMap((parent) =>
        Array.from({ length: pages[parent] || 1 }, (_, index) => ({
          parent,
          page: index + 1,
          size: 100,
        })),
      ),
    ],
    [expanded, pages, query, page, pageSize],
  );
  const requests = useQueries({
    queries: specs.map(({ parent, page, size }) => ({
      queryKey: ["records-file-plan", token, scope, query, parent, page, size],
      enabled: !!token && enabled,
      queryFn: () =>
        recordsApi<Page>(
          token,
          `file-plan/?${new URLSearchParams({ parent, q: query, page: String(page), page_size: String(size) })}`,
        ),
      staleTime: 30000,
    })),
  });
  const children = new Map<string, Node[]>();
  specs.forEach((spec, i) =>
    children.set(spec.parent, [
      ...(children.get(spec.parent) || []),
      ...(requests[i].data?.results || []),
    ]),
  );
  const rows: Row[] = [];
  const stack: Row[] = [];
  const push = (parent: string, level: number, path: number[] = []) => {
    const indexes = specs
      .map((s, i) => (s.parent === parent ? i : -1))
      .filter((i) => i >= 0);
    const last = indexes[indexes.length - 1];
    if (parent && last !== undefined && requests[last].data?.next)
      stack.push({ parent, level, more: true, path });
    const nodes = children.get(parent) || [];
    for (let i = nodes.length - 1; i >= 0; i--)
      if (!path.includes(nodes[i].id)) stack.push({ node: nodes[i], level, parent, path: [...path, nodes[i].id] });
  };
  push("", 1);
  while (stack.length) {
    const row = stack.pop()!;
    rows.push(row);
    if (row.node) {
      if (!query && expanded.includes(String(row.node.id)))
        push(String(row.node.id), row.level + 1, row.path);
    }
  }
  const { density } = useWorkspaceDisplay();
  const rowHeight = density === "compact" ? 28 : density === "standard" ? 36 : 44;
  const start = Math.max(0, Math.floor(scroll / rowHeight) - 3);
  const visible = rows.slice(start, start + Math.ceil(viewportHeight / rowHeight) + 6);
  const toggle = (node: Node) =>
    setExpanded((old) =>
      old.includes(String(node.id))
        ? old.filter((n) => n !== String(node.id))
        : [...old, String(node.id)],
    );
  const chooseRow = (row?: Row) => {
    if (row?.more)
      setPages((old) => ({ ...old, [row.parent]: (old[row.parent] || 1) + 1 }));
    else if (row?.node) choose(String(row.node.id));
  };
  const error = requests.find((r) => r.isError);
  const loading = requests.some((r) => r.isFetching);
  const root = requests[0];
  const total = root.data?.count || 0;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  useEffect(() => {
    if (root.data && page > pageCount) setPage(pageCount);
  }, [root.data, page, pageCount]);
  return (
    <aside
      aria-label="File plan explorer"
      className="records-file-plan relative flex min-h-0 flex-col rounded-lg border bg-card"
      style={{ "--file-plan-width": `${width}px` } as CSSProperties}
    >
      <div className="flex items-center justify-between px-3 py-2">
        <h2 className="text-sm font-semibold">{presentation === "configuration" ? "Classification structure" : "File plan"}</h2>
        {close && (
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8"
            aria-label="Collapse file plan"
            onClick={close}
          >
            {presentation === "repository" ? (
              <span aria-hidden="true">«</span>
            ) : (
              <PanelLeftClose size={16} />
            )}
          </Button>
        )}
      </div>
      <div className="space-y-2 px-3 pb-3">
        <Input
          aria-label="Find file plan location"
          placeholder={
            presentation === "repository"
              ? "Find folder..."
              : "Find a location…"
          }
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Button
          aria-label={
            presentation === "repository" ? "All documents" : "All locations"
          }
          variant={!selected ? "secondary" : "ghost"}
          size="sm"
          className="w-full justify-start"
          onClick={() => choose("")}
        >
          {presentation === "repository" ? "All documents" : "All locations"}
        </Button>
      </div>
      <div
        ref={viewport}
        role="tree"
        tabIndex={0}
        aria-label="File plan locations"
        aria-busy={loading}
        aria-activedescendant={
          active >= start && active < start + visible.length
            ? `${id}-${active}`
            : undefined
        }
        className="relative h-[360px] min-h-0 flex-1 overflow-auto border-t focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
        onScroll={(e) => setScroll(e.currentTarget.scrollTop)}
        onKeyDown={(e) => {
          const row = rows[active];
          if (["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
            e.preventDefault();
            const next = Math.max(
              0,
              Math.min(
                rows.length - 1,
                e.key === "Home"
                  ? 0
                  : e.key === "End"
                    ? rows.length - 1
                    : active + (e.key === "ArrowDown" ? 1 : -1),
              ),
            );
            setActive(next);
            if (viewport.current) {
              const top = next * rowHeight;
              if (top < scroll) viewport.current.scrollTop = top;
              else if (top + rowHeight > scroll + viewport.current.clientHeight)
                viewport.current.scrollTop =
                  top + rowHeight - viewport.current.clientHeight;
            }
          } else if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            chooseRow(row);
          } else if (
            row?.node?.has_children &&
            ((e.key === "ArrowRight" &&
              !expanded.includes(String(row.node.id))) ||
              (e.key === "ArrowLeft" && expanded.includes(String(row.node.id))))
          ) {
            e.preventDefault();
            toggle(row.node);
          }
        }}
      >
        <div style={{ height: rows.length * rowHeight, minHeight: 36 }}>
          {visible.map((row, index) => (
            <div
              key={`${row.path.join("/")}${row.more ? "/more" : ""}`}
              id={`${id}-${start + index}`}
              role="treeitem"
              aria-level={row.level}
              aria-selected={
                row.node ? selected === String(row.node.id) : false
              }
              aria-expanded={
                row.node?.has_children && !query
                  ? expanded.includes(String(row.node.id))
                  : undefined
              }
              className={`absolute left-0 right-0 flex h-9 min-w-0 items-center gap-1 px-2 text-sm ${selected === String(row.node?.id) ? "bg-primary/10 font-medium text-primary" : "hover:bg-muted"} ${active === start + index ? "ring-inset focus-within:ring-1" : ""}`}
              style={{
                top: (start + index) * rowHeight,
                height: rowHeight,
                paddingLeft: 8 + Math.min(row.level - 1, 6) * 12,
              }}
              onClick={() => setActive(start + index)}
            >
              {row.node?.has_children && !query ? (
                <button
                  tabIndex={-1}
                  className="shrink-0 rounded p-1 hover:bg-muted"
                  aria-label={`${expanded.includes(String(row.node.id)) ? "Collapse" : "Expand"} ${row.node.name}`}
                  onClick={() => toggle(row.node!)}
                >
                  {expanded.includes(String(row.node.id)) ? (
                    <ChevronDown size={14} />
                  ) : (
                    <ChevronRight size={14} />
                  )}
                </button>
              ) : presentation !== "configuration" ? (
                <Folder
                  size={14}
                  className="mx-1 shrink-0 text-muted-foreground"
                />
              ) : <span className="w-[22px] shrink-0" />}
              {presentation === "configuration" && <Folder size={16} className="shrink-0 text-amber-500" aria-hidden="true" />}
              <button
                tabIndex={-1}
                className="min-w-0 flex-1 truncate py-2 text-left"
                title={
                  row.node
                    ? `${row.node.code} · ${row.node.name}`
                    : "Load more locations"
                }
                onClick={() => chooseRow(row)}
              >
                {row.more ? "Load more locations" : row.node?.name}
              </button>
            </div>
          ))}
        </div>
        {!rows.length && !loading && !error && (
          <p className="p-3 text-sm text-muted-foreground">
            {query ? "No matching locations." : "No accessible locations."}
          </p>
        )}
      </div>
      <nav
        aria-label="File plan pagination"
        className="records-file-plan-pagination shrink-0 border-t px-3 py-2 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span role="status" aria-live="polite">
            {root.isFetching
              ? "Loading..."
              : `${total ? (page - 1) * pageSize + 1 : 0}–${Math.min(page * pageSize, total)} of ${total.toLocaleString()} ${query ? "matches" : "root folders"}`}
          </span>
          <Pick label="File plan folders per page" hideLabel optional={false} value={pageSize}
            onChange={(value) => { setPage(1); setPageSize(Number(value)); }}
            choices={[25, 50, 100].map((size) => ({ value: size, label: `${size} / page` }))} />
        </div>
        <div className="mt-2 flex items-center justify-between gap-2">
          <Button
            variant="outline"
            size="icon"
            className="h-7 w-7"
            aria-label="Previous file plan page"
            disabled={page <= 1 || root.isFetching}
            onClick={() => setPage((value) => value - 1)}
          >
            <ChevronLeft size={14} />
          </Button>
          <span>
            Page {page} of {pageCount.toLocaleString()}
          </span>
          <Button
            variant="outline"
            size="icon"
            className="h-7 w-7"
            aria-label="Next file plan page"
            disabled={!root.data?.next || root.isFetching}
            onClick={() => setPage((value) => value + 1)}
          >
            <ChevronRight size={14} />
          </Button>
        </div>
      </nav>
      <div
        className="min-h-8 border-t px-3 py-2 text-xs text-muted-foreground"
        role="status"
      >
        {error ? (
          <button
            className="underline"
            onClick={() =>
              requests.filter((r) => r.isError).forEach((r) => r.refetch())
            }
          >
            Could not load locations. Retry
          </button>
        ) : loading ? (
          "Loading locations…"
        ) : selected ? (
          "Includes sublocations"
        ) : (
          ""
        )}
      </div>
      <div
        role="separator"
        aria-label="Resize file plan"
        aria-orientation="vertical"
        aria-valuemin={200}
        aria-valuemax={380}
        aria-valuenow={width}
        tabIndex={0}
        className="absolute -right-2 top-0 hidden h-full w-3 cursor-col-resize touch-none rounded hover:bg-primary/20 focus-visible:bg-primary/20 focus-visible:outline focus-visible:outline-primary lg:block"
        onKeyDown={(e) => {
          if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
            e.preventDefault();
            setWidth((old) =>
              e.key === "Home"
                ? 200
                : e.key === "End"
                  ? 380
                  : Math.max(
                      200,
                      Math.min(380, old + (e.key === "ArrowRight" ? 10 : -10)),
                    ),
            );
          }
        }}
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, width };
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (drag.current)
            setWidth(
              Math.min(
                380,
                Math.max(200, drag.current.width + e.clientX - drag.current.x),
              ),
            );
        }}
        onPointerUp={(e) => {
          drag.current = null;
          e.currentTarget.releasePointerCapture(e.pointerId);
        }}
        onPointerCancel={() => {
          drag.current = null;
        }}
      />
    </aside>
  );
}
