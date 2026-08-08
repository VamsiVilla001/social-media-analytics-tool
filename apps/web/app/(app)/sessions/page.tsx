"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  Spinner,
  StatusBadge,
  Toolbar,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { formatCompact, formatDateTime } from "@/lib/format";
import { sessionService } from "@/services";
import { SESSION_STATUSES, type SessionStatus } from "@tesseract/shared-types";

export default function SessionsPage() {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<SessionStatus | "">("");
  const [includeArchived, setIncludeArchived] = useState(false);

  const fetcher = useCallback(
    () =>
      sessionService.list({
        q: search || undefined,
        status: status || undefined,
        include_archived: includeArchived,
        limit: 100,
      }),
    [search, status, includeArchived],
  );

  const { data, error, loading } = useQuery(
    `sessions:${search}:${status}:${includeArchived}`,
    fetcher,
    { refreshInterval: 20_000 },
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Collection"
        title="Sessions"
        subtitle="Every broadcast window across all events"
      />

      <Toolbar>
        <div className="min-w-[16rem] flex-1">
          <label className="label" htmlFor="session-search">
            Search
          </label>
          <input
            id="session-search"
            className="field"
            placeholder="Name or code…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <div className="w-44">
          <label className="label" htmlFor="session-status">
            Status
          </label>
          <select
            id="session-status"
            className="field"
            value={status}
            onChange={(event) => setStatus(event.target.value as SessionStatus | "")}
          >
            <option value="">All</option>
            {SESSION_STATUSES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
        <label className="flex items-center gap-2 pb-2 text-xs text-ink-secondary">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(event) => setIncludeArchived(event.target.checked)}
            className="h-3.5 w-3.5 rounded border-edge bg-surface-raised"
          />
          Include archived
        </label>
      </Toolbar>

      {error ? <ErrorNote message={error} /> : null}

      <Panel title={`Sessions${data ? ` · ${data.total}` : ""}`} bodyClassName="p-0">
        {loading && !data ? (
          <Spinner />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title="No sessions match"
            description="Sessions live under an event. Open an event to create one."
            action={
              <Link href="/events" className="btn-secondary">
                Go to events
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>Session</th>
                  <th>Code</th>
                  <th>Status</th>
                  <th className="text-right">Messages</th>
                  <th>Start</th>
                  <th>End</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.items.map((session) => (
                  <tr key={session.id}>
                    <td className="text-ink">
                      <Link href={`/sessions/${session.id}`} className="hover:text-accent">
                        {session.name}
                      </Link>
                    </td>
                    <td className="mono">{session.session_code}</td>
                    <td>
                      <StatusBadge status={session.status} />
                    </td>
                    <td className="text-right tabular-nums text-ink">
                      {formatCompact(session.message_count)}
                    </td>
                    <td className="mono">{formatDateTime(session.start_time)}</td>
                    <td className="mono">{formatDateTime(session.end_time)}</td>
                    <td className="whitespace-nowrap text-right">
                      {session.status === "LIVE" ? (
                        <Link
                          href={`/live?session=${session.id}`}
                          className="text-2xs text-state-live hover:underline"
                        >
                          Monitor
                        </Link>
                      ) : (
                        <Link
                          href={`/sessions/${session.id}/analytics`}
                          className="text-2xs text-accent hover:underline"
                        >
                          Analytics
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
