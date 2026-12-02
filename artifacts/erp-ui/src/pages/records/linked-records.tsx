import { useState } from "react";
import { Link } from "wouter";
import { useAuth } from "@/context/use-auth";
import { hasPermission } from "@/lib/permissions";
import { useToast } from "@/hooks/use-toast";
import { Button } from "@/components/ui/button";
import { SearchChoice } from "./experience";
import { ListingPagination } from "@/components/erp/listing/pagination";
import { Pick, RecordDocument, recordsApi, useRecords } from "./shared";

export function LinkedRecords({
  project,
  task,
}: {
  project?: string;
  task?: string;
}) {
  const { token, user } = useAuth();
  const { toast } = useToast();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const allowed = hasPermission(user, "SL_Records.view_document");
  const query = useRecords<{ count: number; results: RecordDocument[] }>(
    `documents/?${new URLSearchParams({ ...(project ? { project } : { task: task || "" }), page: String(page), page_size: "10" })}`,
    allowed,
  );
  if (!allowed) return null;
  return (
    <div className="space-y-3 rounded-xl border p-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="font-semibold">Repository documents</h3>
          <p className="text-sm text-muted-foreground">
            Shared document identities and versions linked to this work.
          </p>
        </div>
        <Link href="/records">
          <Button variant="outline" size="sm">
            Open repository
          </Button>
        </Link>
      </div>
      {query.isError ? (
        <p className="text-sm text-muted-foreground">{query.error.message}</p>
      ) : (
        query.data?.results.map((d) => (
          <p key={d.id}>
            <Link href={`/records/${d.id}`} className="text-primary underline">
              {d.reference} · {d.title}
            </Link>
            <span className="ml-2 text-sm text-muted-foreground">
              Version {d.current_version}
            </span>
          </p>
        ))
      )}
      {!query.isError && (
        <ListingPagination
          page={page}
          pageSize={10}
          totalCount={query.data?.count || 0}
          onPage={setPage}
          onPageSize={() => {}}
        />
      )}
      {hasPermission(user, "SL_Records.change_document") && (
        <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-end">
          <SearchChoice
            kind="document"
            label="Link an existing repository document"
            value={selected}
            onChange={setSelected}
          />
          <Button
            disabled={!selected || busy}
            variant="outline"
            onClick={async () => {
              setBusy(true);
              try {
                await recordsApi(
                  token,
                  `documents/${selected}/links/`,
                  "POST",
                  project
                    ? { project: Number(project) }
                    : { task: Number(task) },
                );
                setSelected("");
                await query.refetch();
              } catch (e) {
                toast({
                  title: "Document could not be linked",
                  description: (e as Error).message,
                  variant: "destructive",
                });
              } finally {
                setBusy(false);
              }
            }}
          >
            Link document
          </Button>
        </div>
      )}
    </div>
  );
}
