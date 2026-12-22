import type { ElementType, HTMLAttributes, ReactNode } from "react";
import { cn } from "./cn";

export type CardProps = HTMLAttributes<HTMLDivElement>;

/** Surface panel: rounded-xl, 1px border, calm shadow. */
export function Card({ className, ...rest }: CardProps) {
  return <div className={cn("rounded-xl border border-border bg-surface shadow-card", className)} {...rest} />;
}

export interface CardHeaderProps extends Omit<HTMLAttributes<HTMLDivElement>, "title"> {
  /** Convenience title (rendered as CardTitle). Alternatively compose children. */
  title?: ReactNode;
  description?: ReactNode;
  /** Trailing controls, e.g. a Button or link. */
  actions?: ReactNode;
  icon?: ReactNode;
}

export function CardHeader({ title, description, actions, icon, className, children, ...rest }: CardHeaderProps) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-5 py-4 [&:not(:last-child)]:border-b [&:not(:last-child)]:border-border",
        className,
      )}
      {...rest}
    >
      <div className="flex min-w-0 flex-1 items-start gap-3">
        {icon ? (
          <span
            aria-hidden="true"
            className="mt-0.5 inline-flex shrink-0 items-center text-muted [&_svg]:size-[18px]"
          >
            {icon}
          </span>
        ) : null}
        <div className="min-w-0 flex-1">
          {title !== undefined ? <CardTitle>{title}</CardTitle> : null}
          {description !== undefined ? <CardDescription>{description}</CardDescription> : null}
          {children}
        </div>
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export interface CardTitleProps extends HTMLAttributes<HTMLElement> {
  /** Heading level for the document outline. Defaults to h2. */
  as?: ElementType;
}

export function CardTitle({ as: Tag = "h2", className, ...rest }: CardTitleProps) {
  return (
    <Tag
      className={cn("text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text", className)}
      {...rest}
    />
  );
}

export type CardDescriptionProps = HTMLAttributes<HTMLParagraphElement>;

export function CardDescription({ className, ...rest }: CardDescriptionProps) {
  return <p className={cn("mt-0.5 text-sm leading-5 text-muted", className)} {...rest} />;
}

export type CardContentProps = HTMLAttributes<HTMLDivElement>;

export function CardContent({ className, ...rest }: CardContentProps) {
  return <div className={cn("px-5 py-4 text-sm", className)} {...rest} />;
}

export type CardFooterProps = HTMLAttributes<HTMLDivElement>;

export function CardFooter({ className, ...rest }: CardFooterProps) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-end gap-2 rounded-b-xl px-5 py-3.5 [&:not(:first-child)]:border-t [&:not(:first-child)]:border-border",
        className,
      )}
      {...rest}
    />
  );
}
