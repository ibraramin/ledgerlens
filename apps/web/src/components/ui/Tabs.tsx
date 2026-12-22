import { useId, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "./cn";

export interface TabItem {
  id: string;
  label: string;
  /** Optional count pill, e.g. findings per tab. */
  count?: number;
  /** Optional decorative icon. */
  icon?: ReactNode;
}

export type TabsVariant = "underline" | "pill";

export interface TabsProps {
  items: TabItem[];
  /** Id of the selected tab. */
  value: string;
  /** Called with the newly selected tab id (click or arrow keys). */
  onChange: (id: string) => void;
  /** Accessible name for the tab list, e.g. "Document sections". */
  ariaLabel?: string;
  /** Shared base for tab/tabpanel ids. Pass the same value to <TabPanel>. Defaults to a generated id. */
  idBase?: string;
  variant?: TabsVariant;
  className?: string;
}

export function tabId(idBase: string, id: string): string {
  return `${idBase}-tab-${id}`;
}

export function tabPanelId(idBase: string, id: string): string {
  return `${idBase}-panel-${id}`;
}

/**
 * WAI-ARIA tabs with roving tabindex: one Tab stop for the list,
 * ArrowLeft / ArrowRight / Home / End move and activate, Tab exits to the panel.
 * Render the matching panel with <TabPanel idBase={…} id={value}>.
 */
export function Tabs({
  items,
  value,
  onChange,
  ariaLabel,
  idBase,
  variant = "underline",
  className,
}: TabsProps) {
  const autoId = useId();
  const base = idBase ?? `tabs-${autoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (items.length === 0) return;
    const current = items.findIndex((item) => item.id === value);
    const from = current === -1 ? 0 : current;
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") nextIndex = (from + 1) % items.length;
    else if (event.key === "ArrowLeft") nextIndex = (from - 1 + items.length) % items.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = items.length - 1;
    if (nextIndex === null) return;

    event.preventDefault();
    const next = items[nextIndex];
    if (!next) return;
    onChange(next.id);
    // Roving tabindex: focus the newly selected tab (it stays mounted).
    document.getElementById(tabId(base, next.id))?.focus();
  }

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      aria-orientation="horizontal"
      onKeyDown={handleKeyDown}
      className={cn(
        "scrollbar-thin flex max-w-full items-center overflow-x-auto",
        variant === "underline" ? "gap-1 border-b border-border" : "w-fit rounded-lg border border-border bg-raised p-1",
        className,
      )}
    >
      {items.map((item) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            id={tabId(base, item.id)}
            type="button"
            role="tab"
            aria-selected={selected}
            aria-controls={tabPanelId(base, item.id)}
            tabIndex={selected ? 0 : -1}
            onClick={() => {
              if (!selected) onChange(item.id);
            }}
            className={cn(
              "inline-flex shrink-0 items-center gap-2 whitespace-nowrap text-sm font-medium transition-colors duration-150 [&_svg]:size-4",
              variant === "underline"
                ? cn(
                    "-mb-px min-h-10 rounded-t-md border-b-2 px-3",
                    selected
                      ? "border-accent text-text"
                      : "border-transparent text-muted hover:border-border hover:text-text",
                  )
                : cn(
                    "min-h-8 rounded-md px-3 text-[0.8125rem]",
                    selected ? "bg-surface text-text shadow-xs" : "text-muted hover:text-text",
                  ),
            )}
          >
            {item.icon ? (
              <span aria-hidden="true" className={cn("inline-flex items-center", selected ? "text-accent" : "text-muted")}>
                {item.icon}
              </span>
            ) : null}
            <span>{item.label}</span>
            {item.count !== undefined ? (
              <span
                className={cn(
                  "tabular rounded-full px-1.5 py-0.5 text-[0.6875rem] font-semibold leading-none",
                  selected
                    ? variant === "underline"
                      ? "bg-accent-soft text-accent-strong"
                      : "bg-raised text-text"
                    : "bg-raised text-muted",
                )}
              >
                {item.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export interface TabPanelProps {
  /** Same id as the matching TabItem. */
  id: string;
  /** Same idBase passed to <Tabs>. Defaults to a generated id (use only when aria-controls isn't needed). */
  idBase?: string;
  className?: string;
  children: ReactNode;
}

/** Panel for a <Tabs> item. Render only the active panel. */
export function TabPanel({ id, idBase, className, children }: TabPanelProps) {
  const autoId = useId();
  const base = idBase ?? `tabs-${autoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <div
      role="tabpanel"
      id={tabPanelId(base, id)}
      aria-labelledby={tabId(base, id)}
      tabIndex={0}
      className={cn("focus-ring rounded-lg", className)}
    >
      {children}
    </div>
  );
}
