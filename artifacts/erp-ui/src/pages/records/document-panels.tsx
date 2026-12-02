import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { readable, type Field } from "./shared";

export function documentValue(value: unknown, field?: Field): string {
  if (value == null || value === "") return "Not set";
  if (Array.isArray(value))
    return value.map((item) => documentValue(item, field)).join(", ") || "None";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object")
    return (
      Object.entries(value)
        .filter(([key]) => !["id", "tenant", "user_id"].includes(key))
        .map(([key, item]) => `${readable(key)}: ${documentValue(item)}`)
        .join("; ") || "No details provided"
    );
  return (
    field?.options?.find((option) => String(option.value) === String(value))
      ?.label || String(value)
  );
}

export function DocumentPager({
  label,
  items,
  pageSize = 3,
  empty = "Nothing to show yet.",
}: {
  label: string;
  items: ReactNode[];
  pageSize?: number;
  empty?: string;
}) {
  const [page, setPage] = useState(1);
  const pages = Math.max(1, Math.ceil(items.length / pageSize));
  useEffect(() => setPage((current) => Math.min(current, pages)), [pages]);
  const start = (page - 1) * pageSize;
  return (
    <div className="records-panel-pages" aria-label={label}>
      {!items.length && <p>{empty}</p>}
      <div className="records-panel-page-items">
        {items.slice(start, start + pageSize)}
      </div>
      {items.length > pageSize && (
        <nav
          className="records-history-pagination"
          aria-label={`${label} pagination`}
        >
          <span>
            {start + 1}–{Math.min(start + pageSize, items.length)} of{" "}
            {items.length}
          </span>
          <Button
            variant="outline"
            size="sm"
            aria-label={`Previous ${label.toLowerCase()} page`}
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            aria-label={`Next ${label.toLowerCase()} page`}
            disabled={page >= pages}
            onClick={() => setPage(page + 1)}
          >
            Next
          </Button>
        </nav>
      )}
    </div>
  );
}

export function DocumentSection({
  title,
  summary,
  children,
  actions,
  label = "View details",
}: {
  title: string;
  summary?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <section className="records-panel-section">
      <h3>{title}</h3>
      {summary && <div className="records-panel-summary">{summary}</div>}
      <div className="flex flex-wrap gap-2">
        {actions}
        <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
          {label}
        </Button>
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
          </DialogHeader>
          <div className="records-section-details space-y-4">{children}</div>
        </DialogContent>
      </Dialog>
    </section>
  );
}

export function DocumentFields({
  label,
  fields,
  pageSize = 4,
}: {
  label: string;
  fields: Array<[string, ReactNode]>;
  pageSize?: number;
}) {
  return (
    <DocumentPager
      label={label}
      pageSize={pageSize}
      items={fields.map(([name, value]) => (
        <dl className="records-panel-field" key={name}>
          <dt>{name}</dt>
          <dd>
            {typeof value === "string" && value.length > 120 ? (
              <DocumentSection
                title={name}
                summary={value}
                label={`Read full ${name.toLowerCase()}`}
              >
                {value}
              </DocumentSection>
            ) : (
              value || "Not set"
            )}
          </dd>
        </dl>
      ))}
    />
  );
}
