import { forwardRef, type ComponentPropsWithoutRef } from "react";
import { usePageFlow, WorkspacePageNavigationTarget } from "./page-flow";
import { useDialogPresentation } from "@/components/ui/dialog";

/** A semantic heading with contextual Back navigation for ERP task pages. */
export const ERPPageTitle = forwardRef<
  HTMLHeadingElement,
  ComponentPropsWithoutRef<"h1"> & { backHref?: string }
>(({ backHref, ...props }, ref) => {
  const flow = usePageFlow();
  const dialog = useDialogPresentation();
  const title = <h1 ref={ref} {...props} />;
  if (!flow || (dialog && !dialog.page)) return title;
  return (
    <div className="erp-page-title">
      <WorkspacePageNavigationTarget
        backHref={backHref}
        pageId={dialog?.page ? dialog.id : undefined}
      />
      {title}
    </div>
  );
});
ERPPageTitle.displayName = "ERPPageTitle";
