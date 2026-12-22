import { useCallback, useRef, useState, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "./Button";
import { Dialog } from "./Dialog";

export interface ConfirmDialogProps {
  open: boolean;
  onClose: () => void;
  /** Confirmation handler. May return a promise — the confirm button shows progress until it settles. */
  onConfirm: () => void | Promise<void>;
  /** Name the object + consequence, e.g. "Reset demo data?" (never "Are you sure?"). */
  title: string;
  /** One or two sentences on what will happen, in plain words. */
  description: ReactNode;
  /** Names the action, e.g. "Reset demo data". Never "Yes" / "OK". */
  confirmLabel: string;
  /** Names the safe exit, e.g. "Keep my changes". Defaults to "Cancel". */
  cancelLabel?: string;
  tone?: "danger" | "primary";
  loading?: boolean;
  /** Progress wording while confirming, e.g. "Resetting…". Defaults to confirmLabel with an ellipsis. */
  loadingLabel?: string;
  /** Extra content under the description, e.g. an inline error message. */
  children?: ReactNode;
}

/**
 * Confirmation for irreversible / high-impact actions only (RESEARCH.md §4).
 * Focus lands on the safe exit for `tone="danger"` — never on the destructive
 * button. No default "Yes": both buttons name what happens.
 */
export function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title,
  description,
  confirmLabel,
  cancelLabel = "Cancel",
  tone = "primary",
  loading = false,
  loadingLabel,
  children,
}: ConfirmDialogProps) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const [pending, setPending] = useState(false);
  const busy = loading || pending;

  const handleConfirm = useCallback(async () => {
    if (busy) return;
    try {
      const result = onConfirm();
      if (result && typeof (result as Promise<void>).then === "function") {
        setPending(true);
        await result;
      }
    } catch (error) {
      // The caller owns error messaging; log so a rejected handler never fails silently.
      console.error("ConfirmDialog: confirm handler failed", error);
    } finally {
      setPending(false);
    }
  }, [busy, onConfirm]);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={title}
      description={description}
      size="sm"
      initialFocusRef={tone === "danger" ? cancelRef : confirmRef}
      footer={
        <>
          <Button ref={cancelRef} variant="secondary" onClick={onClose} disabled={busy}>
            {cancelLabel}
          </Button>
          <Button
            ref={confirmRef}
            variant={tone === "danger" ? "danger" : "primary"}
            onClick={handleConfirm}
            loading={busy}
            loadingLabel={loadingLabel ?? `${confirmLabel}…`}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {tone === "danger" ? (
        <div>
          <span
            aria-hidden="true"
            className="flex h-10 w-10 items-center justify-center rounded-full border border-danger/25 bg-danger-soft text-danger"
          >
            <AlertTriangle className="h-5 w-5" />
          </span>
          {children ? <div className="mt-3 text-sm leading-6 text-text">{children}</div> : null}
        </div>
      ) : children ? (
        <div className="text-sm leading-6 text-text">{children}</div>
      ) : null}
    </Dialog>
  );
}
