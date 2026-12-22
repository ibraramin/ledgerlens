import {
  Activity,
  FileText,
  LayoutDashboard,
  ListChecks,
  Scale,
  Search,
  Settings,
  Upload,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  to: string;
  /** Sidebar + topbar label. "Review queue" and "Search" are also the page <h1>s. */
  label: string;
  icon: LucideIcon;
  /** Match the exact path only (dashboard), so it isn't active on every route. */
  end?: boolean;
}

/** Primary navigation, in task order: overview → capture → review → find → reconcile → operate. */
export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/upload", label: "Upload", icon: Upload },
  { to: "/documents", label: "Documents", icon: FileText },
  { to: "/review", label: "Review queue", icon: ListChecks },
  { to: "/search", label: "Search", icon: Search },
  { to: "/reconcile", label: "Reconcile", icon: Scale },
  { to: "/jobs", label: "Jobs", icon: Activity },
  { to: "/settings", label: "Settings", icon: Settings },
];

/** Longest-prefix match for the topbar's current-section label. */
export function findNavItem(pathname: string): NavItem | undefined {
  const normalized = pathname.replace(/\/+$/, "") || "/";
  const exact = NAV_ITEMS.find((item) => item.to === normalized);
  if (exact) return exact;
  return NAV_ITEMS.find(
    (item) => !item.end && item.to !== "/" && normalized.startsWith(`${item.to}/`),
  );
}
