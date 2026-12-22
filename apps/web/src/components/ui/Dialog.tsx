import { useId, useRef, type MouseEvent, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { cn } from "./cn";
import { LAYER_ATTRIBUTE, useFocusTrap } from "./useFocusTrap";

export type DialogSize = "sm" | "md" | "lg";

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  /** Dialog heading (rendered as the accessible name via aria-labelledby). */
  title: ReactNode;
  /** Short explanation under the title (aria-describedby). */
  description?: ReactNode;
  children?: ReactNode;
  /** Button row rendered at the bottom right. */
  footer?: ReactNode;
  size?: DialogSize;
  /** Element focused on open. Defaults to [data-autofocus] or the first focusable element. */
  initialFocusRef?: RefObject<HTMLElement | null>;
  /** Hide the header close button when the footer already offers an explicit exit. */
  hideCloseButton?: boolean;
  className?: string;
  bodyClassName?: string;
}

const SIZES: Record<DialogSize, string> = {
  sm: "max-w-[26rem]",
  md: "max-w-[30rem]",
  lg: "max-w-[42rem]",
};

/**
 * Accessible modal dialog, portalled to document.body:
 * role="dialog" + aria-modal, labelled by title, Escape closes, backdrop click
 * closes, Tab cycles inside, focus is restored on close, body scroll is locked.
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size = "md",
  initialFocusRef,
  hideCloseButton = false,
  className,
  bodyClassName,
}: DialogProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const pressedOnBackdrop = useRef(false);

  useFocusTrap({ active: open, containerRef: panelRef, onEscape: onClose, initialFocusRef });

  if (!open || typeof document === "undefined") return null;

  const handleBackdropMouseDown = (event: MouseEvent<HTMLDivElement>) => {
    pressedOnBackdrop.current = event.target === event.currentTarget;
  };

  const handleBackdropClick = (event: MouseEvent<HTMLDivElement>) => {
    if (pressedOnBackdrop.current && event.target === event.currentTarget) onClose();
    pressedOnBackdrop.current = false;
  };

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center p-3 sm:items-center sm:p-6">
      <div
        aria-hidden="true"
        className="absolute inset-0 animate-fade-in bg-scrim"
        onMouseDown={handleBackdropMouseDown}
        onClick={handleBackdropClick}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
        {...{ [LAYER_ATTRIBUTE]: "true" }}
        className={cn(
          "relative z-10 flex max-h-[calc(100dvh-1.5rem)] w-full animate-scale-in flex-col rounded-2xl border border-border bg-surface shadow-lift",
          SIZES[size],
          className,
        )}
      >
        <div className="flex items-start justify-between gap-4 px-5 pb-1 pt-5 sm:px-6 sm:pt-6">
          <div className="min-w-0">
            <h2 id={titleId} className="text-lg font-semibold leading-7 tracking-[-0.015em] text-text">
              {title}
            </h2>
            {description ? (
              <div id={descriptionId} className="mt-1.5 text-sm leading-6 text-muted">
                {description}
              </div>
            ) : null}
          </div>
          {!hideCloseButton ? (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close dialog"
              className="-mr-1.5 -mt-1.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted transition-colors hover:bg-raised hover:text-text"
            >
              <X aria-hidden="true" className="h-[18px] w-[18px]" />
            </button>
          ) : null}
        </div>

        {children ? (
          <div className={cn("scrollbar-thin overflow-y-auto px-5 py-3 sm:px-6", bodyClassName)}>{children}</div>
        ) : null}

        {footer ? (
          <div className="flex flex-wrap items-center justify-end gap-2 px-5 pb-5 pt-2 sm:px-6 sm:pb-6">{footer}</div>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}
