import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { MoreHorizontal, RefreshCw, Trash2 } from "lucide-react";
import { Spinner, cn } from "../../components/ui";

export interface RowActionsMenuProps {
  /** Document filename; used in the trigger's accessible name and the menu label. */
  filename: string;
  /** Shows a spinner and blocks re-opening while a row action is in flight. */
  pending?: boolean;
  onReprocess: () => void;
  onDelete: () => void;
}

const MENU_WIDTH = 216;
const MENU_HEIGHT = 96;
const VIEWPORT_MARGIN = 8;

interface MenuPosition {
  top: number;
  left: number;
}

/**
 * Row overflow menu (kebab). Trigger is always visible and keyboard focusable
 * with an accessible name "Actions for <filename>". The menu is portalled so a
 * virtualized/scrollable table can never clip it; Arrow keys move between
 * items, Escape closes and returns focus to the trigger.
 */
export function RowActionsMenu({ filename, pending = false, onReprocess, onDelete }: RowActionsMenuProps) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<MenuPosition>({ top: 0, left: 0 });
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const close = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) buttonRef.current?.focus();
  }, []);

  const openMenu = useCallback(() => {
    const button = buttonRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const viewportWidth = typeof window !== "undefined" ? window.innerWidth : 1024;
    const viewportHeight = typeof window !== "undefined" ? window.innerHeight : 768;
    const left = Math.max(
      VIEWPORT_MARGIN,
      Math.min(rect.right - MENU_WIDTH, viewportWidth - MENU_WIDTH - VIEWPORT_MARGIN),
    );
    let top = rect.bottom + 4;
    if (top + MENU_HEIGHT > viewportHeight - VIEWPORT_MARGIN) {
      top = Math.max(VIEWPORT_MARGIN, rect.top - MENU_HEIGHT - 4);
    }
    setPosition({ top, left });
    setOpen(true);
  }, []);

  // Focus the first item after the menu mounts.
  useEffect(() => {
    if (!open) return;
    const first = menuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]');
    first?.focus();
  }, [open]);

  // Close on outside pointer down, Escape, scroll or resize.
  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (menuRef.current?.contains(target) || buttonRef.current?.contains(target)) return;
      close(false);
    };
    const handleViewportChange = () => close(false);
    const handleKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close(true);
      }
    };
    document.addEventListener("pointerdown", handlePointerDown, true);
    document.addEventListener("keydown", handleKey);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown, true);
      document.removeEventListener("keydown", handleKey);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [open, close]);

  const handleMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [],
    );
    if (items.length === 0) return;
    const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement);
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      const next = (currentIndex + delta + items.length) % items.length;
      items[next]?.focus();
      return;
    }
    if (event.key === "Home") {
      event.preventDefault();
      items[0]?.focus();
      return;
    }
    if (event.key === "End") {
      event.preventDefault();
      items[items.length - 1]?.focus();
      return;
    }
    if (event.key === "Tab") {
      close(false);
    }
  };

  const itemClass =
    "flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm transition-colors focus-visible:bg-raised";

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        data-testid="documents-row-actions"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Actions for ${filename}`}
        disabled={pending}
        onClick={(event) => {
          event.stopPropagation();
          if (open) close(true);
          else openMenu();
        }}
        className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted transition-colors hover:bg-raised hover:text-text disabled:cursor-not-allowed disabled:opacity-55"
      >
        {pending ? (
          <Spinner size="sm" />
        ) : (
          <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
        )}
      </button>
      {open
        ? createPortal(
            <div
              ref={menuRef}
              role="menu"
              aria-label={`Actions for ${filename}`}
              data-testid="documents-row-menu"
              onKeyDown={handleMenuKeyDown}
              className={cn(
                "fixed z-[70] w-[13.5rem] rounded-xl border border-border bg-surface p-1 shadow-pop",
              )}
              style={{ top: position.top, left: position.left }}
            >
              <button
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => {
                  close(true);
                  onReprocess();
                }}
                className={cn(itemClass, "text-text hover:bg-raised")}
              >
                <RefreshCw aria-hidden="true" className="h-4 w-4 shrink-0 text-muted" />
                Reprocess document
              </button>
              <button
                type="button"
                role="menuitem"
                tabIndex={-1}
                onClick={() => {
                  close(false);
                  onDelete();
                }}
                className={cn(itemClass, "text-danger-strong hover:bg-danger-soft")}
              >
                <Trash2 aria-hidden="true" className="h-4 w-4 shrink-0" />
                Delete document
              </button>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
