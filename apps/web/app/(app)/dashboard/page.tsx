"use client";

import Link from "next/link";

import { KeywordList, SentimentSplit } from "@/components/charts";
import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  Spinner,
  StatTile,
  StatusBadge,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { formatCompact, formatNumber, formatRelative } from "@/lib/format";
import { systemService } from "@/services";

export default function DashboardPage() {
  const { data, error, loading } = useQuery("dashboard", systemService.dashboard, {
    // The live feed is pushed over WebSockets; this is a slow safety refresh
    // for the counters that have no socket channel of their own.
    refreshInterval: 30_000,
  });

  if (loading && !data) return <Spinner label="Loading operations overview" />;
  if (error) return <ErrorNote message={error} />;
  if (!data) return null;

  const totalSentiment = Object.values(data.sentiment).reduce((a, b) => a + b, 0);
  const ratio = Object.fromEntries(
    Object.entries(data.sentiment).map(([key, value]) => [
      key,
      totalSentiment ? (value * 100) / totalSentiment : 0,
    ]),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Operations"
        title="Dashboard"
        subtitle={`Snapshot at ${new Date(data.generated_at).toLocaleTimeString("en-GB", { hour12: false })}`}
        actions={
          <Link href="/live" className="btn-primary">
            Open Live Monitor
          </Link>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatTile
          label="Active events"
          value={data.active_events}
          hint={`${data.total_events_with_sessions} with sessions`}
          compact={false}
        />
        <StatTile
          label="Live sessions"
          value={data.live_sessions}
          tone={data.live_sessions > 0 ? "live" : undefined}
          compact={false}
        />
        <StatTile
          label="Live sources"
          value={data.live_sources}
          tone={data.live_sources > 0 ? "good" : undefined}
          compact={false}
        />
        <StatTile label="Messages (24h)" value={data.messages_today} />
        <StatTile
          label="Messages / min"
          value={formatNumber(data.messages_per_minute)}
          hint="Last 60 seconds"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <SentimentSplit sentiment={data.sentiment} ratio={ratio} />

        <KeywordList
          title="Trending in the last 24h"
          items={data.trending_topics}
          emptyHint="No processed messages in the last 24 hours"
        />

        <Panel
          title="Connection problems"
          bodyClassName="p-0"
          actions={
            <Link href="/connections" className="text-2xs text-accent hover:underline">
              Manage
            </Link>
          }
        >
          {data.connection_problems.length === 0 ? (
            <EmptyState
              title="All sources healthy"
              description="No source is in an error, rate-limited or auth-required state."
            />
          ) : (
            <ul className="divide-y divide-hairline/60">
              {data.connection_problems.map((problem) => (
                <li key={problem.source_id} className="px-4 py-2.5">
                  <div className="flex items-center justify-between gap-3">
                    <Link
                      href={`/sessions/${problem.session_id}`}
                      className="truncate text-sm text-ink hover:text-accent"
                    >
                      {problem.name}
                    </Link>
                    <StatusBadge status={problem.status} />
                  </div>
                  {problem.last_error ? (
                    <p className="mt-1 line-clamp-2 text-2xs text-ink-muted">
                      {problem.last_error}
                    </p>
                  ) : null}
                  <div className="mono mt-1">
                    {problem.platform} · {formatRelative(problem.last_error_at)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Panel title="Recent sessions" bodyClassName="p-0">
        {data.recent_sessions.length === 0 ? (
          <EmptyState
            title="No sessions yet"
            description="Create an event, then add a session and its sources to start collecting."
            action={
              <Link href="/events" className="btn-primary">
                Create an event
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
                  <th>Updated</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.recent_sessions.map((session) => (
                  <tr key={session.id}>
                    <td className="text-ink">
                      <Link
                        href={`/sessions/${session.id}`}
                        className="hover:text-accent"
                      >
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
                    <td className="mono">{formatRelative(session.updated_at)}</td>
                    <td className="text-right">
                      <Link
                        href={`/sessions/${session.id}/analytics`}
                        className="text-2xs text-accent hover:underline"
                      >
                        Analytics
                      </Link>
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
