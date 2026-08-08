"use client";

/**
 * Chart components.
 *
 * Rules enforced here (see lib/viz.ts for the validated palette):
 *  - one y-axis, never two;
 *  - categorical hues assigned in fixed order, never cycled — the tail folds
 *    into "Other";
 *  - a legend whenever there are ≥ 2 series, so identity is never colour-alone;
 *  - thin marks, recessive grid, 2px surface gaps between stacked segments;
 *  - a hover tooltip on every plotted form.
 */

import type { ReactNode } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatCompact, formatClock, formatNumber } from "@/lib/format";
import {
  AXIS_PROPS,
  CHART,
  PLATFORM_COLOR,
  SENTIMENT_COLOR,
  TOOLTIP_STYLE,
  seriesColor,
  topNWithOther,
} from "@/lib/viz";

const LEGEND_STYLE = {
  fontSize: 11,
  color: CHART.textSecondary,
  paddingTop: 8,
} as const;

export function ChartFrame({
  title,
  hint,
  actions,
  height = 240,
  children,
  empty,
}: {
  title: string;
  hint?: string;
  actions?: ReactNode;
  height?: number;
  children: ReactNode;
  empty?: boolean;
}) {
  return (
    <section className="panel flex flex-col">
      <header className="panel-header">
        <div className="min-w-0">
          <h3 className="panel-title">{title}</h3>
          {hint ? <p className="mt-0.5 text-2xs text-ink-faint">{hint}</p> : null}
        </div>
        {actions}
      </header>
      <div className="p-3" style={{ height }}>
        {empty ? (
          <div className="flex h-full items-center justify-center text-xs text-ink-faint">
            No data yet
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            {children as never}
          </ResponsiveContainer>
        )}
      </div>
    </section>
  );
}

/* ---------------------------------------------------------------------------
 * Volume + sentiment over time
 * ------------------------------------------------------------------------ */

export interface TimelineDatum {
  bucket: string;
  total: number;
  positive: number;
  neutral: number;
  negative: number;
}

export function VolumeTimeline({
  data,
  height = 260,
  onSelect,
}: {
  data: TimelineDatum[];
  height?: number;
  onSelect?: (bucket: string) => void;
}) {
  return (
    <ChartFrame
      title="Message volume"
      hint="Messages per minute, stacked by sentiment"
      height={height}
      empty={data.length === 0}
    >
      <AreaChart
        data={data}
        margin={{ top: 8, right: 12, bottom: 0, left: -12 }}
        onClick={(state) => {
          const label = state?.activeLabel;
          if (onSelect && typeof label === "string") onSelect(label);
        }}
      >
        <CartesianGrid stroke={CHART.grid} vertical={false} />
        <XAxis dataKey="bucket" tickFormatter={formatClock} minTickGap={44} {...AXIS_PROPS} />
        <YAxis tickFormatter={formatCompact} width={48} {...AXIS_PROPS} />
        <Tooltip
          {...TOOLTIP_STYLE}
          labelFormatter={(value) => formatClock(String(value))}
          formatter={(value: number, name: string) => [formatNumber(value), name]}
        />
        <Legend wrapperStyle={LEGEND_STYLE} iconType="plainline" iconSize={10} />
        <Area
          type="monotone"
          dataKey="positive"
          name="Positive"
          stackId="sentiment"
          stroke={SENTIMENT_COLOR.POSITIVE}
          strokeWidth={2}
          fill={SENTIMENT_COLOR.POSITIVE}
          fillOpacity={0.28}
        />
        <Area
          type="monotone"
          dataKey="neutral"
          name="Neutral"
          stackId="sentiment"
          stroke={SENTIMENT_COLOR.NEUTRAL}
          strokeWidth={2}
          fill={SENTIMENT_COLOR.NEUTRAL}
          fillOpacity={0.22}
        />
        <Area
          type="monotone"
          dataKey="negative"
          name="Negative"
          stackId="sentiment"
          stroke={SENTIMENT_COLOR.NEGATIVE}
          strokeWidth={2}
          fill={SENTIMENT_COLOR.NEGATIVE}
          fillOpacity={0.28}
        />
      </AreaChart>
    </ChartFrame>
  );
}

