"use client";

import type { ReactNode } from "react";

import { formatCompact } from "@/lib/format";

export function cx(...values: (string | false | null | undefined)[]): string {
  return values.filter(Boolean).join(" ");
}

/* -------------------------------------------------------------------------
 * Status
 * ---------------------------------------------------------------------- */

type Tone = "live" | "good" | "warn" | "serious" | "critical" | "idle" | "busy";

const TONE_CLASS: Record<Tone, string> = {
  live: "border-state-live/40 bg-state-live/10 text-state-live",
  good: "border-state-good/40 bg-state-good/10 text-state-good",
  warn: "border-state-warn/40 bg-state-warn/10 text-state-warn",
  serious: "border-state-serious/40 bg-state-serious/10 text-state-serious",
  critical: "border-state-critical/40 bg-state-critical/10 text-state-critical",
  idle: "border-edge bg-surface-raised text-ink-muted",
  busy: "border-state-busy/40 bg-state-busy/10 text-state-busy",
};

const STATUS_TONE: Record<string, Tone> = {
  LIVE: "live",
  CONNECTED: "good",
  READY: "good",
  ACTIVE: "good",
  COMPLETED: "good",
  PROCESSED: "good",
  CONNECTING: "busy",
  PROCESSING: "busy",
  PENDING: "busy",
  RATE_LIMITED: "warn",
  AUTH_REQUIRED: "serious",
  NOT_SUPPORTED: "serious",
  ERROR: "critical",
  FAILED: "critical",
  DISCONNECTED: "idle",
  STOPPED: "idle",
  IDLE: "idle",
  DRAFT: "idle",
  ARCHIVED: "idle",
  UNVERIFIED: "idle",
};

/**
 * Status is never carried by colour alone — every badge ships the label, and
 * live/error states add a motion or glyph cue.
 */
export function StatusBadge({
  status,
  className,
}: {
  status: string;
  className?: string;
}) {
  const tone = STATUS_TONE[status] ?? "idle";
  const animated = status === "LIVE" || status === "CONNECTED" || status === "PROCESSING";
  return (
    <span className={cx("chip", TONE_CLASS[tone], className)}>
      <span
        aria-hidden
        className={cx(
          "h-1.5 w-1.5 rounded-full bg-current",
          animated && "animate-pulse-dot",
        )}
      />
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function PlatformTag({ platform }: { platform: string }) {
  const short = platform === "YOUTUBE" ? "YT" : platform === "INSTAGRAM" ? "IG" : platform.slice(0, 2);
  return (
    <span
      className="inline-flex h-5 min-w-[1.75rem] items-center justify-center rounded border border-edge bg-surface-raised px-1 font-mono text-2xs font-semibold text-ink-secondary"
      title={platform}
    >
      {short}
    </span>
  );
}

/* -------------------------------------------------------------------------
 * Layout primitives
 * ---------------------------------------------------------------------- */

export function Panel({
  title,
  actions,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={cx("panel flex flex-col", className)}>
      {(title || actions) && (
        <header className="panel-header">
          <h2 className="panel-title">{title}</h2>
          {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
        </header>
      )}
      <div className={cx("min-h-0 flex-1", bodyClassName ?? "p-4")}>{children}</div>
    </section>
  );
}

export function PageHeader({
  eyebrow,
  title,
  subtitle,
  actions,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-4">
      <div className="min-w-0">
        {eyebrow ? (
          <div className="mb-1 text-2xs font-semibold uppercase tracking-[0.16em] text-ink-muted">
            {eyebrow}
          </div>
        ) : null}
        <h1 className="truncate text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle ? (
          <p className="mt-1 text-sm text-ink-secondary">{subtitle}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

/**
 * A stat tile is the right form when the answer is one number — no chart.
 * The value uses proportional figures; a sparkline is never implied by a delta.
 */
export function StatTile({
  label,
  value,
  hint,
  tone,
  compact = true,
}: {
  label: string;
  value: number | string;
  hint?: ReactNode;
  tone?: Tone;
  compact?: boolean;
}) {
  const display =
    typeof value === "number" ? (compact ? formatCompact(value) : String(value)) : value;
  return (
    <div className="panel px-4 py-3">
      <div className="text-2xs font-semibold uppercase tracking-[0.14em] text-ink-muted">
        {label}
      </div>
      <div
        className={cx(
          "mt-1.5 text-2xl font-semibold tabular-nums tracking-tight",
          tone ? TONE_CLASS[tone].split(" ").find((c) => c.startsWith("text-")) : "text-ink",
        )}
      >
        {display}
      </div>
      {hint ? <div className="mt-1 text-xs text-ink-muted">{hint}</div> : null}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      <div className="text-sm font-medium text-ink-secondary">{title}</div>
      {description ? (
        <p className="max-w-md text-xs text-ink-muted">{description}</p>
      ) : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="rounded-md border border-state-critical/40 bg-state-critical/10 px-3 py-2 text-sm text-state-critical"
    >
      {message}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-4 py-8 text-sm text-ink-muted">
      <span
        aria-hidden
        className="h-3 w-3 animate-spin rounded-full border-2 border-edge border-t-accent"
      />
      {label}…
    </div>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-2xs text-ink-faint">{hint}</span> : null}
    </label>
  );
}

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  wide,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-6 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cx(
          "panel mt-12 w-full animate-slide-in shadow-pop",
          wide ? "max-w-3xl" : "max-w-lg",
        )}
      >
        <header className="panel-header">
          <h2 className="panel-title">{title}</h2>
          <button type="button" className="btn-ghost px-2 py-1" onClick={onClose}>
            Close
          </button>
        </header>
        <div className="max-h-[70vh] overflow-y-auto p-4">{children}</div>
        {footer ? (
          <footer className="flex justify-end gap-2 border-t border-hairline px-4 py-3">
            {footer}
          </footer>
        ) : null}
      </div>
    </div>
  );
}

export function Toolbar({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end gap-2 rounded-lg border border-hairline bg-surface px-3 py-2.5">
      {children}
    </div>
  );
}
