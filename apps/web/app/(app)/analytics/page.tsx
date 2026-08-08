"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect } from "react";

import { CategoryBars, KeywordList, SentimentSplit } from "@/components/charts";
import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  Spinner,
  StatTile,
  StatusBadge,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatCompact, formatDateTime, formatRate, languageLabel } from "@/lib/format";
import { PLATFORM_COLOR } from "@/lib/viz";
import { eventService, exportService } from "@/services";

export default function EventAnalyticsPage() {
  return (
    <Suspense fallback={<Spinner label="Loading analytics" />}>
      <EventAnalytics />
    </Suspense>
  );
}

function EventAnalytics() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const eventId = searchParams.get("event");
  const { can } = useAuth();

  const events = useQuery(
    "analytics-events",
    useCallback(() => eventService.list({ limit: 100 }), []),
  );

  useEffect(() => {
    if (!eventId && events.data && events.data.items.length > 0) {
      const first = events.data.items[0];
      if (first) router.replace(`/analytics?event=${first.id}`);
    }
  }, [eventId, events.data, router]);

  const analytics = useQuery(
    `event-analytics:${eventId}`,
    useCallback(() => eventService.analytics(eventId as string), [eventId]),
    { enabled: Boolean(eventId) },
  );

  const summarise = useMutation(eventService.generateSummary);

  if (events.loading && !events.data) return <Spinner label="Loading events" />;

  const eventList = events.data?.items ?? [];
  if (eventList.length === 0) {
    return (
      <Panel>
        <EmptyState
          title="No events yet"
          description="Event analytics combine every session under one event."
          action={
            <Link href="/events" className="btn-primary">
              Create an event
            </Link>
          }
        />
      </Panel>
    );
  }

  const data = analytics.data;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Intelligence"
        title="Event analytics"
        subtitle="Combined metrics across every session in the event"
        actions={
          <>
            <select
              className="field w-auto min-w-[16rem]"
              value={eventId ?? ""}
              onChange={(event) => router.replace(`/analytics?event=${event.target.value}`)}
            >
              {eventList.map((event) => (
                <option key={event.id} value={event.id}>
                  {event.name} — {event.event_code}
                </option>
              ))}
            </select>
            {eventId ? (
              <>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() =>
                    void exportService.analytics({ event_id: eventId, format: "json" })
                  }
                >
                  Export JSON
                </button>
                {can("ANALYST") ? (
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={summarise.pending}
                    onClick={async () => {
                      const created = await summarise.run(eventId);
                      if (created) router.push(`/reports?event=${eventId}`);
                    }}
                  >
                    {summarise.pending ? "Generating…" : "Generate event summary"}
                  </button>
                ) : null}
              </>
            ) : null}
          </>
        }
      />

      {summarise.error ? <ErrorNote message={summarise.error} /> : null}
      {analytics.error ? <ErrorNote message={analytics.error} /> : null}
      {analytics.loading && !data ? <Spinner label="Combining sessions" /> : null}

      {data ? (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatTile label="Sessions" value={data.session_count} compact={false} />
            <StatTile label="Total messages" value={data.total_messages} />
            <StatTile label="Unique users" value={data.unique_users} />
            <StatTile label="Activity spikes" value={data.spike_count} compact={false} />
            <StatTile
              label="Generated"
              value={formatDateTime(data.generated_at)}
              compact={false}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <SentimentSplit
              sentiment={data.sentiment}
              ratio={data.sentiment_ratio}
            />
            <CategoryBars
              title="Platform distribution"
              data={Object.entries(data.platform_breakdown)
                .map(([name, value]) => ({ name, value }))
                .sort((a, b) => b.value - a.value)}
              colorMap={PLATFORM_COLOR}
              height={200}
            />
            <CategoryBars
              title="Language distribution"
              data={data.language_breakdown.map((entry) => ({
                name: languageLabel(entry.code),
                value: entry.count,
              }))}
              height={200}
            />
          </div>

          <div className="grid gap-4 lg:grid-cols-3">
            <KeywordList title="Trending keywords" items={data.top_keywords} />
            <KeywordList
              title="Trending teams"
              items={data.trending_teams.map((item) => ({
                term: item.name,
                count: item.count,
              }))}
              emptyHint="No team mentions detected across this event."
            />
            <KeywordList
              title="Trending players"
              items={data.trending_players.map((item) => ({
                term: item.name,
                count: item.count,
              }))}
              emptyHint="No player mentions detected across this event."
            />
          </div>

          <Panel title="Session breakdown" bodyClassName="p-0">
            {data.sessions.length === 0 ? (
              <EmptyState title="No sessions in this event yet" />
            ) : (
              <div className="overflow-x-auto">
                <table className="table-dense">
                  <thead>
                    <tr>
                      <th>Session</th>
                      <th>Status</th>
                      <th className="text-right">Messages</th>
                      <th className="text-right">Users</th>
                      <th className="text-right">Msgs/min</th>
                      <th className="text-right">Peak/min</th>
                      <th>Window</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {data.sessions.map((session) => (
                      <tr key={session.id}>
                        <td className="text-ink">
                          <Link
                            href={`/sessions/${session.id}/analytics`}
                            className="hover:text-accent"
                          >
                            {session.name}
                          </Link>
                          <div className="mono">{session.session_code}</div>
                        </td>
                        <td>
                          <StatusBadge status={session.status} />
                        </td>
                        <td className="text-right tabular-nums text-ink">
                          {formatCompact(session.total_messages)}
                        </td>
                        <td className="text-right tabular-nums">
                          {formatCompact(session.unique_users)}
                        </td>
                        <td className="text-right tabular-nums">
                          {formatRate(session.messages_per_minute)}
                        </td>
                        <td className="text-right tabular-nums">
                          {formatRate(session.peak_messages_per_minute)}
                        </td>
                        <td className="mono">
                          {formatDateTime(session.start_time)}
                        </td>
                        <td className="text-right">
                          <Link
                            href={`/sessions/${session.id}/analytics`}
                            className="text-2xs text-accent hover:underline"
                          >
                            Open
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      ) : null}
    </div>
  );
}
