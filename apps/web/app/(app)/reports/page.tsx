"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useState } from "react";

import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  Spinner,
  StatusBadge,
  cx,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { formatDateTime } from "@/lib/format";
import { summaryService, systemService } from "@/services";
import type { SummaryRecord } from "@tesseract/shared-types";

export default function ReportsPage() {
  return (
    <Suspense fallback={<Spinner label="Loading reports" />}>
      <Reports />
    </Suspense>
  );
}

function Reports() {
  const params = useSearchParams();
  const sessionId = params.get("session") ?? undefined;
  const eventId = params.get("event") ?? undefined;
  const [selected, setSelected] = useState<SummaryRecord | null>(null);

  const aiStatus = useQuery("ai-status", systemService.aiStatus);
  const summaries = useQuery(
    `summaries:${sessionId ?? ""}:${eventId ?? ""}`,
    useCallback(
      () => summaryService.list({ session_id: sessionId, event_id: eventId, limit: 50 }),
      [sessionId, eventId],
    ),
  );

  const items = summaries.data ?? [];
  const active = selected ?? items[0] ?? null;

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Intelligence"
        title="Reports"
        subtitle="AI session and event briefings, built from aggregates rather than raw chat"
        actions={
          aiStatus.data ? (
            <span
              className={cx(
                "chip",
                aiStatus.data.enabled
                  ? "border-state-good/40 bg-state-good/10 text-state-good"
                  : "border-edge bg-surface-raised text-ink-muted",
              )}
            >
              {aiStatus.data.enabled
                ? `Model: ${aiStatus.data.model}`
                : "Offline summariser"}
            </span>
          ) : null
        }
      />

      {!aiStatus.data?.enabled ? (
        <div className="rounded-md border border-edge bg-surface-raised px-3 py-2 text-xs text-ink-secondary">
          <strong className="text-ink">No language model configured.</strong> Summaries
          are generated deterministically from the analytics aggregates — accurate but
          descriptive. Set <code className="font-mono">ANTHROPIC_API_KEY</code> to enable
          the full narrative briefing.
        </div>
      ) : null}

      {summaries.error ? <ErrorNote message={summaries.error} /> : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,18rem)_minmax(0,1fr)]">
        <Panel title={`Summaries · ${items.length}`} bodyClassName="p-0">
          {summaries.loading && items.length === 0 ? (
            <Spinner />
          ) : items.length === 0 ? (
            <EmptyState
              title="No summaries yet"
              description="Generate one from a session's or event's analytics screen."
            />
          ) : (
            <ul className="divide-y divide-hairline/60">
              {items.map((summary) => {
                const isActive = active?.id === summary.id;
                const headline =
                  (summary.content as { headline?: string }).headline ??
                  "Untitled summary";
                return (
                  <li key={summary.id}>
                    <button
                      type="button"
                      onClick={() => setSelected(summary)}
                      className={cx(
                        "w-full px-3 py-2.5 text-left transition",
                        isActive
                          ? "bg-accent/10"
                          : "hover:bg-surface-raised/70",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <StatusBadge status={summary.summary_type} />
                        <span className="mono">
                          {formatDateTime(summary.created_at)}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-ink-secondary">
                        {headline}
                      </p>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>

        {active ? <SummaryView summary={active} /> : <Panel><EmptyState title="Select a summary" /></Panel>}
      </div>
    </div>
  );
}

function Section({
  title,
  items,
}: {
  title: string;
  items: unknown;
}) {
  const list = Array.isArray(items) ? (items as unknown[]) : [];
  if (list.length === 0) return null;
  return (
    <div>
      <h3 className="panel-title mb-1.5">{title}</h3>
      <ul className="space-y-1">
        {list.map((item, index) => (
          <li
            key={index}
            className="flex gap-2 text-sm leading-relaxed text-ink-secondary"
          >
            <span aria-hidden className="mt-2 h-1 w-1 shrink-0 rounded-full bg-ink-faint" />
            <span className="min-w-0">{String(item)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MentionSection({ title, items }: { title: string; items: unknown }) {
  const list = Array.isArray(items)
    ? (items as { name?: string; mentions?: number; sentiment?: string; note?: string }[])
    : [];
  if (list.length === 0) return null;
  return (
    <div>
      <h3 className="panel-title mb-1.5">{title}</h3>
      <ul className="space-y-1.5">
        {list.map((item, index) => (
          <li key={index} className="text-sm">
            <span className="text-ink">{item.name}</span>
            {typeof item.mentions === "number" ? (
              <span className="mono ml-2">{item.mentions} mentions</span>
            ) : null}
            {item.sentiment ? (
              <span className="mono ml-2">{item.sentiment}</span>
            ) : null}
            {item.note ? (
              <p className="text-xs text-ink-muted">{item.note}</p>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

function SummaryView({ summary }: { summary: SummaryRecord }) {
  const content = summary.content as Record<string, unknown>;
  const metadata = summary.metadata as { generator?: string; reason?: string };
  const topics = Array.isArray(content.main_topics)
    ? (content.main_topics as {
        name?: string;
        share_pct?: number;
        what_was_said?: string;
      }[])
    : [];
  const moments = Array.isArray(content.important_moments)
    ? (content.important_moments as {
        timestamp?: string;
        what_happened?: string;
        chat_reaction?: string;
        evidence?: string;
      }[])
    : [];
  const highlights = Array.isArray(content.session_highlights)
    ? (content.session_highlights as { session?: string; highlight?: string }[])
    : [];

  return (
    <Panel
      title={`${summary.summary_type} summary`}
      actions={
        <span className="mono">
          {metadata.generator === "anthropic"
            ? summary.model ?? "model"
            : "deterministic"}{" "}
          · {formatDateTime(summary.created_at)}
        </span>
      }
    >
      <div className="space-y-6">
        {typeof content.headline === "string" ? (
          <p className="text-base font-medium leading-relaxed text-ink">
            {content.headline}
          </p>
        ) : null}

        {typeof content.overall_summary === "string" ? (
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-secondary">
            {content.overall_summary}
          </p>
        ) : null}

        {typeof content.audience_reaction === "string" ? (
          <div>
            <h3 className="panel-title mb-1.5">Audience reaction</h3>
            <p className="text-sm leading-relaxed text-ink-secondary">
              {content.audience_reaction}
            </p>
          </div>
        ) : null}

        {typeof content.narrative_arc === "string" ? (
          <div>
            <h3 className="panel-title mb-1.5">Narrative arc</h3>
            <p className="text-sm leading-relaxed text-ink-secondary">
              {content.narrative_arc}
            </p>
          </div>
        ) : null}

        {topics.length > 0 ? (
          <div>
            <h3 className="panel-title mb-1.5">Main topics</h3>
            <ul className="space-y-2">
              {topics.map((topic, index) => (
                <li key={index} className="text-sm">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-ink">{topic.name}</span>
                    <span className="mono tabular-nums">
                      {typeof topic.share_pct === "number"
                        ? `${topic.share_pct.toFixed(1)}%`
                        : ""}
                    </span>
                  </div>
                  {topic.what_was_said ? (
                    <p className="text-xs leading-relaxed text-ink-muted">
                      {topic.what_was_said}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div className="grid gap-6 sm:grid-cols-2">
          <MentionSection title="Trending teams" items={content.trending_teams} />
          <MentionSection title="Trending players" items={content.trending_players} />
          <Section title="Positive reactions" items={content.positive_reactions} />
          <Section title="Negative feedback" items={content.negative_feedback} />
          <Section title="Broadcast feedback" items={content.broadcast_feedback} />
          <Section title="Technical complaints" items={content.technical_complaints} />
          <Section title="Sponsor mentions" items={content.sponsor_mentions} />
          <Section title="Memes and trends" items={content.memes_and_trends} />
          <Section title="Community requests" items={content.community_requests} />
          <Section title="Recommendations" items={content.recommendations} />
        </div>

        {moments.length > 0 ? (
          <div>
            <h3 className="panel-title mb-1.5">Important moments</h3>
            <ul className="space-y-2">
              {moments.map((moment, index) => (
                <li
                  key={index}
                  className="rounded border border-hairline bg-surface-raised px-3 py-2"
                >
                  <div className="mono">{moment.timestamp}</div>
                  <p className="mt-0.5 text-sm text-ink">{moment.what_happened}</p>
                  {moment.chat_reaction ? (
                    <p className="text-xs text-ink-secondary">{moment.chat_reaction}</p>
                  ) : null}
                  {moment.evidence ? (
                    <p className="mt-1 text-2xs text-ink-faint">{moment.evidence}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {highlights.length > 0 ? (
          <div>
            <h3 className="panel-title mb-1.5">Session highlights</h3>
            <ul className="space-y-1.5">
              {highlights.map((item, index) => (
                <li key={index} className="text-sm">
                  <span className="text-ink">{item.session}</span>
                  <p className="text-xs text-ink-secondary">{item.highlight}</p>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {typeof content.data_caveats === "string" && content.data_caveats ? (
          <div className="rounded border border-edge bg-surface-raised px-3 py-2">
            <h3 className="panel-title mb-1">Caveats</h3>
            <p className="text-xs leading-relaxed text-ink-muted">
              {content.data_caveats}
            </p>
          </div>
        ) : null}
      </div>
    </Panel>
  );
}
