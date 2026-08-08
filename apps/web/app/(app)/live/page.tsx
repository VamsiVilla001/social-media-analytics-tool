"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  PlatformTag,
  Spinner,
  StatTile,
  StatusBadge,
  Toolbar,
  cx,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { useWebSocket } from "@/hooks/useWebSocket";
import { formatClock, formatCompact, formatRate, languageLabel } from "@/lib/format";
import { SENTIMENT_COLOR } from "@/lib/viz";
import { messageService, sessionService } from "@/services";
import type {
  LiveAnalyticsFrame,
  LiveMessageFrame,
  MessageRecord,
} from "@tesseract/shared-types";

const FEED_CAP = 400;

interface FeedRow {
  key: string;
  platform: string;
  author: string;
  text: string;
  timestamp: string;
  sourceName: string;
  language: string | null;
  sentiment: string | null;
  live: boolean;
}

function fromRecord(message: MessageRecord, sourceName: string): FeedRow {
  return {
    key: `db-${message.id}`,
    platform: message.platform,
    author: message.author_name ?? "unknown",
    text: message.message_text,
    timestamp: message.timestamp,
    sourceName,
    language: message.language,
    sentiment: message.sentiment,
    live: false,
  };
}

export default function LiveMonitorPage() {
  return (
    <Suspense fallback={<Spinner label="Loading live monitor" />}>
      <LiveMonitor />
    </Suspense>
  );
}

