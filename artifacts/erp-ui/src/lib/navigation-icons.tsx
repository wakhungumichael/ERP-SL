import {
  Activity, Archive, ArrowLeftRight, BarChart3, BellRing, BookOpenCheck, Boxes,
  Building2, CalendarDays, ChartNoAxesCombined, CircleHelp, ClipboardCheck,
  ClipboardList, ContactRound, CreditCard, FileCheck2, FileClock, FileCog,
  FileInput, FilePenLine, FileStack, FileText, Fingerprint, FolderKanban,
  FolderOpen, GraduationCap, HandCoins, House, Landmark, LayoutDashboard,
  LayoutGrid, ListChecks, LockKeyhole, Monitor, Network, Package, PackageCheck,
  PanelLeft, Plug, Receipt, RefreshCw, Scale, ScanLine, Settings, ShieldAlert,
  ShieldCheck, ShoppingCart, SlidersHorizontal, Store, Ticket, Truck, UserCog,
  UserRound, Users, Warehouse, Workflow, Wrench, Factory,
  type LucideIcon,
} from 'lucide-react';

const icons = {
  Activity, Archive, ArrowLeftRight, BarChart3, BellRing, BookOpenCheck, Boxes,
  Building2, CalendarDays, ChartNoAxesCombined, CircleHelp, ClipboardCheck,
  ClipboardList, ContactRound, CreditCard, FileCheck2, FileClock, FileCog,
  FileInput, FilePenLine, FileStack, FileText, Fingerprint, FolderKanban,
  FolderOpen, GraduationCap, HandCoins, House, Landmark, LayoutDashboard,
  LayoutGrid, ListChecks, LockKeyhole, Monitor, Network, Package, PackageCheck,
  PanelLeft, Plug, Receipt, RefreshCw, Scale, ScanLine, Settings, ShieldAlert,
  ShieldCheck, ShoppingCart, SlidersHorizontal, Store, Ticket, Truck, UserCog,
  UserRound, Users, Warehouse, Workflow, Wrench, Factory,
} satisfies Record<string, LucideIcon>;
type IconName = keyof typeof icons;

