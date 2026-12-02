import { Link } from "wouter";
import { useAuth } from "@/context/use-auth";
import { hasPermission } from "@/lib/permissions";

export function RecordsNavigation({ current }: { current: string }) {
  const { user } = useAuth();
  const items = [
    ["home", "/records/home", "My workspace"],
    ["repository", "/records", "Repository"],
    ["registry", "/records/registry", "Digital registry"],
    ["approvals", "/workflows/approvals", "Approvals"],
    ["governance", "/records/governance", "Disposition & holds"],
    ...(hasPermission(user, "SL_Records.manage_record_configuration")
      ? [["configuration", "/records/configuration", "Configuration"]]
      : []),
  ];
  return (
    <nav
      aria-label="EDRMS areas"
      className="flex flex-wrap gap-1 border-b pb-2 text-sm"
    >
      {items.map(([key, href, title]) => (
        <Link
          key={key}
          href={href}
          aria-current={current === key ? "page" : undefined}
          className={`rounded-md px-3 py-2 font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${current === key ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`}
        >
          {title}
        </Link>
      ))}
    </nav>
  );
}
