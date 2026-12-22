import { Link, NavLink } from "react-router-dom";
import { Database, Wifi, X } from "lucide-react";
import { IS_DEMO } from "../../data/mode";
import { BrandMark } from "../ui/BrandMark";
import { cn } from "../ui/cn";
import { NAV_ITEMS } from "./navItems";

export const APP_VERSION = "0.1.0";

export interface SidebarProps {
  /** Called after any navigation link is chosen (lets the mobile drawer close). */
  onNavigate?: () => void;
  /** When provided, a close button is rendered in the brand row (mobile drawer). */
  onClose?: () => void;
  className?: string;
}

/**
 * Ink-surface navigation column: brand, primary routes (NavLink sets
 * aria-current="page"), and a footer showing the data mode + version.
 * Dark in both themes; focus rings use the lighter ink-surface color.
 */
export function Sidebar({ onNavigate, onClose, className }: SidebarProps) {
  return (
    <div
      data-surface="ink"
      className={cn("flex h-full min-h-0 flex-col bg-sidebar text-sidebar-fg", className)}
    >
      {/* Brand row — same 56px height as the topbar. */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-sidebar-border px-4">
        <Link
          to="/"
          onClick={onNavigate}
          aria-label="LedgerLens — Dashboard"
          className="flex min-w-0 items-center gap-2.5 rounded-lg py-1 text-sidebar-fg no-underline transition-colors hover:text-white"
        >
          <BrandMark className="ll-mark-shadow h-8 w-8" />
          <span className="font-display text-[1.35rem] font-semibold leading-none tracking-[-0.01em]">
            LedgerLens
          </span>
        </Link>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="ml-auto inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sidebar-muted transition-colors hover:bg-sidebar-hover hover:text-sidebar-fg"
          >
            <X aria-hidden="true" className="h-5 w-5" />
          </button>
        ) : null}
      </div>

      <nav aria-label="Primary" className="scrollbar-thin flex-1 overflow-y-auto px-3 py-4">
        <p className="px-3 pb-2 text-[0.6875rem] font-semibold uppercase tracking-[0.16em] text-sidebar-muted">
          Workspace
        </p>
        <ul className="space-y-0.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "group relative flex min-h-9 items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium no-underline transition-colors duration-150",
                      isActive
                        ? "bg-sidebar-active text-sidebar-fg-active"
                        : "text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-fg",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <span
                        aria-hidden="true"
                        className={cn(
                          "absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-sidebar-accent transition-opacity duration-150",
                          isActive ? "opacity-100" : "opacity-0",
                        )}
                      />
                      <Icon
                        aria-hidden="true"
                        className={cn(
                          "h-[18px] w-[18px] shrink-0 transition-colors duration-150",
                          isActive ? "text-sidebar-accent" : "text-sidebar-muted group-hover:text-sidebar-fg",
                        )}
                      />
                      <span className="truncate">{item.label}</span>
                    </>
                  )}
                </NavLink>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="shrink-0 border-t border-sidebar-border p-3">
        <div className="rounded-lg border border-sidebar-border bg-white/[0.03] px-3 py-2.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-sidebar-fg">
            {IS_DEMO ? (
              <Database aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-sidebar-accent" />
            ) : (
              <Wifi aria-hidden="true" className="h-3.5 w-3.5 shrink-0 text-emerald-300" />
            )}
            <span>{IS_DEMO ? "Demo snapshot" : "Live API"}</span>
            <span
              aria-hidden="true"
              className={cn(
                "ml-auto h-1.5 w-1.5 rounded-full",
                IS_DEMO ? "bg-sidebar-accent" : "bg-emerald-400",
              )}
            />
          </div>
          <p className="mt-1 text-[0.6875rem] leading-4 text-sidebar-muted">
            {IS_DEMO
              ? "Sample data, stored in this browser only."
              : "Connected to your local LedgerLens service."}
          </p>
        </div>
        <p className="mt-2.5 flex items-center justify-between px-1 text-[0.6875rem] leading-4 text-sidebar-muted">
          <span>Version {APP_VERSION}</span>
          <span>Preview build</span>
        </p>
      </div>
    </div>
  );
}
