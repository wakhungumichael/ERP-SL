import {
  forwardRef,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentPropsWithoutRef,
  type ReactNode,
} from "react";
import {
  AlignJustify,
  Check,
  ChevronDown,
  Columns3,
  Download,
  Maximize2,
  Minimize2,
  Printer,
  RefreshCw,
} from "lucide-react";
import { useAuth } from "@/context/use-auth";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuCheckboxItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useListingScope } from "@/components/erp/listing/listing-scope";
import { ERPPageTitle } from "./page-title";

type Density = "compact" | "standard" | "comfortable";
const changed = "erp-workspace-display";
let fullWorkspace = false;
function subscribe(callback: () => void) {
  window.addEventListener(changed, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(changed, callback);
    window.removeEventListener("storage", callback);
  };
}
export function useWorkspaceDisplay() {
  const { user } = useAuth();
  const key = `erp-display-density:${user?.id ?? "anonymous"}:${user?.organization_id ?? ""}`;
  const density = useSyncExternalStore(subscribe, () => {
    try {
      const value = localStorage.getItem(key);
      return (
        ["compact", "standard", "comfortable"].includes(value || "")
          ? value
          : "compact"
      ) as Density;
    } catch {
      return "compact" as Density;
    }
  });
  const full = useSyncExternalStore(subscribe, () => fullWorkspace);
  return {
    density,
    full,
    setDensity(value: Density) {
      try {
        localStorage.setItem(key, value);
      } catch {
        /* Optional preference. */
      }
      window.dispatchEvent(new Event(changed));
    },
    toggleFull() {
      fullWorkspace = !fullWorkspace;
      window.dispatchEvent(new Event(changed));
    },
  };
}

export const WorkspaceIconButton = forwardRef<
  HTMLButtonElement,
  ComponentPropsWithoutRef<typeof Button> & { label: string }
>(({ label, children, ...props }, ref) => (
  <Tooltip>
    <TooltipTrigger asChild>
      <Button
        ref={ref}
        type="button"
        variant="ghost"
        size="icon"
        {...props}
        aria-label={props["aria-label"] || label}
        className={`workspace-icon-button ${props.className || ""}`}
      >
        {children}
      </Button>
    </TooltipTrigger>
    <TooltipContent side="bottom">{label}</TooltipContent>
  </Tooltip>
));
WorkspaceIconButton.displayName = "WorkspaceIconButton";
export const WorkspaceToolSeparator = () => (
  <span
    role="separator"
    aria-orientation="vertical"
    className="workspace-tool-separator"
  />
);