// Specific destinations take precedence over module-level fallbacks. Keep these
// independent of translated display labels and tenant-controlled menu names.
const routes: Record<string, IconName> = {
  '/home': 'House', '/dashboard': 'LayoutDashboard',
  '/records': 'FileStack', '/records/home': 'FolderOpen', '/records/registry': 'BookOpenCheck',
  '/records/governance': 'ShieldCheck', '/records/configuration': 'FileCog', '/records/capture': 'ScanLine', '/records/integrations': 'Plug',
  '/workflows/approvals': 'ClipboardCheck', '/platform/workflows': 'Workflow', '/platform/signatures': 'FilePenLine', '/signing': 'FilePenLine',
  '/weighbridge/overview': 'LayoutDashboard', '/weighbridge/transactions': 'ClipboardList', '/weighbridge/weighment-entry': 'Scale', '/weighbridge/weight-capture': 'Scale', '/weighbridge/customers': 'Users', '/weighbridge/vehicles': 'Truck', '/weighbridge/live': 'Activity', '/weighbridge/reports': 'BarChart3', '/weighbridge/settings': 'Settings', '/weighbridge/overweight-log': 'ShieldAlert', '/weighbridge/discrepancies': 'FileClock',
  '/sales/estimates': 'FilePenLine', '/sales/orders': 'ShoppingCart', '/sales/recurring': 'RefreshCw', '/sales/statements': 'FileText', '/sales/customers': 'Users', '/sales/products': 'Package',
  '/inventory/overview': 'LayoutDashboard', '/inventory/stock': 'Boxes', '/inventory/warehouses': 'Warehouse', '/inventory/movements': 'ArrowLeftRight',
  '/finance/overview': 'LayoutDashboard', '/finance/transactions': 'BookOpenCheck', '/finance/chart-of-accounts': 'ListChecks', '/payments/invoices': 'Receipt', '/finance/receivables': 'FileInput', '/finance/payables': 'HandCoins', '/finance/payment-methods': 'CreditCard', '/finance/budgets': 'Landmark', '/finance/reports': 'BarChart3', '/finance/posting-rules': 'SlidersHorizontal',
  '/crm/dashboard': 'LayoutDashboard', '/crm/companies': 'Building2', '/crm/people': 'ContactRound', '/crm/suppliers': 'Truck', '/crm/opportunities': 'ChartNoAxesCombined', '/crm/follow-ups': 'FileClock', '/crm/performance': 'BarChart3',
  '/ticketing/overview': 'LayoutDashboard', '/ticketing/queue': 'Ticket', '/ticketing/forms': 'ClipboardList', '/ticketing/automation': 'Workflow', '/ticketing/settings': 'Settings', '/reports/dashboard': 'BarChart3',
  '/hr/employees': 'Users', '/hr/leave': 'CalendarDays', '/hr/requests': 'FileInput', '/hr/my-payslips': 'Receipt', '/hr/settings': 'Settings', '/hr/staff': 'ContactRound',
  '/procurement/requisitions': 'ClipboardList', '/procurement/vendors': 'Building2', '/procurement/purchase-orders': 'ShoppingCart', '/procurement/receipts': 'PackageCheck', '/procurement/bills': 'Receipt', '/procurement/payment-queue': 'HandCoins', '/procurement/approval-rules': 'SlidersHorizontal', '/procurement/departments': 'Building2', '/procurement/configuration': 'Settings',
  '/projects': 'FolderKanban', '/projects/overview': 'LayoutDashboard', '/projects/tasks': 'ListChecks', '/projects/my-tasks': 'ClipboardCheck', '/projects/team-tasks': 'Users', '/projects/board': 'PanelLeft', '/projects/calendar': 'CalendarDays', '/projects/follow-ups': 'FileClock', '/projects/reports': 'BarChart3',
  '/platform/billing': 'CreditCard', '/platform/tenants': 'Building2', '/platform/industries': 'Factory', '/platform/workspace': 'PanelLeft', '/platform/modules': 'Package', '/platform/plans': 'ClipboardList', '/platform/subscriptions': 'RefreshCw', '/platform/licenses': 'FileCheck2', '/platform/products': 'Boxes', '/platform/integrations': 'Plug', '/platform/organization-settings': 'Settings', '/platform/organization-structure': 'Network', '/platform/users': 'Users', '/platform/roles': 'UserCog', '/platform/audit': 'FileClock',
  '/siem/overview': 'LayoutDashboard', '/siem/soc': 'ShieldCheck', '/siem/events': 'Activity', '/siem/alerts': 'BellRing', '/siem/incidents': 'ShieldAlert', '/siem/endpoints': 'Monitor', '/siem/groups': 'Users', '/siem/vulnerabilities': 'LockKeyhole', '/siem/rules': 'SlidersHorizontal', '/siem/training': 'GraduationCap', '/siem/integrations': 'Plug',
};
const sections: Record<string, IconName> = {
  'workspace-home': 'House', dashboard: 'LayoutDashboard', records: 'FileStack', edrms: 'FileStack',
  workflows: 'Workflow', weighbridge: 'Scale', sales: 'ShoppingCart', inventory: 'Boxes', finance: 'Landmark',
  crm: 'ContactRound', ticketing: 'Ticket', reports: 'BarChart3', hr: 'Users', procurement: 'ClipboardList',
  manufacturing: 'Factory', retail: 'Store', 'projects-tasks': 'FolderKanban', projects: 'FolderKanban',
  '/siem/reports': 'ChartNoAxesCombined', '/siem/governance': 'ClipboardCheck', '/siem/fim': 'FileText', '/siem/sca': 'ListChecks', '/siem/mitre': 'Network',
  'siem-overview': 'LayoutDashboard', 'siem-operations': 'ShieldAlert', 'siem-endpoints': 'Monitor',
  'siem-threats': 'ShieldCheck', 'siem-monitoring': 'Activity', 'siem-assurance': 'ClipboardCheck',
  'siem-reporting': 'ChartNoAxesCombined', 'siem-support': 'GraduationCap', 'siem-configuration': 'Settings',
  '/siem/hunting': 'Activity', '/siem/intelligence': 'ShieldCheck', '/siem/deployment': 'Monitor',
  '/siem/compliance': 'ListChecks', '/siem/audit-evidence': 'FileCheck2', '/siem/incident-reports': 'FileText',
  '/siem/scheduled-reports': 'CalendarDays', '/siem/knowledge': 'BookOpenCheck', '/siem/data-sources': 'Plug',
  '/siem/alert-policies': 'SlidersHorizontal', '/siem/notifications': 'BellRing', '/siem/health': 'Activity', '/siem/engine': 'Settings',
  platform: 'Settings', siem: 'ShieldCheck', signing: 'Fingerprint', services: 'Wrench', budgeting: 'Landmark',
};
const generic: Record<string, IconName> = {
  overview: 'LayoutDashboard', dashboard: 'LayoutDashboard', settings: 'Settings', configuration: 'Settings',
  reports: 'BarChart3', analytics: 'BarChart3', users: 'Users', customers: 'Users', staff: 'ContactRound',
  vehicles: 'Truck', invoices: 'Receipt', tasks: 'ListChecks', calendar: 'CalendarDays', integrations: 'Plug',
};

export function navigationIconName(value: string): IconName {
  const key = value.toLowerCase().split(/[?#]/)[0].replace(/\/$/, '') || '/home';
  if (routes[key]) return routes[key];
  if (sections[key]) return sections[key];
  const parts = key.split('/').filter(Boolean);
  return generic[parts.at(-1) || ''] || sections[parts[0]] || 'LayoutGrid';
}

export function NavigationIcon({ path, className }: { path: string; className?: string }) {
  const name = navigationIconName(path);
  const Icon = icons[name];
  return <Icon className={className} aria-hidden="true" data-navigation-icon={name} />;
}
