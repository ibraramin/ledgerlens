import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "area[href]",
  "button:not([disabled])",
  'input:not([disabled]):not([type="hidden"])',
  "select:not([disabled])",
  "textarea:not([disabled])",
  "iframe",
  "object",
  "embed",
  "summary",
  '[tabindex]:not([tabindex="-1"])',
  '[contenteditable="true"]',
  "[data-autofocus]",
].join(",");

/** Marker attribute placed on every modal layer (dialogs, mobile drawer). */
export const LAYER_ATTRIBUTE = "data-ll-layer";

function isVisible(el: HTMLElement): boolean {
  if (el.closest("[hidden], [inert]")) return false;
  if (el.closest('[aria-hidden="true"]')) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden") return false;
  // In a real browser an element without layout boxes is hidden (or inside a
  // display:none ancestor). jsdom has no layout engine, so only apply this
  // check when the document actually lays out.
  const documentHasLayout = document.body.getClientRects().length > 0;
  if (documentHasLayout && el.getClientRects().length === 0) return false;
  return true;
}

/** Tab-order list of focusable descendants, skipping hidden / disabled nodes. */
export function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(isVisible);
}

function isTopLayer(container: HTMLElement): boolean {
  const layers = document.querySelectorAll<HTMLElement>(`[${LAYER_ATTRIBUTE}="true"]`);
  return layers.length === 0 || layers[layers.length - 1] === container;
}

export interface UseFocusTrapOptions {
  active: boolean;
  containerRef: RefObject<HTMLElement | null>;
  /** Called on Escape (only for the top-most layer). */
  onEscape?: () => void;
  /** Element focused when the trap activates. Defaults to [data-autofocus], then the first focusable node. */
  initialFocusRef?: RefObject<HTMLElement | null>;
  /** Restore focus to the element that was focused before opening. Default true. */
  restoreFocus?: boolean;
  /** Lock body scroll while active. Default true. */
  lockScroll?: boolean;
}

/**
 * Modal focus management: initial focus, Tab/Shift+Tab cycling, focus
 * containment, Escape to close, body scroll lock and focus restore.
 * The container element should carry `data-ll-layer="true"` (use LAYER_ATTRIBUTE)
 * so nested layers only close the top one.
 */
export function useFocusTrap({
  active,
  containerRef,
  onEscape,
  initialFocusRef,
  restoreFocus = true,
  lockScroll = true,
}: UseFocusTrapOptions): void {
  const onEscapeRef = useRef(onEscape);
  onEscapeRef.current = onEscape;
  const initialFocusHolder = useRef(initialFocusRef);
  initialFocusHolder.current = initialFocusRef;
  const restoreFocusRef = useRef(restoreFocus);
  restoreFocusRef.current = restoreFocus;
  const lockScrollRef = useRef(lockScroll);
  lockScrollRef.current = lockScroll;

  useEffect(() => {
    if (!active) return;
    const container = containerRef.current;
    if (!container || typeof document === "undefined") return;

    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;

    // --- Body scroll lock (compensates for the scrollbar so content doesn't jump).
    let previousOverflow = "";
    let previousPaddingRight = "";
    if (lockScrollRef.current) {
      const body = document.body;
      previousOverflow = body.style.overflow;
      previousPaddingRight = body.style.paddingRight;
      const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth;
      body.style.overflow = "hidden";
      if (scrollbarWidth > 0) body.style.paddingRight = `${scrollbarWidth}px`;
    }

    // --- Initial focus.
    const explicit = initialFocusHolder.current?.current;
    const auto = container.querySelector<HTMLElement>("[data-autofocus]");
    const firstFocusable = getFocusableElements(container)[0];
    const initialTarget = explicit ?? auto ?? firstFocusable ?? container;
    initialTarget.focus({ preventScroll: true });

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return;

      if (event.key === "Escape") {
        if (!isTopLayer(container)) return;
        event.preventDefault();
        event.stopPropagation();
        onEscapeRef.current?.();
        return;
      }

      if (event.key !== "Tab") return;
      if (!isTopLayer(container)) return;

      const focusable = getFocusableElements(container);
      if (focusable.length === 0) {
        event.preventDefault();
        container.focus({ preventScroll: true });
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const current = document.activeElement;
      if (!first || !last) return;

      if (event.shiftKey) {
        if (current === first || !container.contains(current)) {
          event.preventDefault();
          last.focus({ preventScroll: true });
        }
      } else if (current === last || !container.contains(current)) {
        event.preventDefault();
        first.focus({ preventScroll: true });
      }
    };

    // Pull focus back inside if it escapes (programmatic focus, mouse on inert chrome…).
    const handleFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (container.contains(target)) return;
      if (!isTopLayer(container)) return;
      const targetEl = getFocusableElements(container)[0] ?? container;
      targetEl.focus({ preventScroll: true });
    };

    document.addEventListener("keydown", handleKeyDown, true);
    document.addEventListener("focusin", handleFocusIn, true);

    return () => {
      document.removeEventListener("keydown", handleKeyDown, true);
      document.removeEventListener("focusin", handleFocusIn, true);
      if (lockScrollRef.current) {
        document.body.style.overflow = previousOverflow;
        document.body.style.paddingRight = previousPaddingRight;
      }
      if (restoreFocusRef.current && previouslyFocused && previouslyFocused.isConnected) {
        previouslyFocused.focus({ preventScroll: true });
      }
    };
  }, [active, containerRef]);
}