function LiveMonitor() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const sessionId = searchParams.get("session");

  const sessions = useQuery(
    "live-sessions",
    useCallback(
      () => sessionService.list({ status: "LIVE", limit: 50 }),
      [],
    ),
    { refreshInterval: 30_000 },
  );

  // Default to the first live session so the screen is useful on arrival.
  useEffect(() => {
    if (!sessionId && sessions.data && sessions.data.items.length > 0) {
      const first = sessions.data.items[0];
      if (first) router.replace(`/live?session=${first.id}`);
    }
  }, [sessionId, sessions.data, router]);

  if (sessions.loading && !sessions.data) return <Spinner label="Finding live sessions" />;

  const liveSessions = sessions.data?.items ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Collection"
        title="Live Monitor"
        subtitle="Real-time feed pushed over WebSockets — nothing here polls the API"
        actions={
          liveSessions.length > 0 ? (
            <select
              className="field w-auto min-w-[16rem]"
              value={sessionId ?? ""}
              onChange={(event) => router.replace(`/live?session=${event.target.value}`)}
            >
              {liveSessions.map((session) => (
                <option key={session.id} value={session.id}>
                  {session.name} — {session.session_code}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      {liveSessions.length === 0 ? (
        <Panel>
          <EmptyState
            title="No session is live"
            description="Start collection on a session to see its chat here."
            action={
              <Link href="/sessions" className="btn-primary">
                Go to sessions
              </Link>
            }
          />
        </Panel>
      ) : sessionId ? (
        <LiveSessionView sessionId={sessionId} />
      ) : null}
    </div>
  );
}

function LiveSessionView({ sessionId }: { sessionId: string }) {
  const [rows, setRows] = useState<FeedRow[]>([]);
  const [paused, setPaused] = useState(false);
  const [platformFilter, setPlatformFilter] = useState("");
  const [sentimentFilter, setSentimentFilter] = useState("");
  const [languageFilter, setLanguageFilter] = useState("");
  const [keyword, setKeyword] = useState("");
  const [rate, setRate] = useState(0);

  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  const rateWindow = useRef<number[]>([]);

  const session = useQuery(
    `live-session:${sessionId}`,
    useCallback(() => sessionService.get(sessionId), [sessionId]),
    { refreshInterval: 15_000 },
  );

  // Seed the feed with recent history so the panel is never blank on arrival.
  useEffect(() => {
    let cancelled = false;
    setRows([]);
    (async () => {
      try {
        const history = await messageService.feed({ session_id: sessionId, limit: 60 });
        if (cancelled) return;
        const sourceNames = new Map(
          (session.data?.sources ?? []).map((source) => [source.id, source.name]),
        );
        setRows(
          history.items.map((message) =>
            fromRecord(message, sourceNames.get(message.source_id) ?? "source"),
          ),
        );
      } catch {
        /* the socket will fill the feed instead */
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  const onMessageFrame = useCallback((frame: LiveMessageFrame) => {
    if (frame.type !== "messages") return;

    const now = Date.now();
    rateWindow.current = [
      ...rateWindow.current.filter((stamp) => now - stamp < 60_000),
      ...frame.messages.map(() => now),
    ];
    setRate(rateWindow.current.length);

    if (pausedRef.current) return;

    setRows((previous) => {
      const incoming = frame.messages.map<FeedRow>((message) => ({
        key: `${message.source_id}-${message.external_message_id}`,
        platform: message.platform,
        author: message.author_name ?? "unknown",
        text: message.message_text,
        timestamp: message.timestamp,
        sourceName: message.source_name,
        language: null,
        sentiment: null,
        live: true,
      }));
      const seen = new Set(previous.map((row) => row.key));
      const fresh = incoming.filter((row) => !seen.has(row.key));
      return [...fresh.reverse(), ...previous].slice(0, FEED_CAP);
    });
  }, []);

  const messageSocket = useWebSocket<LiveMessageFrame>(
    `/ws/sessions/${sessionId}/messages`,
    { onMessage: onMessageFrame },
  );

  const analyticsSocket = useWebSocket<LiveAnalyticsFrame>(
    `/ws/sessions/${sessionId}/analytics`,
  );
  const analytics = analyticsSocket.lastFrame;

  // Decay the rate readout when the stream goes quiet.
  useEffect(() => {
    const timer = setInterval(() => {
      const now = Date.now();
      rateWindow.current = rateWindow.current.filter((stamp) => now - stamp < 60_000);
      setRate(rateWindow.current.length);
    }, 5_000);
    return () => clearInterval(timer);
  }, []);

  const filtered = useMemo(() => {
    const needle = keyword.trim().toLowerCase();
    return rows.filter((row) => {
      if (platformFilter && row.platform !== platformFilter) return false;
      if (sentimentFilter && row.sentiment !== sentimentFilter) return false;
      if (languageFilter && row.language !== languageFilter) return false;
      if (needle && !row.text.toLowerCase().includes(needle)) return false;
      return true;
    });
  }, [rows, platformFilter, sentimentFilter, languageFilter, keyword]);

  const languages = useMemo(
    () =>
      Array.from(
        new Set(rows.map((row) => row.language).filter((code): code is string => !!code)),
      ),
    [rows],
  );

  const sources = session.data?.sources ?? [];
  const sentiment = analytics?.sentiment ?? {};
  const total =
    analytics?.total_messages ?? session.data?.message_count ?? 0;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatTile
          label="Feed"
          value={
            messageSocket.state === "open"
              ? "Connected"
              : messageSocket.state === "connecting"
                ? "Connecting"
                : "Disconnected"
          }
          tone={
            messageSocket.state === "open"
              ? "good"
              : messageSocket.state === "connecting"
                ? "busy"
                : "critical"
          }
          compact={false}
        />
        <StatTile label="Messages / min" value={formatRate(rate)} compact={false} />
        <StatTile label="Total messages" value={total} />
        <StatTile
          label="Unique users"
          value={analytics?.unique_users ?? 0}
        />
        <StatTile
          label="Sources connected"
          value={`${sources.filter((s) => s.is_collecting).length} / ${sources.length}`}
          compact={false}
        />
      </div>

      <Toolbar>
        <div className="min-w-[14rem] flex-1">
          <label className="label" htmlFor="live-keyword">
            Keyword
          </label>
          <input
            id="live-keyword"
            className="field"
            placeholder="Filter the visible feed…"
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
        </div>
        <div className="w-40">
          <label className="label" htmlFor="live-platform">
            Platform
          </label>
          <select
            id="live-platform"
            className="field"
            value={platformFilter}
            onChange={(event) => setPlatformFilter(event.target.value)}
          >
            <option value="">All</option>
            <option value="YOUTUBE">YouTube</option>
            <option value="INSTAGRAM">Instagram</option>
          </select>
        </div>
        <div className="w-40">
          <label className="label" htmlFor="live-sentiment">
            Sentiment
          </label>
          <select
            id="live-sentiment"
            className="field"
            value={sentimentFilter}
            onChange={(event) => setSentimentFilter(event.target.value)}
          >
            <option value="">All</option>
            <option value="POSITIVE">Positive</option>
            <option value="NEUTRAL">Neutral</option>
            <option value="NEGATIVE">Negative</option>
          </select>
        </div>
        <div className="w-40">
          <label className="label" htmlFor="live-language">
            Language
          </label>
          <select
            id="live-language"
            className="field"
            value={languageFilter}
            onChange={(event) => setLanguageFilter(event.target.value)}
          >
            <option value="">All</option>
            {languages.map((code) => (
              <option key={code} value={code}>
                {languageLabel(code)}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className={cx("btn-secondary", paused && "border-state-warn/60 text-state-warn")}
          onClick={() => setPaused((value) => !value)}
        >
          {paused ? "Resume feed" : "Pause feed"}
        </button>
      </Toolbar>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel
          title={`Live feed · ${filtered.length}${paused ? " (paused)" : ""}`}
          bodyClassName="p-0"
          actions={
            <span className="mono">
              {rows.length >= FEED_CAP ? `showing newest ${FEED_CAP}` : ""}
            </span>
          }
        >
          {filtered.length === 0 ? (
            <EmptyState
              title={paused ? "Feed paused" : "Waiting for messages"}
              description={
                messageSocket.state === "open"
                  ? "Connected. Messages appear the moment a collector ingests them."
                  : "Reconnecting to the live channel…"
              }
            />
          ) : (
            <ul className="max-h-[62vh] divide-y divide-hairline/50 overflow-y-auto">
              {filtered.map((row) => (
                <li
                  key={row.key}
                  className={cx(
                    "flex items-start gap-2.5 px-3 py-2",
                    row.live && "animate-slide-in",
                  )}
                >
                  <span className="mono w-16 shrink-0 pt-0.5 tabular-nums">
                    {formatClock(row.timestamp)}
                  </span>
                  <PlatformTag platform={row.platform} />
                  <span className="w-32 shrink-0 truncate text-xs text-ink-secondary">
                    {row.author}
                  </span>
                  <span className="min-w-0 flex-1 break-words text-sm text-ink">
                    {row.text}
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5">
                    {row.language ? (
                      <span className="mono" title={languageLabel(row.language)}>
                        {row.language}
                      </span>
                    ) : null}
                    {row.sentiment ? (
                      <span
                        aria-label={row.sentiment}
                        title={row.sentiment}
                        className="h-2 w-2 rounded-sm"
                        style={{ background: SENTIMENT_COLOR[row.sentiment] }}
                      />
                    ) : (
                      <span
                        aria-label="Awaiting enrichment"
                        title="Awaiting enrichment"
                        className="h-2 w-2 rounded-sm border border-edge"
                      />
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <div className="space-y-4">
          <Panel title="Source health" bodyClassName="p-0">
            {sources.length === 0 ? (
              <EmptyState title="No sources" />
            ) : (
              <ul className="divide-y divide-hairline/60">
                {sources.map((source) => (
                  <li key={source.id} className="px-3 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-2">
                        <PlatformTag platform={source.platform} />
                        <span className="truncate text-sm text-ink">{source.name}</span>
                      </span>
                      <StatusBadge status={source.status} />
                    </div>
                    <div className="mono mt-1">
                      {formatCompact(source.messages_collected)} collected
                    </div>
                    {source.last_error ? (
                      <p className="mt-1 line-clamp-2 text-2xs text-state-critical">
                        {source.last_error}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel title="Sentiment (rolling)">
            {Object.keys(sentiment).length === 0 ? (
              <p className="text-xs text-ink-faint">
                Waiting for the first analytics snapshot…
              </p>
            ) : (
              <dl className="space-y-2">
                {(["POSITIVE", "NEUTRAL", "NEGATIVE"] as const).map((key) => (
                  <div key={key} className="flex items-center gap-2">
                    <span
                      aria-hidden
                      className="h-2 w-2 shrink-0 rounded-sm"
                      style={{ background: SENTIMENT_COLOR[key] }}
                    />
                    <dt className="w-20 text-2xs uppercase tracking-wider text-ink-muted">
                      {key}
                    </dt>
                    <dd className="flex-1 text-sm tabular-nums text-ink">
                      {formatCompact(sentiment[key] ?? 0)}
                      <span className="ml-1.5 text-2xs text-ink-muted">
                        {(analytics?.sentiment_ratio?.[key] ?? 0).toFixed(1)}%
                      </span>
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </Panel>

          {analytics?.spikes && analytics.spikes.length > 0 ? (
            <Panel title="Recent spikes" bodyClassName="p-0">
              <ul className="divide-y divide-hairline/60">
                {analytics.spikes.map((spike) => (
                  <li key={spike.id} className="px-3 py-2">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="mono">{formatClock(spike.timestamp)}</span>
                      <span className="text-sm font-semibold text-state-warn">
                        +{Math.round(spike.increase_pct)}%
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-2xs text-ink-faint">
                      {spike.top_keywords.slice(0, 6).join(" · ")}
                    </p>
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}

          {messageSocket.state === "error" ? (
            <ErrorNote message="Live channel dropped. Reconnecting automatically…" />
          ) : null}
        </div>
      </div>
    </div>
  );
}
