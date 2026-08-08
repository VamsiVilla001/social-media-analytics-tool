"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import {
  CategoryBars,
  KeywordList,
  PlatformBars,
  SentimentSplit,
  TopicShare,
  VolumeTimeline,
} from "@/components/charts";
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
import {
  formatCompact,
  formatClock,
  formatDuration,
  formatNumber,
  formatPercent,
  formatRate,
  languageLabel,
} from "@/lib/format";
import { SENTIMENT_COLOR } from "@/lib/viz";
import { exportService, sessionService } from "@/services";

export default function SessionAnalyticsPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const sessionId = params.id;
  const { can } = useAuth();
  const [refreshing, setRefreshing] = useState(false);

  const query = useQuery(
    `session-analytics:${sessionId}`,
    useCallback(() => sessionService.analytics(sessionId), [sessionId]),
  );
  const summarise = useMutation(sessionService.generateSummary);

  if (query.loading && !query.data) return <Spinner label="Building analytics" />;
  if (query.error) return <ErrorNote message={query.error} />;
  const analytics = query.data;
  if (!analytics) return null;

  /** Clicking a chart segment drops the viewer into Search, pre-filtered. */
  const drillTo = (extra: Record<string, string>) => {
    const search = new URLSearchParams({ session: sessionId, ...extra });
    router.push(`/search?${search.toString()}`);
  };

  const languages = analytics.language_breakdown.map((entry) => ({
    name: languageLabel(entry.code),
    value: entry.count,
  }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={
          <span className="flex items-center gap-2">
            <Link href={`/sessions/${sessionId}`} className="hover:text-accent">
              Session
            </Link>
            <span aria-hidden>/</span>
            <span className="font-mono">{analytics.session_code ?? sessionId}</span>
          </span>
        }
        title="Session analytics"
        subtitle={
          analytics.from_snapshot
            ? `From the latest snapshot · ${formatClock(analytics.generated_at)}`
            : `Computed live · ${formatClock(analytics.generated_at)}`
        }
        actions={
          <>
            <button
              type="button"
              className="btn-secondary"
              disabled={refreshing}
              onClick={async () => {
                setRefreshing(true);
                await sessionService.analytics(sessionId, true);
                await query.refetch();
                setRefreshing(false);
              }}
            >
              {refreshing ? "Recomputing…" : "Recompute"}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() =>
                void exportService.analytics({ session_id: sessionId, format: "json" })
              }
            >
              Export JSON
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() =>
                void exportService.messages({ session_id: sessionId, format: "csv" })
              }
            >
              Export messages
            </button>
            {can("ANALYST") ? (
              <button
                type="button"
                className="btn-primary"
                disabled={summarise.pending}
                onClick={async () => {
                  const created = await summarise.run(sessionId, false);
                  if (created) router.push(`/reports?session=${sessionId}`);
                }}
              >
                {summarise.pending ? "Generating…" : "Generate AI summary"}
              </button>
            ) : null}
          </>
        }
      />

      {summarise.error ? <ErrorNote message={summarise.error} /> : null}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        <StatTile label="Total messages" value={analytics.total_messages} />
        <StatTile label="Unique users" value={analytics.unique_users} />
        <StatTile
          label="Msgs / min"
          value={formatRate(analytics.messages_per_minute)}
          compact={false}
        />
        <StatTile
          label="Peak / min"
          value={formatRate(analytics.peak_messages_per_minute)}
          hint={analytics.peak_at ? formatClock(analytics.peak_at) : undefined}
          compact={false}
        />
        <StatTile
          label="Duration"
          value={formatDuration(analytics.duration_minutes)}
          compact={false}
        />
        <StatTile
          label="Spam filtered"
          value={analytics.spam_count}
          tone={analytics.spam_count > 0 ? "warn" : undefined}
        />
      </div>

      <VolumeTimeline data={analytics.timeline} />

      <div className="grid gap-4 lg:grid-cols-3">
        <SentimentSplit
          sentiment={analytics.sentiment}
          ratio={analytics.sentiment_ratio}
        />
        <PlatformBars
          breakdown={analytics.platform_breakdown}
          onSelect={(platform) => drillTo({ platform })}
        />
        <CategoryBars
          title="Language distribution"
          hint="Detected per message; Hinglish is tracked separately from English and Hindi"
          data={languages}
          height={200}
          onSelect={(label) => {
            const match = analytics.language_breakdown.find(
              (entry) => languageLabel(entry.code) === label,
            );
            if (match) drillTo({ language: match.code });
          }}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <TopicShare
          topics={analytics.topics}
          onSelect={(topicId) => drillTo({ topic: topicId })}
        />
        <KeywordList
          title="Trending keywords"
          items={analytics.top_keywords}
          onSelect={(term) => drillTo({ q: term })}
        />
        <div className="space-y-4">
          <KeywordList
            title="Trending teams"
            items={analytics.trending_teams.map((item) => ({
              term: item.name,
              count: item.count,
            }))}
            onSelect={(term) => drillTo({ q: term })}
            emptyHint="No team mentions detected. Add team names to the session metadata to improve detection."
          />
          <KeywordList
            title="Trending players"
            items={analytics.trending_players.map((item) => ({
              term: item.name,
              count: item.count,
            }))}
            onSelect={(term) => drillTo({ q: term })}
            emptyHint="No player mentions detected yet."
          />
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Activity spikes" bodyClassName="p-0">
          {analytics.spikes.length === 0 ? (
            <EmptyState
              title="No spikes detected"
              description="A spike is recorded when the message rate exceeds its rolling baseline by a wide margin."
            />
          ) : (
            <ul className="divide-y divide-hairline/60">
              {analytics.spikes.map((spike) => (
                <li key={spike.id} className="px-4 py-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="font-mono text-sm text-ink">
                      {formatClock(spike.timestamp)}
                    </span>
                    <span className="text-sm font-semibold tabular-nums text-state-warn">
                      +{formatPercent(spike.increase_pct, 0)}
                    </span>
                  </div>
                  <div className="mono mt-0.5">
                    {formatRate(spike.baseline_rate)} → {formatRate(spike.peak_rate)}{" "}
                    msgs/min · {formatNumber(spike.message_count)} messages
                    {spike.dominant_sentiment ? (
                      <>
                        {" · "}
                        <span style={{ color: SENTIMENT_COLOR[spike.dominant_sentiment] }}>
                          {spike.dominant_sentiment}
                        </span>
                      </>
                    ) : null}
                  </div>
                  {spike.top_keywords.length > 0 ? (
                    <p className="mt-1 text-2xs text-ink-faint">
                      {spike.top_keywords.slice(0, 8).join(" · ")}
                    </p>
                  ) : null}
                  {spike.explanation ? (
                    <p className="mt-1.5 rounded border border-edge bg-surface-raised px-2 py-1.5 text-2xs text-ink-secondary">
                      {spike.explanation}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Most active users" bodyClassName="p-0">
          {analytics.top_users.length === 0 ? (
            <EmptyState title="No users yet" />
          ) : (
            <div className="overflow-x-auto">
              <table className="table-dense">
                <thead>
                  <tr>
                    <th>User</th>
                    <th className="text-right">Messages</th>
                    <th className="text-right">Avg sentiment</th>
                  </tr>
                </thead>
                <tbody>
                  {analytics.top_users.map((user) => (
                    <tr key={`${user.author_id ?? user.author_name}`}>
                      <td>
                        <button
                          type="button"
                          className="text-ink hover:text-accent"
                          onClick={() => drillTo({ author: user.author_name })}
                        >
                          {user.author_name}
                        </button>
                      </td>
                      <td className="text-right tabular-nums text-ink">
                        {formatCompact(user.messages)}
                      </td>
                      <td
                        className="text-right tabular-nums"
                        style={{
                          color:
                            user.average_sentiment > 0.15
                              ? SENTIMENT_COLOR.POSITIVE
                              : user.average_sentiment < -0.15
                                ? SENTIMENT_COLOR.NEGATIVE
                                : SENTIMENT_COLOR.NEUTRAL,
                        }}
                      >
                        {user.average_sentiment.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Most polarising messages" bodyClassName="p-0">
        {analytics.top_messages.length === 0 ? (
          <EmptyState title="Nothing to show yet" />
        ) : (
          <ul className="divide-y divide-hairline/60">
            {analytics.top_messages.map((message) => (
              <li key={message.id} className="flex gap-3 px-4 py-2.5">
                <span
                  aria-hidden
                  className="mt-1.5 h-2 w-2 shrink-0 rounded-sm"
                  style={{
                    background: SENTIMENT_COLOR[message.sentiment ?? "NEUTRAL"],
                  }}
                />
                <div className="min-w-0 flex-1">
                  <p className="break-words text-sm text-ink-secondary">
                    {message.message_text}
                  </p>
                  <div className="mono mt-1">
                    {message.author_name ?? "unknown"} · {message.platform} ·{" "}
                    {formatClock(message.timestamp)} · score{" "}
                    {message.sentiment_score.toFixed(2)}
                  </div>
                </div>
                <StatusBadge status={message.sentiment ?? "NEUTRAL"} />
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {analytics.sources && analytics.sources.length > 0 ? (
        <Panel title="Source contribution" bodyClassName="p-0">
          <div className="overflow-x-auto">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Platform</th>
                  <th>Status</th>
                  <th className="text-right">Messages</th>
                  <th>Last message</th>
                </tr>
              </thead>
              <tbody>
                {analytics.sources.map((source) => (
                  <tr key={source.id}>
                    <td className="text-ink">{source.name}</td>
                    <td className="mono">
                      {source.platform} · {source.source_type}
                    </td>
                    <td>
                      <StatusBadge status={source.status} />
                    </td>
                    <td className="text-right tabular-nums text-ink">
                      {formatCompact(source.messages_collected)}
                    </td>
                    <td className="mono">{formatClock(source.last_message_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}
    </div>
  );
}
