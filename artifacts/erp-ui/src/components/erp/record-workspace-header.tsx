import { ERPPageTitle } from "@/components/erp/workspace/page-title";
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import type { ReactNode } from "react";

export function RecordWorkspaceHeader({
  backHref,
  title,
  subtitle,
  badges,
  actions,
}: {
  backHref: string;
  title: ReactNode;
  subtitle?: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 border-b pb-4">
      <div className="flex min-w-0 items-start gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <ERPPageTitle
              backHref={backHref}
              className="text-2xl font-semibold tracking-tight"
            >
              {title}
            </ERPPageTitle>
            {badges}
          </div>
          {subtitle ? (
            <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>
          ) : null}
        </div>
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}
