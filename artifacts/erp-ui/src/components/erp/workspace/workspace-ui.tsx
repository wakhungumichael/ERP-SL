import { CompactWorkspaceHeading } from './compact-workspace';
/* Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu. */
import { createContext, useContext, type ReactNode } from "react";
import {
  ERPListingActions,
  ERPToolbarDock,
} from "@/components/erp/listing/listing-scope";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

/** Section navigation inherited by settings tools without duplicating their headings. */
export const WorkspacePageNavigation = createContext<{ tabs?: ReactNode; backAction?: ReactNode }>({});

export function ERPPageHeader({
  title,
  description,
  actions,
  primaryAction,
  tabs,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  primaryAction?: ReactNode;
  tabs?: ReactNode;
}) {
  const navigation = useContext(WorkspacePageNavigation);
  return (
    <>
      <CompactWorkspaceHeading title={title} leading={navigation.backAction} tabs={tabs ?? navigation.tabs} description={description} actions={primaryAction || actions ? (
          <div className="flex shrink-0 items-center gap-2">
            {primaryAction}
            {actions ? <ERPListingActions>{actions}</ERPListingActions> : null}
          </div>
        ) : undefined} />
      <ERPToolbarDock />
    </>
  );
}

export function ERPMetricCard({
  label,
  value,
  detail,
  icon,
}: {
  label: ReactNode;
  value: ReactNode;
  detail?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <Card className="min-w-0 border-border/70 shadow-sm">
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
              {label}
            </p>
            <p className="mt-2 truncate text-2xl font-bold tracking-tight text-foreground">
              {value}
            </p>
            {detail ? (
              <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
            ) : null}
          </div>
          {icon ? (
            <div className="rounded-lg bg-primary/10 p-2 text-primary">
              {icon}
            </div>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}

export function ERPPanel({
  title,
  actions,
  children,
  className,
}: {
  title: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <Card
      className={`overflow-hidden border-border/70 shadow-sm ${className ?? ""}`}
    >
      <CardHeader className="flex-row items-center justify-between gap-3 border-b bg-muted/20 px-4 py-3">
        <CardTitle className="text-sm font-semibold">{title}</CardTitle>
        {actions ? (
          <div className="flex shrink-0 items-center gap-2">{actions}</div>
        ) : null}
      </CardHeader>
      {children}
    </Card>
  );
}
