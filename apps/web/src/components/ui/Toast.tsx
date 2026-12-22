import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type ReactNode,
} from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { cn } from "./cn";

export type ToastTone = "success" | "error" | "info";

export interface ToastOptions {
  title: string;
  description?: string;
  tone?: ToastTone;
  /** Optional follow-up action, e.g. { label: "Undo", onClick } — the toast dismisses after it runs. */
  action?: { label: string; onClick: () => void };
  /** Auto-dismiss delay in ms. Defaults to 5000; pass 0 to keep it until dismissed. */
  durationMs?: number;
}

export interface ToastApi {
  toast: (options: ToastOptions) => void;
}

interface ToastRecord extends ToastOptions {
  id: number;
  tone: ToastTone;
  durationMs: number;
}

const ToastContext = createContext<ToastApi | null>(null);

/** The newest four toasts stay visible; older ones drop off the top of the stack. */
const MAX_VISIBLE = 4;
const DEFAULT_DURATION_MS = 5000;

/**
 * Toast provider. Mount once near the app root (inside the router, outside
 * the routes). Renders a persistent bottom-right stack; each toast is a live
 * region (role="status" for success/info, role="alert" for errors).
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastRecord[]>([]);
  const nextId = useRef(1);
  const regionRef = useRef<HTMLElement>(null);

  const dismiss = useCallback((id: number) => {
    setToasts((previous) => previous.filter((item) => item.id !== id));
  }, []);

  // WCAG 2.4.11: a toast must never hide the focused control. If a new toast
  // overlaps whatever currently has focus, scroll that control into view.
  useEffect(() => {
    if (toasts.length === 0) return;
    const region = regionRef.current;
    const active = document.activeElement;
    if (!region || !(active instanceof HTMLElement) || region.contains(active)) return;
    const regionRect = region.getBoundingClientRect();
    const activeRect = active.getBoundingClientRect();
    if (activeRect.width === 0 || activeRect.height === 0 || regionRect.height === 0) return;
    // Only react when the control's centre is covered — a sliver of overlap
    // shouldn't jump the page.
    const centreX = activeRect.left + activeRect.width / 2;
    const centreY = activeRect.top + activeRect.height / 2;
    const covered =
      centreX >= regionRect.left &&
      centreX <= regionRect.right &&
      centreY >= regionRect.top &&
      centreY <= regionRect.bottom;
    if (covered) active.scrollIntoView({ block: "center", inline: "nearest" });
  }, [toasts]);

  const toast = useCallback((options: ToastOptions) => {
    const record: ToastRecord = {
      ...options,
      id: nextId.current++,
      tone: options.tone ?? "info",
      durationMs: options.durationMs ?? DEFAULT_DURATION_MS,
    };
    setToasts((previous) => [...previous, record].slice(-MAX_VISIBLE));
  }, []);

  const api = useMemo<ToastApi>(() => ({ toast }), [toast]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <section
        ref={regionRef}
        aria-label="Notifications"
        className="pointer-events-none fixed inset-x-3 bottom-3 z-[70] flex flex-col items-stretch gap-2 sm:inset-x-auto sm:bottom-5 sm:right-5 sm:w-[min(23rem,calc(100vw-2.5rem))]"
      >
        {toasts.map((item) => (
          <ToastItem key={item.id} item={item} onDismiss={dismiss} />
        ))}
      </section>
    </ToastContext.Provider>
  );
}

const FALLBACK_API: ToastApi = {
  toast: (options) => {
    console.warn("[LedgerLens] useToast() was called outside <ToastProvider>; toast not shown:", options.title);
  },
};

/**
 * EXACT contract: useToast(): { toast(opts): void }.
 * Outside a ToastProvider it degrades to a console warning instead of crashing.
 */
export function useToast(): ToastApi {
  return useContext(ToastContext) ?? FALLBACK_API;
}

const STRIPE: Record<ToastTone, string> = {
  success: "bg-success",
  error: "bg-danger",
  info: "bg-info",
};

const ICON_TONE: Record<ToastTone, string> = {
  success: "bg-success-soft text-success",
  error: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
};

const ICONS: Record<ToastTone, ReactNode> = {
  success: <CheckCircle2 />,
  error: <AlertCircle />,
  info: <Info />,
};

interface ToastItemProps {
  item: ToastRecord;
  onDismiss: (id: number) => void;
}

function ToastItem({ item, onDismiss }: ToastItemProps) {
  const { id, title, description, tone, action, durationMs } = item;
  const [paused, setPaused] = useState(false);
  const remainingRef = useRef(durationMs);
  const startedAtRef = useRef(0);

  // Auto-dismiss timer that pauses on hover/focus and resumes with the time left.
  useEffect(() => {
    if (durationMs <= 0 || paused) return;
    startedAtRef.current = Date.now();
    const timer = window.setTimeout(() => onDismiss(id), remainingRef.current);
    return () => {
      window.clearTimeout(timer);
      remainingRef.current = Math.max(0, remainingRef.current - (Date.now() - startedAtRef.current));
    };
  }, [paused, durationMs, id, onDismiss]);

  const handleBlur = (event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget;
    if (!(next instanceof Node) || !event.currentTarget.contains(next)) setPaused(false);
  };

  const handleAction = () => {
    action?.onClick();
    onDismiss(id);
  };

  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-atomic="true"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={handleBlur}
      className="pointer-events-auto relative flex w-full animate-toast-in items-start gap-3 overflow-hidden rounded-xl border border-border bg-surface py-3 pl-4 pr-2 shadow-pop"
    >
      <span aria-hidden="true" className={cn("absolute inset-y-0 left-0 w-1", STRIPE[tone])} />
      <span
        aria-hidden="true"
        className={cn(
          "mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full [&_svg]:h-4 [&_svg]:w-4",
          ICON_TONE[tone],
        )}
      >
        {ICONS[tone]}
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="text-sm font-semibold leading-5 text-text">{title}</p>
        {description ? <p className="mt-0.5 text-[0.8125rem] leading-5 text-muted">{description}</p> : null}
        {action ? (
          <button
            type="button"
            onClick={handleAction}
            className="mt-2 inline-flex min-h-6 items-center rounded-md text-[0.8125rem] font-semibold text-accent underline underline-offset-2 hover:decoration-2"
          >
            {action.label}
          </button>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => onDismiss(id)}
        aria-label={`Dismiss notification: ${title}`}
        className="-mr-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-muted transition-colors hover:bg-raised hover:text-text"
      >
        <X aria-hidden="true" className="h-4 w-4" />
      </button>
    </div>
  );
}
