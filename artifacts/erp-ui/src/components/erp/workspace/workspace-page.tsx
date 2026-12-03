/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import type { ReactNode } from "react";
import { ERPPageHeader } from "@/components/erp/workspace/workspace-ui";

export function ERPWorkspacePage({
  title,
  description,
  actions,
  primaryAction,
  tabs,
  children,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  primaryAction?: ReactNode;
  tabs?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="compact-workspace-page space-y-3">
      <ERPPageHeader
        title={title}
        description={description}
        actions={actions}
        primaryAction={primaryAction}
        tabs={tabs}
      />
      {children}
    </div>
  );
}
