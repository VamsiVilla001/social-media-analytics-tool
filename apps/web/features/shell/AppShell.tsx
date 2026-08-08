"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { cx } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useWebSocket } from "@/hooks/useWebSocket";
import { formatCompact } from "@/lib/format";
import type { Role, SystemStatusFrame } from "@tesseract/shared-types";

interface NavItem {
  href: string;
  label: string;
  minimum?: Role;
  match?: (path: string) => boolean;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

const NAV: NavGroup[] = [
  {
    label: "Overview",
    items: [{ href: "/dashboard", label: "Dashboard" }],
  },
  {
    label: "Collection",
    items: [
      { href: "/events", label: "Events" },
      { href: "/sessions", label: "Sessions" },
      { href: "/live", label: "Live Monitor" },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { href: "/analytics", label: "Analytics" },
      { href: "/search", label: "Search" },
      { href: "/reports", label: "Reports" },
    ],
  },
  {
    label: "Platforms",
    items: [{ href: "/connections", label: "Connections", minimum: "VIEWER" }],
  },
  {
    label: "Administration",
    items: [
      { href: "/users", label: "Users", minimum: "ADMIN" },
      { href: "/audit", label: "Audit Logs", minimum: "ADMIN" },
      { href: "/settings", label: "Settings" },
    ],
  },
];

function SystemStrip() {
  const { state, lastFrame } = useWebSocket<SystemStatusFrame>("/ws/system/status");
  const status = lastFrame;

  const connectionTone =
    state === "open"
      ? "text-state-good"
      : state === "connecting"
        ? "text-state-busy"
        : "text-state-critical";

  return (
    <div className="flex items-center gap-4 text-2xs">
      <span className={cx("flex items-center gap-1.5 font-semibold uppercase tracking-wider", connectionTone)}>
        <span
          aria-hidden
          className={cx(
            "h-1.5 w-1.5 rounded-full bg-current",
            state === "open" && "animate-pulse-dot",
          )}
        />
        {state === "open" ? "Connected" : state === "connecting" ? "Connecting" : "Disconnected"}
      </span>

      {status ? (
        <>
          <span className="hidden items-center gap-1.5 text-ink-muted sm:flex">
            <span className="uppercase tracking-wider">Live</span>
            <span className="font-mono text-ink">{status.live_sessions}</span>
          </span>
          <span className="hidden items-center gap-1.5 text-ink-muted md:flex">
            <span className="uppercase tracking-wider">Sources</span>
            <span className="font-mono text-ink">{status.collecting_sources}</span>
          </span>
          <span className="hidden items-center gap-1.5 text-ink-muted lg:flex">
            <span className="uppercase tracking-wider">Queue</span>
            <span
              className={cx(
                "font-mono",
                status.processing_backlog > 5000 ? "text-state-warn" : "text-ink",
              )}
            >
              {formatCompact(status.processing_backlog)}
            </span>
          </span>
          {status.sources_in_error > 0 ? (
            <Link
              href="/connections"
              className="flex items-center gap-1.5 font-semibold uppercase tracking-wider text-state-critical hover:underline"
            >
              <span aria-hidden>▲</span>
              {status.sources_in_error} source
              {status.sources_in_error === 1 ? "" : "s"} in error
            </Link>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, ready, signOut, can } = useAuth();
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-ink-muted">
        <span
          aria-hidden
          className="mr-2 h-3 w-3 animate-spin rounded-full border-2 border-edge border-t-accent"
        />
        Restoring session…
      </div>
    );
  }

  if (!user) return null;

  return (
    <div className="flex min-h-screen">
      <aside
        className={cx(
          "fixed inset-y-0 left-0 z-40 flex w-60 shrink-0 flex-col border-r border-hairline bg-surface transition-transform lg:static lg:translate-x-0",
          navOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-14 items-center gap-2.5 border-b border-hairline px-4">
          <span className="flex h-7 w-7 items-center justify-center rounded border border-accent/40 bg-accent/10 font-mono text-xs font-bold text-accent">
            T
          </span>
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold tracking-tight text-ink">
              Tesseract SI
            </div>
            <div className="text-2xs uppercase tracking-[0.16em] text-ink-faint">
              Audience ops
            </div>
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-2 py-3">
          {NAV.map((group) => {
            const items = group.items.filter(
              (item) => !item.minimum || can(item.minimum),
            );
            if (items.length === 0) return null;
            return (
              <div key={group.label} className="mb-4">
                <div className="px-2 pb-1.5 text-2xs font-semibold uppercase tracking-[0.16em] text-ink-faint">
                  {group.label}
                </div>
                <ul className="space-y-0.5">
                  {items.map((item) => {
                    const active =
                      pathname === item.href || pathname.startsWith(`${item.href}/`);
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          className={cx(
                            "flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition",
                            active
                              ? "bg-accent/10 font-medium text-accent"
                              : "text-ink-secondary hover:bg-surface-raised hover:text-ink",
                          )}
                        >
                          <span
                            aria-hidden
                            className={cx(
                              "h-3.5 w-0.5 rounded-full",
                              active ? "bg-accent" : "bg-transparent",
                            )}
                          />
                          {item.label}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
        </nav>

        <div className="border-t border-hairline p-3">
          <div className="mb-2 min-w-0">
            <div className="truncate text-sm text-ink">{user.name}</div>
            <div className="truncate text-2xs text-ink-muted">{user.email}</div>
            <div className="mt-1 inline-flex rounded border border-edge px-1.5 py-0.5 text-2xs font-semibold uppercase tracking-wider text-ink-secondary">
              {user.role}
            </div>
          </div>
          <button
            type="button"
            onClick={() => void signOut()}
            className="btn-secondary w-full py-1.5 text-xs"
          >
            Sign out
          </button>
        </div>
      </aside>

      {navOpen ? (
        <button
          type="button"
          aria-label="Close navigation"
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setNavOpen(false)}
        />
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-hairline bg-plane/95 px-4 backdrop-blur">
          <button
            type="button"
            className="btn-ghost px-2 py-1 lg:hidden"
            onClick={() => setNavOpen((open) => !open)}
            aria-label="Toggle navigation"
          >
            ☰
          </button>
          <SystemStrip />
        </header>

        <main className="min-w-0 flex-1 p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
