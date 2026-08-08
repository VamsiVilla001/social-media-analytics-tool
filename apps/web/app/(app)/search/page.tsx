"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState, type FormEvent } from "react";

import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  PlatformTag,
  Spinner,
  StatusBadge,
  Toolbar,
  cx,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { formatDateTime, languageLabel } from "@/lib/format";
import { SENTIMENT_COLOR } from "@/lib/viz";
import { eventService, exportService, messageService, sessionService, systemService } from "@/services";

type Mode = "auto" | "text" | "exact" | "semantic";

const PAGE_SIZE = 50;

export default function SearchPage() {
  return (
    <Suspense fallback={<Spinner label="Loading search" />}>
      <MessageSearch />
    </Suspense>
  );
}

function MessageSearch() {
  const params = useSearchParams();

  const [query, setQuery] = useState(params.get("q") ?? "");
  const [mode, setMode] = useState<Mode>("auto");
  const [eventId, setEventId] = useState(params.get("event") ?? "");
  const [sessionId, setSessionId] = useState(params.get("session") ?? "");
  const [platform, setPlatform] = useState(params.get("platform") ?? "");
  const [sentiment, setSentiment] = useState(params.get("sentiment") ?? "");
  const [language, setLanguage] = useState(params.get("language") ?? "");
  const [author, setAuthor] = useState(params.get("author") ?? "");
  const [topicId, setTopicId] = useState(params.get("topic") ?? "");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [includeSpam, setIncludeSpam] = useState(false);
  const [offset, setOffset] = useState(0);
  const [submitted, setSubmitted] = useState(0);

  const capabilities = useQuery("search-capabilities", systemService.searchCapabilities);
  const events = useQuery("search-events", useCallback(() => eventService.list({ limit: 100 }), []));
  const sessions = useQuery(
    `search-sessions:${eventId}`,
    useCallback(
      () => sessionService.list({ event_id: eventId || undefined, limit: 200 }),
      [eventId],
    ),
  );

  const filters = {
    q: query || undefined,
    mode,
    event_id: eventId || undefined,
    session_id: sessionId || undefined,
    platform: platform || undefined,
    sentiment: sentiment || undefined,
    language: language || undefined,
    author: author || undefined,
    topic_id: topicId || undefined,
    start: start ? new Date(start).toISOString() : undefined,
    end: end ? new Date(end).toISOString() : undefined,
    include_spam: includeSpam,
    limit: PAGE_SIZE,
    offset,
  };

  const results = useQuery(
    `search:${submitted}:${offset}`,
    useCallback(() => messageService.search(filters), [submitted, offset]),
  );

  // Deep links from analytics arrive with filters in the URL — run them at once.
  useEffect(() => {
    setSubmitted((value) => value + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setOffset(0);
    setSubmitted((value) => value + 1);
  }

  const semanticAvailable = capabilities.data?.semantic ?? false;
  const data = results.data;

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Intelligence"
        title="Search"
        subtitle="Full-text across every stored message, with semantic search when pgvector is enabled"
        actions={
          <button
            type="button"
            className="btn-secondary"
            disabled={!sessionId && !eventId}
            title={
              !sessionId && !eventId
                ? "Pick an event or session to scope the export"
                : undefined
            }
            onClick={() =>
              void exportService.messages({
                session_id: sessionId || undefined,
                event_id: eventId || undefined,
                platform: platform || undefined,
                sentiment: sentiment || undefined,
                language: language || undefined,
                author: author || undefined,
                q: query || undefined,
                include_spam: includeSpam,
                format: "csv",
              })
            }
          >
            Export results
          </button>
        }
      />

      <form onSubmit={onSubmit} className="space-y-3">
        <Toolbar>
          <div className="min-w-[18rem] flex-1">
            <label className="label" htmlFor="search-q">
              Query
            </label>
            <input
              id="search-q"
              className="field"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="e.g. production quality, clutch, lag"
            />
          </div>
          <div className="w-44">
            <label className="label" htmlFor="search-mode">
              Mode
            </label>
            <select
              id="search-mode"
              className="field"
              value={mode}
              onChange={(event) => setMode(event.target.value as Mode)}
            >
              <option value="auto">Auto</option>
              <option value="text">Full text</option>
              <option value="exact">Exact substring</option>
              <option value="semantic" disabled={!semanticAvailable}>
                Semantic {semanticAvailable ? "" : "(pgvector off)"}
              </option>
            </select>
          </div>
          <button type="submit" className="btn-primary">
            Search
          </button>
        </Toolbar>

        <Toolbar>
          <div className="w-56">
            <label className="label" htmlFor="search-event">
              Event
            </label>
            <select
              id="search-event"
              className="field"
              value={eventId}
              onChange={(event) => {
                setEventId(event.target.value);
                setSessionId("");
              }}
            >
              <option value="">All events</option>
              {(events.data?.items ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </div>
          <div className="w-56">
            <label className="label" htmlFor="search-session">
              Session
            </label>
            <select
              id="search-session"
              className="field"
              value={sessionId}
              onChange={(event) => setSessionId(event.target.value)}
            >
              <option value="">All sessions</option>
              {(sessions.data?.items ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </div>
          <div className="w-36">
            <label className="label" htmlFor="search-platform">
              Platform
            </label>
            <select
              id="search-platform"
              className="field"
              value={platform}
              onChange={(event) => setPlatform(event.target.value)}
            >
              <option value="">All</option>
              <option value="YOUTUBE">YouTube</option>
              <option value="INSTAGRAM">Instagram</option>
            </select>
          </div>
          <div className="w-36">
            <label className="label" htmlFor="search-sentiment">
              Sentiment
            </label>
            <select
              id="search-sentiment"
              className="field"
              value={sentiment}
              onChange={(event) => setSentiment(event.target.value)}
            >
              <option value="">All</option>
              <option value="POSITIVE">Positive</option>
              <option value="NEUTRAL">Neutral</option>
              <option value="NEGATIVE">Negative</option>
            </select>
          </div>
          <div className="w-36">
            <label className="label" htmlFor="search-language">
              Language
            </label>
            <select
              id="search-language"
              className="field"
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
            >
              <option value="">All</option>
              {["en", "hi", "hi-Latn", "ta", "te", "kn", "ml", "bn", "mixed", "und"].map(
                (code) => (
                  <option key={code} value={code}>
                    {languageLabel(code)}
                  </option>
                ),
              )}
            </select>
          </div>
          <div className="w-40">
            <label className="label" htmlFor="search-author">
              Username
            </label>
            <input
              id="search-author"
              className="field"
              value={author}
              onChange={(event) => setAuthor(event.target.value)}
              placeholder="contains…"
            />
          </div>
          <div className="w-48">
            <label className="label" htmlFor="search-start">
              From
            </label>
            <input
              id="search-start"
              type="datetime-local"
              className="field"
              value={start}
              onChange={(event) => setStart(event.target.value)}
            />
          </div>
          <div className="w-48">
            <label className="label" htmlFor="search-end">
              To
            </label>
            <input
              id="search-end"
              type="datetime-local"
              className="field"
              value={end}
              onChange={(event) => setEnd(event.target.value)}
            />
          </div>
          <label className="flex items-center gap-2 pb-2 text-xs text-ink-secondary">
            <input
              type="checkbox"
              checked={includeSpam}
              onChange={(event) => setIncludeSpam(event.target.checked)}
              className="h-3.5 w-3.5 rounded border-edge bg-surface-raised"
            />
            Include spam
          </label>
          {topicId ? (
            <button
              type="button"
              className="btn-ghost pb-2 text-xs"
              onClick={() => setTopicId("")}
            >
              Clear topic filter
            </button>
          ) : null}
        </Toolbar>
      </form>

      {results.error ? <ErrorNote message={results.error} /> : null}

      <Panel
        title={
          data
            ? `Results · ${data.total.toLocaleString()} · ${data.mode}`
            : "Results"
        }
        bodyClassName="p-0"
        actions={
          data && !data.semantic_available && mode === "semantic" ? (
            <span className="text-2xs text-state-warn">
              pgvector unavailable — answered with full-text ranking
            </span>
          ) : null
        }
      >
        {results.loading && !data ? (
          <Spinner label="Searching" />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title="No messages match"
            description="Loosen a filter, or widen the time range."
          />
        ) : (
          <>
            <ul className="divide-y divide-hairline/60">
              {data.items.map((message) => (
                <li key={message.id} className="flex gap-3 px-4 py-2.5">
                  <span className="mono w-32 shrink-0 pt-0.5">
                    {formatDateTime(message.timestamp)}
                  </span>
                  <PlatformTag platform={message.platform} />
                  <span className="w-36 shrink-0 truncate text-xs text-ink-secondary">
                    {message.author_name ?? "unknown"}
                  </span>
                  <span className="min-w-0 flex-1 break-words text-sm text-ink">
                    {message.message_text}
                    {message.keywords && message.keywords.length > 0 ? (
                      <span className="mt-1 block text-2xs text-ink-faint">
                        {message.keywords.slice(0, 8).join(" · ")}
                      </span>
                    ) : null}
                  </span>
                  <span className="flex shrink-0 items-center gap-2">
                    {message.language ? (
                      <span className="mono">{message.language}</span>
                    ) : null}
                    {typeof message.score === "number" ? (
                      <span className="mono" title="Semantic similarity">
                        {message.score.toFixed(2)}
                      </span>
                    ) : null}
                    {message.is_spam ? <StatusBadge status="ERROR" /> : null}
                    {message.sentiment ? (
                      <span
                        className={cx("chip border-edge")}
                        style={{
                          color: SENTIMENT_COLOR[message.sentiment],
                          borderColor: `${SENTIMENT_COLOR[message.sentiment]}55`,
                        }}
                      >
                        {message.sentiment}
                      </span>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>

            <div className="flex items-center justify-between border-t border-hairline px-4 py-2.5">
              <span className="mono">
                {data.offset + 1}–{data.offset + data.items.length} of{" "}
                {data.total.toLocaleString()}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="btn-secondary px-2 py-1 text-xs"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn-secondary px-2 py-1 text-xs"
                  disabled={!data.has_more}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </Panel>
    </div>
  );
}
