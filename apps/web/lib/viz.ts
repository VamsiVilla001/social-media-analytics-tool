/**
 * Chart colour roles.
 *
 * Categorical slots are assigned in fixed order and never cycled — a 9th series
 * folds into "Other" rather than inventing a hue. The palette was validated
 * against the chart surface (#0F131A) for lightness band, chroma floor,
 * adjacent-pair CVD separation, normal-vision separation and contrast.
 *
 * Slots 5↔6 land in the CVD warn band, so every multi-series chart in this app
 * ships a legend and direct labels: identity is never carried by colour alone.
 *
 * Sentiment is a *diverging* scale, not categorical: blue ↔ neutral grey ↔ red.
 * Green/red was rejected — it collapses to ΔE 2.7 under deuteranopia.
 */

export const SERIES = [
  "#0284C7",
  "#EA580C",
  "#0D9488",
  "#A16207",
  "#DB2777",
  "#16A34A",
  "#8B5CF6",
  "#E11D48",
] as const;

export const OTHER_SERIES = "#475569";

export function seriesColor(index: number): string {
  return SERIES[index] ?? OTHER_SERIES;
}

export const SENTIMENT_COLOR: Record<string, string> = {
  POSITIVE: "#0284C7",
  NEUTRAL: "#64748B",
  NEGATIVE: "#E11D48",
};

export const SENTIMENT_ORDER = ["POSITIVE", "NEUTRAL", "NEGATIVE"] as const;

/** Platforms keep a stable colour wherever they appear. */
export const PLATFORM_COLOR: Record<string, string> = {
  YOUTUBE: "#E11D48",
  INSTAGRAM: "#DB2777",
  TWITCH: "#8B5CF6",
  X: "#0D9488",
  FACEBOOK: "#0284C7",
  DISCORD: "#A16207",
};

export const CHART = {
  surface: "#18202B",
  grid: "#2B3644",
  axis: "#3D4A5C",
  textMuted: "#8D9BAE",
  textSecondary: "#B8C4D4",
} as const;

export const AXIS_PROPS = {
  stroke: CHART.axis,
  tick: { fill: CHART.textMuted, fontSize: 11 },
  tickLine: false,
  axisLine: { stroke: CHART.axis },
} as const;

export const TOOLTIP_STYLE = {
  contentStyle: {
    background: "#212B38",
    border: "1px solid #3D4A5C",
    borderRadius: 8,
    fontSize: 12,
    boxShadow: "0 16px 48px -16px rgba(0,0,0,0.85)",
    padding: "8px 10px",
  },
  labelStyle: { color: "#B8C4D4", marginBottom: 4, fontSize: 11 },
  itemStyle: { color: "#F3F7FC", padding: 0 },
  cursor: { fill: "rgba(255,255,255,0.06)" },
} as const;

/** Collapses a long tail into "Other" so colour assignment never runs out. */
export function topNWithOther<T extends { name: string; value: number }>(
  items: T[],
  limit = 7,
): { name: string; value: number }[] {
  if (items.length <= limit) return items;
  const head = items.slice(0, limit);
  const tail = items.slice(limit).reduce((sum, item) => sum + item.value, 0);
  return tail > 0 ? [...head, { name: "Other", value: tail }] : head;
}
