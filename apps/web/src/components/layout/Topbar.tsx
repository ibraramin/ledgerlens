import { Link, useLocation, useNavigate } from "react-router-dom";
import { LogOut, Menu, Moon, Search, Sun } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";
import { useTheme } from "../../theme";
import { Button } from "../ui/Button";
import { cn } from "../ui/cn";
import { findNavItem } from "./navItems";

export interface TopbarProps {
  /** Mobile drawer open state; drives aria-expanded on the menu button. */
  menuOpen: boolean;
  onOpenMenu: () => void;
  /** Id of the mobile drawer element, referenced by aria-controls. */
  menuId?: string;
}

const ICON_BUTTON =
  "inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-muted transition-colors duration-150 hover:bg-raised hover:text-text";

/**
 * Sticky top bar for the main column: mobile menu trigger, current section,
 * global search entry point, theme toggle and the account cluster.
 */
export function Topbar({ menuOpen, onOpenMenu, menuId = "mobile-navigation" }: TopbarProps) {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();
  const current = findNavItem(location.pathname);

  const handleSignOut = () => {
    logout();
    navigate("/login", { replace: true });
  };

  const themeLabel = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border bg-bg/85 px-3 backdrop-blur-md sm:px-5 lg:px-8">
      <button
        type="button"
        onClick={onOpenMenu}
        aria-label="Open navigation"
        aria-expanded={menuOpen}
        aria-controls={menuId}
        className={cn(ICON_BUTTON, "-ml-1 text-text lg:hidden")}
      >
        <Menu aria-hidden="true" className="h-5 w-5" />
      </button>

      <div className="min-w-0 flex-1">
        {current ? (
          <span className="block truncate text-sm font-medium text-muted" aria-hidden="true">
            {current.label}
          </span>
        ) : null}
      </div>

      <div className="flex items-center gap-1 sm:gap-1.5">
        <Link
          to="/search"
          className="inline-flex h-9 shrink-0 items-center gap-2 rounded-lg border border-border bg-surface px-2.5 text-[0.8125rem] font-medium text-muted no-underline shadow-xs transition-colors duration-150 hover:border-control hover:text-text sm:px-3"
        >
          <Search aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span className="sr-only md:not-sr-only">Search documents</span>
        </Link>

        <button
          type="button"
          onClick={toggleTheme}
          aria-label={themeLabel}
          title={themeLabel}
          className={ICON_BUTTON}
        >
          {theme === "dark" ? (
            <Sun aria-hidden="true" className="h-[18px] w-[18px]" />
          ) : (
            <Moon aria-hidden="true" className="h-[18px] w-[18px]" />
          )}
        </button>

        {user ? (
          <div className="ml-0.5 flex items-center gap-1 border-l border-border pl-2 sm:pl-3">
            <span
              className="hidden max-w-[13rem] truncate px-1 text-[0.8125rem] text-muted lg:inline-block"
              title={`${user.email} — Preview sign-in (P6)`}
            >
              {user.email}
            </span>
            <Button
              variant="ghost"
              size="sm"
              onClick={handleSignOut}
              leftIcon={<LogOut />}
              title="Sign out — Preview sign-in (P6)"
            >
              <span className="sr-only sm:not-sr-only">Sign out</span>
            </Button>
          </div>
        ) : null}
      </div>
    </header>
  );
}
