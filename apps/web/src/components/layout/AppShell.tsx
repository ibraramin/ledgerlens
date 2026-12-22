import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Outlet, useLocation } from "react-router-dom";
import { LAYER_ATTRIBUTE, useFocusTrap } from "../ui/useFocusTrap";
import { DemoBanner } from "./DemoBanner";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";

const MOBILE_NAV_ID = "mobile-navigation";

interface MobileNavigationProps {
  open: boolean;
  onClose: () => void;
}

/** Slide-over navigation for viewports below lg: focus-trapped, Escape/backdrop closes. */
function MobileNavigation({ open, onClose }: MobileNavigationProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  useFocusTrap({ active: open, containerRef: panelRef, onEscape: onClose });

  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
      <div className="absolute inset-0 animate-fade-in bg-scrim" aria-hidden="true" onClick={onClose} />
      <div
        ref={panelRef}
        id={MOBILE_NAV_ID}
        {...{ [LAYER_ATTRIBUTE]: "true" }}
        className="absolute inset-y-0 left-0 flex w-[min(18rem,86vw)] animate-slide-in-left flex-col shadow-lift"
      >
        <Sidebar onClose={onClose} onNavigate={onClose} />
      </div>
    </div>,
    document.body,
  );
}

/**
 * Application frame: skip link, ink sidebar (fixed >= lg, drawer below lg),
 * sticky topbar, and the main column. The demo banner sits at the top of the
 * main content, above every page title; <main> is the skip-link target.
 */
export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();

  // Close the drawer whenever the route changes (link chosen, back/forward).
  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  return (
    <div className="min-h-dvh bg-bg">
      <a
        href="#main-content"
        className="fixed left-4 top-4 z-[100] inline-flex h-10 -translate-y-24 items-center rounded-lg bg-accent px-4 text-sm font-medium text-accent-fg opacity-0 shadow-pop transition-transform duration-150 no-underline focus:translate-y-0 focus:opacity-100"
      >
        Skip to main content
      </a>

      {/* Desktop sidebar: fixed 240px column. */}
      <aside
        aria-label="Sidebar"
        className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-40 lg:flex lg:w-60 lg:flex-col lg:border-r lg:border-sidebar-border"
      >
        <Sidebar />
      </aside>

      <MobileNavigation open={mobileOpen} onClose={() => setMobileOpen(false)} />

      {/* Main column: offset by the sidebar width on >= lg. */}
      <div className="flex min-h-dvh flex-col lg:pl-60">
        <Topbar menuOpen={mobileOpen} onOpenMenu={() => setMobileOpen(true)} menuId={MOBILE_NAV_ID} />
        <main id="main-content" tabIndex={-1} className="flex-1 focus:outline-none">
          <div className="mx-auto w-full max-w-[1440px] px-4 pb-14 pt-5 sm:px-6 lg:px-8 lg:pt-7">
            <DemoBanner />
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