export function RateSparkline({ data }: { data: { bucket: string; total: number }[] }) {
  return (
    <ResponsiveContainer width="100%" height={56}>
      <LineChart data={data} margin={{ top: 4, right: 2, bottom: 0, left: 2 }}>
        <Tooltip
          {...TOOLTIP_STYLE}
          labelFormatter={(value) => formatClock(String(value))}
          formatter={(value: number) => [formatNumber(value), "Messages"]}
        />
        <Line
          type="monotone"
          dataKey="total"
          stroke={seriesColor(0)}
          strokeWidth={2}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

/* ---------------------------------------------------------------------------
 * Distributions
 * ------------------------------------------------------------------------ */

export function SentimentSplit({
  sentiment,
  ratio,
}: {
  sentiment: Record<string, number>;
  ratio: Record<string, number>;
}) {
  const rows = [
    { key: "POSITIVE", label: "Positive" },
    { key: "NEUTRAL", label: "Neutral" },
    { key: "NEGATIVE", label: "Negative" },
  ];
  const total = rows.reduce((sum, row) => sum + (sentiment[row.key] ?? 0), 0);

  return (
    <section className="panel">
      <header className="panel-header">
        <h3 className="panel-title">Audience sentiment</h3>
        <span className="mono">{formatNumber(total)} classified</span>
      </header>
      <div className="space-y-3 p-4">
        {/* A single stacked bar reads faster than a pie for three parts. */}
        <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded">
          {rows.map((row) => {
            const value = ratio[row.key] ?? 0;
            if (value <= 0) return null;
            return (
              <div
                key={row.key}
                className="h-full first:rounded-l last:rounded-r"
                style={{ width: `${value}%`, background: SENTIMENT_COLOR[row.key] }}
                title={`${row.label} ${value.toFixed(1)}%`}
              />
            );
          })}
        </div>
        <dl className="grid grid-cols-3 gap-3">
          {rows.map((row) => (
            <div key={row.key}>
              <dt className="flex items-center gap-1.5 text-2xs uppercase tracking-wider text-ink-muted">
                <span
                  aria-hidden
                  className="h-2 w-2 rounded-sm"
                  style={{ background: SENTIMENT_COLOR[row.key] }}
                />
                {row.label}
              </dt>
              <dd className="mt-1 text-lg font-semibold tabular-nums text-ink">
                {formatCompact(sentiment[row.key] ?? 0)}
                <span className="ml-1.5 text-xs font-normal text-ink-muted">
                  {(ratio[row.key] ?? 0).toFixed(1)}%
                </span>
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

export function CategoryBars({
  title,
  hint,
  data,
  colorMap,
  height = 240,
  onSelect,
  valueLabel = "Messages",
}: {
  title: string;
  hint?: string;
  data: { name: string; value: number }[];
  colorMap?: Record<string, string>;
  height?: number;
  onSelect?: (name: string) => void;
  valueLabel?: string;
}) {
  const rows = topNWithOther(data, 8);
  return (
    <ChartFrame title={title} hint={hint} height={height} empty={rows.length === 0}>
      <BarChart
        data={rows}
        layout="vertical"
        margin={{ top: 4, right: 28, bottom: 4, left: 4 }}
        barCategoryGap={6}
      >
        <CartesianGrid stroke={CHART.grid} horizontal={false} />
        <XAxis type="number" tickFormatter={formatCompact} {...AXIS_PROPS} />
        <YAxis
          type="category"
          dataKey="name"
          width={132}
          {...AXIS_PROPS}
          tick={{ fill: CHART.textSecondary, fontSize: 11 }}
        />
        <Tooltip
          {...TOOLTIP_STYLE}
          formatter={(value: number) => [formatNumber(value), valueLabel]}
        />
        <Bar
          dataKey="value"
          radius={[0, 4, 4, 0]}
          maxBarSize={16}
          isAnimationActive={false}
          onClick={(entry: { name?: string }) => {
            if (onSelect && entry?.name) onSelect(entry.name);
          }}
          cursor={onSelect ? "pointer" : undefined}
        >
          {rows.map((row, index) => (
            <Cell
              key={row.name}
              fill={colorMap?.[row.name] ?? seriesColor(index)}
              stroke={CHART.surface}
              strokeWidth={2}
            />
          ))}
        </Bar>
      </BarChart>
    </ChartFrame>
  );
}

export function PlatformBars({
  breakdown,
  onSelect,
}: {
  breakdown: Record<string, number>;
  onSelect?: (platform: string) => void;
}) {
  const data = Object.entries(breakdown)
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value);
  return (
    <CategoryBars
      title="Platform distribution"
      data={data}
      colorMap={PLATFORM_COLOR}
      height={200}
      onSelect={onSelect}
    />
  );
}

/* ---------------------------------------------------------------------------
 * Topics — share of conversation
 * ------------------------------------------------------------------------ */

export function TopicShare({
  topics,
  onSelect,
}: {
  topics: {
    id: string;
    name: string;
    percentage: number;
    message_count: number;
    keywords: string[];
    is_dynamic: boolean;
  }[];
  onSelect?: (topicId: string) => void;
}) {
  if (topics.length === 0) {
    return (
      <section className="panel">
        <header className="panel-header">
          <h3 className="panel-title">Conversation topics</h3>
        </header>
        <div className="px-4 py-8 text-center text-xs text-ink-faint">
          Topics appear once the session has enough processed messages to cluster.
        </div>
      </section>
    );
  }

  return (
    <section className="panel">
      <header className="panel-header">
        <h3 className="panel-title">Conversation topics</h3>
        <span className="mono">{topics.length} clusters</span>
      </header>
      <ul className="divide-y divide-hairline/60">
        {topics.map((topic, index) => (
          <li key={topic.id}>
            <button
              type="button"
              onClick={() => onSelect?.(topic.id)}
              disabled={!onSelect}
              className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition hover:bg-surface-raised/70 disabled:cursor-default"
            >
              <span
                aria-hidden
                className="h-2.5 w-2.5 shrink-0 rounded-sm"
                style={{ background: seriesColor(index) }}
              />
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline justify-between gap-3">
                  <span className="truncate text-sm text-ink">{topic.name}</span>
                  <span className="shrink-0 text-sm font-semibold tabular-nums text-ink">
                    {topic.percentage.toFixed(1)}%
                  </span>
                </span>
                <span className="mt-1 flex items-center gap-2">
                  <span className="h-1 flex-1 overflow-hidden rounded-full bg-surface-overlay">
                    <span
                      className="block h-full rounded-full"
                      style={{
                        width: `${Math.min(100, topic.percentage)}%`,
                        background: seriesColor(index),
                      }}
                    />
                  </span>
                  <span className="mono shrink-0">
                    {formatCompact(topic.message_count)}
                  </span>
                </span>
                {topic.keywords.length > 0 ? (
                  <span className="mt-1 block truncate text-2xs text-ink-faint">
                    {topic.keywords.slice(0, 6).join(" · ")}
                    {topic.is_dynamic ? "  — discovered" : ""}
                  </span>
                ) : null}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/* ---------------------------------------------------------------------------
 * Keyword cloud (ranked list, not a word cloud — size-by-frequency is unreadable)
 * ------------------------------------------------------------------------ */

export function KeywordList({
  title,
  items,
  onSelect,
  emptyHint,
}: {
  title: string;
  items: { term: string; count: number }[];
  onSelect?: (term: string) => void;
  emptyHint?: string;
}) {
  const max = items[0]?.count ?? 1;
  return (
    <section className="panel">
      <header className="panel-header">
        <h3 className="panel-title">{title}</h3>
      </header>
      {items.length === 0 ? (
        <div className="px-4 py-8 text-center text-xs text-ink-faint">
          {emptyHint ?? "Nothing trending yet"}
        </div>
      ) : (
        <ul className="max-h-72 space-y-1 overflow-y-auto p-3">
          {items.slice(0, 20).map((item) => (
            <li key={item.term}>
              <button
                type="button"
                disabled={!onSelect}
                onClick={() => onSelect?.(item.term)}
                className="group flex w-full items-center gap-2 rounded px-2 py-1 text-left transition hover:bg-surface-raised disabled:cursor-default"
              >
                <span className="w-16 shrink-0 overflow-hidden rounded-full bg-surface-overlay">
                  <span
                    className="block h-1 rounded-full bg-accent"
                    style={{ width: `${Math.max(6, (item.count / max) * 100)}%` }}
                  />
                </span>
                <span className="min-w-0 flex-1 truncate text-sm text-ink-secondary group-hover:text-ink">
                  {item.term}
                </span>
                <span className="mono shrink-0 tabular-nums">{formatCompact(item.count)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