export function WorkspaceDisplayTools() {
  const display = useWorkspaceDisplay();
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <WorkspaceIconButton label="Display density">
            <AlignJustify aria-hidden="true" />
          </WorkspaceIconButton>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuRadioGroup
            value={display.density}
            onValueChange={(value) => display.setDensity(value as Density)}
          >
            {(["compact", "standard", "comfortable"] as const).map((value) => (
              <DropdownMenuRadioItem key={value} value={value}>
                {value[0].toUpperCase() + value.slice(1)}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <WorkspaceIconButton
        label={display.full ? "Exit full workspace" : "Full workspace"}
        aria-pressed={display.full}
        onClick={display.toggleFull}
      >
        {display.full ? (
          <Minimize2 aria-hidden="true" />
        ) : (
          <Maximize2 aria-hidden="true" />
        )}
      </WorkspaceIconButton>
    </>
  );
}
export function WorkspaceTableTools({
  onRefresh,
  onExport,
  exportLabel = "Export displayed rows",
  allowExport = false,
  allowPrint = false,
  columns = true,
}: {
  onRefresh?: () => void;
  onExport?: () => void;
  exportLabel?: string;
  allowExport?: boolean;
  allowPrint?: boolean;
  columns?: boolean;
}) {
  const table = useListingScope()?.primary;
  return (
    <>
      {columns && table && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <WorkspaceIconButton label="Choose displayed columns">
              <Columns3 aria-hidden="true" />
            </WorkspaceIconButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {table.columns.map((label, index) =>
              label && label !== "Actions" ? (
                <DropdownMenuCheckboxItem
                  key={index}
                  checked={!table.hiddenColumns.includes(index)}
                  disabled={
                    !table.hiddenColumns.includes(index) &&
                    table.columns.filter(
                      (name, i) =>
                        name &&
                        name !== "Actions" &&
                        !table.hiddenColumns.includes(i),
                    ).length === 1
                  }
                  onSelect={(event) => event.preventDefault()}
                  onCheckedChange={() => table.toggleColumn(index)}
                >
                  {label}
                </DropdownMenuCheckboxItem>
              ) : null,
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {allowExport && (
        <WorkspaceIconButton
          label={exportLabel}
          onClick={onExport || table?.exportRows}
        >
          <Download aria-hidden="true" />
        </WorkspaceIconButton>
      )}
      {allowPrint && (
        <WorkspaceIconButton
          label="Print displayed rows"
          onClick={() => table?.print()}
          disabled={!table}
        >
          <Printer aria-hidden="true" />
        </WorkspaceIconButton>
      )}
      <WorkspaceIconButton
        label="Refresh records"
        onClick={onRefresh || table?.refresh}
        disabled={!onRefresh && !table}
      >
        <RefreshCw aria-hidden="true" />
      </WorkspaceIconButton>
    </>
  );
}
export function CompactWorkspaceToolbar({
  children,
  actions,
  label = "Workspace controls",
  display = true,
}: {
  children?: ReactNode;
  actions?: ReactNode;
  label?: string;
  display?: boolean;
}) {
  const scope = useListingScope(),
    id = useId();
  useLayoutEffect(() => {
    scope?.toolbar(id, true);
    return () => scope?.toolbar(id, false);
  }, [id, scope?.toolbar]);
  return (
    <div
      className="compact-workspace-toolbar"
      role="toolbar"
      aria-label={label}
    >
      {children}
      <div className="compact-workspace-utilities">
        {actions}
        {display && (
          <>
            <WorkspaceToolSeparator />
            <WorkspaceDisplayTools />
          </>
        )}
      </div>
    </div>
  );
}
export type WorkspaceNavigationItem = { value: string; label: string };
export function CompactWorkspaceTabs({
  items,
  value,
  onChange,
  label = "Page sections",
}: {
  items: WorkspaceNavigationItem[];
  value: string;
  onChange: (value: string) => void;
  label?: string;
}) {
  const host = useRef<HTMLDivElement>(null),
    measure = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState(items.length);
  const signature = items.map((item) => item.label).join("|");
  useLayoutEffect(() => {
    const resize = () => {
      const widths = [...(measure.current?.children || [])].map(
        (node) => (node as HTMLElement).offsetWidth,
      );
      const available = host.current?.clientWidth || 0;
      if (!available) return;
      const total = widths.reduce((a, b) => a + b, 0);
      let used = 0,
        next = 0;
      while (
        next < widths.length &&
        used + widths[next] <= available - (total > available ? 34 : 0)
      )
        used += widths[next++];
      setCount(next);
    };
    const observer = new ResizeObserver(resize);
    if (host.current) observer.observe(host.current);
    resize();
    return () => observer.disconnect();
  }, [signature]);
  const selected = items.find((item) => item.value === value);
  const visible = items.slice(0, count),
    overflow = items.slice(count);
  return (
    <div ref={host} className="compact-workspace-tabs">
      <div ref={measure} aria-hidden="true" className="compact-tabs-measure">
        {items.map((item) => (
          <span key={item.value}>{item.label}</span>
        ))}
      </div>
      <div role="tablist" aria-label={label}>
        {visible.map((item, index) => (
          <button
            type="button"
            key={item.value}
            role="tab"
            aria-selected={value === item.value}
            tabIndex={
              value === item.value ||
              (!visible.some((entry) => entry.value === value) && index === 0)
                ? 0
                : -1
            }
            onClick={() => onChange(item.value)}
            onKeyDown={(event) => {
              if (
                ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
              ) {
                event.preventDefault();
                const current = visible.indexOf(item),
                  next =
                    event.key === "Home"
                      ? 0
                      : event.key === "End"
                        ? visible.length - 1
                        : (current +
                            (event.key === "ArrowRight" ? 1 : -1) +
                            visible.length) %
                          visible.length;
                onChange(visible[next].value);
                (
                  event.currentTarget.parentElement?.children[
                    next
                  ] as HTMLElement
                )?.focus();
              }
            }}
          >
            {item.label}
          </button>
        ))}
      </div>
      {overflow.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <WorkspaceIconButton
              label={
                overflow.some((item) => item.value === value)
                  ? `More sections: ${selected?.label}`
                  : "More sections"
              }
              className={
                overflow.some((item) => item.value === value)
                  ? "text-primary"
                  : ""
              }
            >
              <ChevronDown aria-hidden="true" />
            </WorkspaceIconButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {overflow.map((item) => (
              <DropdownMenuItem
                key={item.value}
                onSelect={() => onChange(item.value)}
              >
                {item.label}
                {value === item.value && <Check className="ml-auto h-4 w-4" />}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
export function CompactWorkspaceHeading({
  title,
  leading,
  tabs,
  actions,
  description,
}: {
  title: ReactNode;
  leading?: ReactNode;
  tabs?: ReactNode;
  actions?: ReactNode;
  description?: ReactNode;
}) {
  return (
    <header className="compact-workspace-heading">
      {leading}
      <ERPPageTitle>{title}</ERPPageTitle>
      {tabs && (
        <>
          <WorkspaceToolSeparator />
          {tabs}
        </>
      )}
      {actions && <div className="compact-heading-actions">{actions}</div>}
      {description && <p className="sr-only">{description}</p>}
    </header>
  );
}
