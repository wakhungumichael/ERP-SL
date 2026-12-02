/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import type { ReactNode } from "react";
import { ERPPageHeader } from "@/components/erp/workspace/workspace-ui";

export function ERPWorkspacePage({
  title,
  description,
  actions,
  primaryAction,
  children,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  primaryAction?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="space-y-5">
      <ERPPageHeader
        title={title}
        description={description}
        actions={actions}
        primaryAction={primaryAction}
      />
      {children}
    </div>
  );
}
