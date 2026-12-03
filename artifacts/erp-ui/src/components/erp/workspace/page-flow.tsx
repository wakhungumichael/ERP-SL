/* Copyright (c) 2026 Siakora Labs Limited. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useWorkspace, useWorkspaceTab } from "@/context/workspace-context";

type RecordPage = {
  id: string;
  node: HTMLElement;
  title: string;
  close: () => void;
};
type PageFlow = {
  add: (page: RecordPage) => void;
  remove: (id: string) => void;
  change: (id: string) => void;
  close: (id: string) => void;
  registerHeading: (
    id: string,
    node: HTMLElement,
    pageId?: string,
    backHref?: string,
  ) => void;
  removeHeading: (id: string) => void;
};
const PageFlowContext = createContext<PageFlow | null>(null);
export const usePageFlow = () => useContext(PageFlowContext);

/** The history controls sit beside the current page title, including page forms. */
export function WorkspacePageNavigationTarget({
  pageId,
  backHref,
}: {
  pageId?: string;
  backHref?: string;
}) {
  const flow = usePageFlow();
  const id = useId();
  const [node, setNode] = useState<HTMLSpanElement | null>(null);
  useLayoutEffect(() => {
    if (!node) return;
    flow?.registerHeading(id, node, pageId, backHref);
    return () => flow?.removeHeading(id);
  }, [id, node, pageId, backHref, flow?.registerHeading, flow?.removeHeading]);
  return flow ? (
    <span ref={setNode} className="erp-heading-navigation" />
  ) : null;
}
function PageHost({ page, active }: { page: RecordPage; active: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const host = ref.current!;
    host.appendChild(page.node);
    return () => {
      if (host.contains(page.node)) host.removeChild(page.node);
    };
  }, [page.node]);
  return <div ref={ref} hidden={!active} data-workspace-page-host />;
}
export function WorkspacePageFlow({ children }: { children: ReactNode }) {
  const workspace = useWorkspace()!;
  const view = useWorkspaceTab()!;
  const [pages, setPages] = useState<RecordPage[]>([]);
  const [headings, setHeadings] = useState<
    Array<{ id: string; node: HTMLElement; pageId?: string; backHref?: string }>
  >([]);
  const registerHeading = useCallback(
    (id: string, node: HTMLElement, pageId?: string, backHref?: string) => {
      setHeadings((previous) => [
        ...previous.filter((heading) => heading.id !== id),
        { id, node, pageId, backHref },
      ]);
    },
    [],
  );
  const removeHeading = useCallback((id: string) => {
    setHeadings((previous) => previous.filter((heading) => heading.id !== id));
  }, []);
  const currentPages = useRef(pages);
  currentPages.current = pages;
  const dirty = useRef(new Set<string>());
  const add = useCallback(
    (page: RecordPage) =>
      setPages((previous) => {
        const existing = previous.find((entry) => entry.id === page.id);
        return existing
          ? previous.map((entry) => (entry.id === page.id ? page : entry))
          : [...previous, page];
      }),
    [],
  );
  const remove = useCallback(
    (id: string) => {
      dirty.current.delete(id);
      workspace.markDirty(view.id, id, false);
      setPages((previous) =>
        previous.some((page) => page.id === id)
          ? previous.filter((page) => page.id !== id)
          : previous,
      );
    },
    [workspace.markDirty, view.id],
  );
  const change = useCallback(
    (id: string) => {
      dirty.current.add(id);
      workspace.markDirty(view.id, id, true);
    },
    [workspace.markDirty, view.id],
  );
  const close = useCallback((id: string) => {
    if (
      dirty.current.has(id) &&
      !window.confirm("Leave this form and discard unsaved changes?")
    )
      return;
    currentPages.current.find((page) => page.id === id)?.close();
  }, []);
  useEffect(
    () => () => {
      dirty.current.forEach((id) => workspace.markDirty(view.id, id, false));
    },
    [workspace.markDirty, view.id],
  );
  const context = useMemo(
    () => ({ add, remove, change, close, registerHeading, removeHeading }),
    [add, remove, change, close, registerHeading, removeHeading],
  );
  const active = pages[pages.length - 1];
  useEffect(() => {
    if (!active || !view.active) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      // Pickers/command palettes handle their own first Escape. A removed
      // form control can leave focus on body, so page return also works there.
      if (
        document.querySelector(
          '[role="dialog"][data-state="open"], [role="menu"][data-state="open"], [role="listbox"][data-state="open"]',
        )
      )
        return;
      event.preventDefault();
      close(active.id);
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [active?.id, view.active, close]);
  const heading = headings.find((entry) => entry.pageId === active?.id);
  const scroller = useRef<HTMLDivElement>(null);
  const scrollPositions = useRef(new Map<string, number>());
  const pageKey = active?.id || "base";
  useLayoutEffect(() => {
    if (scroller.current)
      scroller.current.scrollTop = scrollPositions.current.get(pageKey) || 0;
  }, [pageKey]);
  const parentTitle =
    pages.length > 1
      ? pages[pages.length - 2].title
      : workspace.title(view.path);
  const navigation =
    active || heading?.backHref ? (
      <nav
        className="erp-page-history"
        aria-label="Page navigation"
        data-workspace-page-navigation
      >
        <Button
          data-workspace-history-action
          type="button"
          variant="ghost"
          aria-label="Back"
          title={active ? `Back to ${parentTitle}` : "Back to list"}
          onClick={() =>
            active
              ? close(active.id)
              : heading?.backHref &&
                workspace.navigate(view.id, heading.backHref)
          }
        >
          <ArrowLeft className="h-4 w-4" />
          Back
        </Button>
      </nav>
    ) : null;
  return (
    <PageFlowContext.Provider value={context}>
      <div className="flex h-full min-h-0 flex-col">
        {heading ? (
          createPortal(navigation, heading.node)
        ) : navigation ? (
          <div className="erp-page-history-fallback">
            {navigation}
            <span>{active?.title || workspace.title(view.path)}</span>
          </div>
        ) : null}
        <div
          className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto p-3 md:p-4"
          data-workspace-scroll
          ref={scroller}
          onScroll={(event) =>
            scrollPositions.current.set(pageKey, event.currentTarget.scrollTop)
          }
        >
          <div hidden={!!active} className="erp-workspace w-full">
            {children}
          </div>
          {pages.map((page) => (
            <PageHost
              key={page.id}
              page={page}
              active={page.id === active?.id}
            />
          ))}
        </div>
      </div>
    </PageFlowContext.Provider>
  );
}
