import { useId, useLayoutEffect, type ReactNode } from "react";
import { Printer, RefreshCw, Save } from "lucide-react";
import { useListingScope } from "@/components/erp/listing/listing-scope";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/use-auth";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuCheckboxItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Uses the shared table's column preferences without adding a second toolbar. */
export function RepositoryToolbar({
  searchSlot,
  filterSlot,
  onSaveSearch,
  savedViews,
  onExport,
  selectedCount,
  statusSlot,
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
  label?: string;
  exportLabel?: string;
  allowExport?: boolean;
}) {
  const scope = useListingScope();
  const { role } = useAuth();
  const canExport = role === "superadmin" || role === "tenant_admin";
  const showExport = allowExport ?? canExport;
  const id = useId();
  useLayoutEffect(() => {
    scope?.toolbar(id, true);
    return () => scope?.toolbar(id, false);
  }, [id, scope?.toolbar]);
  const table = scope?.primary;
  return (
    <div
      className="records-repository-toolbar"
      role="toolbar"
      aria-label={label}
    >
      <div className="records-repository-search">{searchSlot}</div>
      {statusSlot}
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="outline">Filters</Button>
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
          <Button variant="outline">Saved views</Button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="w-[min(22rem,calc(100vw-2rem))] space-y-3"
        >
          {savedViews}
        </PopoverContent>
      </Popover>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" aria-label="Choose displayed columns">
            Columns
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {table?.columns.map((label, index) =>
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
      <div className="records-repository-utilities">
        <Button variant="ghost" onClick={onSaveSearch}>
          <Save size={16} aria-hidden="true" /> Save search
        </Button>
        {showExport && (
          <Button
            variant="ghost"
            className="records-repository-export"
            aria-label={exportLabel === "Export" ? undefined : exportLabel}
            title={
              exportLabel !== "Export"
                ? exportLabel
                : selectedCount
                  ? "Export selected rows on this page as CSV"
                  : "Export this page as CSV"
            }
            onClick={onExport}
          >
            <span aria-hidden="true">↓</span> Export
            {selectedCount ? ` (${selectedCount})` : ""}
          </Button>
        )}
        <Button
          variant="ghost"
          className="records-repository-icon-action"
          aria-label="Refresh records"
          title="Refresh records"
          onClick={() => table?.refresh()}
        >
          <RefreshCw size={16} aria-hidden="true" />
        </Button>
        {canExport && (
          <Button
            variant="ghost"
            className="records-repository-icon-action"
            aria-label="Print displayed rows"
            title="Print displayed rows"
            onClick={() => table?.print()}
          >
            <Printer size={16} aria-hidden="true" />
          </Button>
        )}
      </div>
    </div>
  );
}
