import { type ReactNode } from "react";
import { Bookmark, Filter, Save } from "lucide-react";
import { useAuth } from "@/context/use-auth";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  CompactWorkspaceToolbar,
  WorkspaceIconButton,
  WorkspaceTableTools,
  WorkspaceToolSeparator,
} from "@/components/erp/workspace/compact-workspace";

/** Registers with the shared listing controller, preserving server search/export scope. */
export function RepositoryToolbar({
  searchSlot,
  filterSlot,
  onSaveSearch,
  savedViews,
  onExport,
  selectedCount,
  statusSlot,
  captureActions,
  filePlanToggle,
  label = "Repository controls",
  exportLabel = "Export",
  allowExport,
}: {
  searchSlot?: ReactNode;
  filterSlot?: ReactNode;
  onSaveSearch: () => void;
  savedViews: ReactNode;
  onExport: () => void;
  selectedCount: number;
  statusSlot?: ReactNode;
  captureActions?: ReactNode;
  filePlanToggle?: ReactNode;
  label?: string;
  exportLabel?: string;
  allowExport?: boolean;
}) {
  const { role } = useAuth();
  const canExport = role === "superadmin" || role === "tenant_admin";
  return (
    <CompactWorkspaceToolbar
      label={label}
      actions={
        <WorkspaceTableTools
          allowExport={allowExport ?? canExport}
          allowPrint={canExport}
          onExport={onExport}
          exportLabel={
            exportLabel === "Export"
              ? `Export${selectedCount ? ` (${selectedCount})` : ""}`
              : exportLabel
          }
        />
      }
    >
      <div className="compact-workspace-capture">
        {filePlanToggle}
        {captureActions}
      </div>
      <WorkspaceToolSeparator />
      <div className="compact-workspace-search">{searchSlot}</div>
      {statusSlot}
      <Popover>
        <PopoverTrigger asChild>
          <WorkspaceIconButton label="Filters">
            <Filter aria-hidden="true" />
          </WorkspaceIconButton>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="records-repository-filter-panel flex max-h-[75vh] w-[min(42rem,calc(100vw-2rem))] flex-col gap-3 overflow-y-auto p-4"
        >
          {filterSlot}
        </PopoverContent>
      </Popover>
      <Popover>
        <PopoverTrigger asChild>
          <WorkspaceIconButton label="Saved views">
            <Bookmark aria-hidden="true" />
          </WorkspaceIconButton>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="w-[min(22rem,calc(100vw-2rem))] space-y-3"
        >
          {savedViews}
        </PopoverContent>
      </Popover>
      <WorkspaceIconButton label="Save search" onClick={onSaveSearch}>
        <Save aria-hidden="true" />
      </WorkspaceIconButton>
    </CompactWorkspaceToolbar>
  );
}
