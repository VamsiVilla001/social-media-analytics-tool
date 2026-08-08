/**
 * Contracts shared between the API and the web app.
 *
 * These mirror `apps/api/app/core/enums.py` and the Pydantic response models.
 * Keep the two in step: the enum values below are the wire format.
 */

export const ROLES = ["ADMIN", "ANALYST", "VIEWER"] as const;
export type Role = (typeof ROLES)[number];

export const EVENT_STATUSES = ["DRAFT", "ACTIVE", "COMPLETED", "ARCHIVED"] as const;
export type EventStatus = (typeof EVENT_STATUSES)[number];

export const SESSION_STATUSES = [
  "DRAFT",
  "READY",
  "LIVE",
  "STOPPED",
  "COMPLETED",
  "ERROR",
  "ARCHIVED",
] as const;
export type SessionStatus = (typeof SESSION_STATUSES)[number];

export const PLATFORMS = [
  "YOUTUBE",
  "INSTAGRAM",
  "TWITCH",
  "X",
  "FACEBOOK",
  "DISCORD",
] as const;
export type Platform = (typeof PLATFORMS)[number];

export const SOURCE_TYPES = ["LIVE_CHAT", "COMMENTS", "POST", "REEL", "LIVE"] as const;
export type SourceType = (typeof SOURCE_TYPES)[number];

export const SOURCE_STATUSES = [
  "IDLE",
  "CONNECTING",
  "CONNECTED",
  "DISCONNECTED",
  "RATE_LIMITED",
  "AUTH_REQUIRED",
  "NOT_SUPPORTED",
  "ERROR",
  "COMPLETED",
] as const;
export type SourceStatus = (typeof SOURCE_STATUSES)[number];

export const CONNECTION_STATUSES = [
  "CONNECTED",
  "DISCONNECTED",
  "AUTH_REQUIRED",
  "RATE_LIMITED",
  "ERROR",
  "UNVERIFIED",
] as const;
export type ConnectionStatus = (typeof CONNECTION_STATUSES)[number];

export type MessageType =
  | "CHAT"
  | "COMMENT"
  | "REPLY"
  | "SUPER_CHAT"
  | "MEMBERSHIP"
  | "SYSTEM";

export type Sentiment = "POSITIVE" | "NEUTRAL" | "NEGATIVE";
export type ProcessingStatus = "PENDING" | "PROCESSING" | "PROCESSED" | "FAILED";
export type SummaryType = "LIVE" | "SESSION" | "EVENT";

export interface User {
  id: string;
  name: string;
  email: string;
  role: Role;
  is_active: boolean;
  last_login: string | null;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: User;
}

export interface EventRecord {
  id: string;
  event_code: string;
  name: string;
  game: string | null;
  description: string | null;
  organizer: string | null;
  start_date: string | null;
  end_date: string | null;
  status: EventStatus;
  metadata: Record<string, unknown>;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface EventDetail extends EventRecord {
  stats: {
    session_count: number;
    live_session_count: number;
    message_count: number;
  };
}

export interface SessionRecord {
  id: string;
  event_id: string;
  session_code: string;
  name: string;
  description: string | null;
  start_time: string | null;
  end_time: string | null;
  status: SessionStatus;
  metadata: Record<string, unknown>;
  message_count: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface SourceHealth {
  id: string;
  name: string;
  platform: string;
  source_type: string;
  status: SourceStatus;
  is_collecting: boolean;
  messages_collected: number;
  last_message_at: string | null;
  last_polled_at: string | null;
  last_error: string | null;
  consecutive_errors: number;
}

export interface SessionDetail extends SessionRecord {
  event_code: string | null;
  event_name: string | null;
  sources: SourceHealth[];
}

export interface SourceRecord {
  id: string;
  session_id: string;
  platform: Platform;
  source_type: SourceType;
  external_source_id: string;
  name: string;
  url: string | null;
  status: SourceStatus;
  configuration: Record<string, unknown>;
  connection_id: string | null;
  is_collecting: boolean;
  messages_collected: number;
  last_polled_at: string | null;
  last_message_at: string | null;
  last_error: string | null;
  consecutive_errors: number;
  created_at: string;
  updated_at: string;
}

export interface MessageRecord {
  id: number;
  event_id: string;
  session_id: string;
  source_id: string;
  platform: Platform;
  external_message_id: string;
  author_id: string | null;
  author_name: string | null;
  author_profile_url: string | null;
  message_text: string;
  message_type: MessageType;
  timestamp: string;
  received_at: string;
  language: string | null;
  sentiment: Sentiment | null;
  sentiment_score: number | null;
  topic_id: string | null;
  keywords: string[] | null;
  is_spam: boolean;
  is_duplicate: boolean;
  is_deleted: boolean;
  processing_status: ProcessingStatus;
}

export type AuthProvider = "manual" | "google" | "meta";

export interface PlatformConnectionRecord {
  id: string;
  name: string;
  platform: Platform;
  credential_type: string;
  /** `manual` = a pasted key; `google`/`meta` = a signed-in platform account. */
  auth_provider: AuthProvider;
  secret_hint: string | null;
  configuration: Record<string, unknown>;
  status: ConnectionStatus;
  last_checked_at: string | null;
  last_error: string | null;
  is_active: boolean;
  account_id: string | null;
  account_label: string | null;
  scopes: string[];
  token_expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface OAuthProviderInfo {
  provider: AuthProvider;
  platform: Platform;
  label: string;
  description: string;
  configured: boolean;
  scopes: string[];
  redirect_uri: string;
  setup_url: string;
  setup_hint: string;
}

export interface OAuthStartResponse {
  authorization_url: string;
  state: string;
  expires_at: string;
}

export interface AuditLogRecord {
  id: string;
  user_id: string | null;
  user_email: string | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  previous_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
  ip_address: string | null;
  timestamp: string;
}

export interface Counted {
  count: number;
}

export interface TimelinePoint {
  bucket: string;
  total: number;
  positive: number;
  neutral: number;
  negative: number;
}

export interface TopicRecord {
  id: string;
  topic_key: string;
  name: string;
  category: string | null;
  message_count: number;
  percentage: number;
  keywords: string[];
  is_dynamic: boolean;
}

export interface ActivitySpikeRecord {
  id: string;
  timestamp: string;
  window_start?: string;
  window_end?: string;
  baseline_rate: number;
  peak_rate: number;
  increase_pct: number;
  message_count: number;
  dominant_sentiment: string | null;
  top_keywords: string[];
  sample_message_ids?: number[];
  explanation: string | null;
}

export interface SessionAnalytics {
  session_id: string;
  session_code?: string;
  generated_at: string;
  from_snapshot?: boolean;
  total_messages: number;
  unique_users: number;
  messages_per_minute: number;
  peak_messages_per_minute: number;
  peak_at: string | null;
  duration_minutes?: number;
  average_message_length?: number;
  spam_count: number;
  sentiment: Record<string, number>;
  sentiment_ratio: Record<string, number>;
  platform_breakdown: Record<string, number>;
  language_breakdown: { code: string; label?: string; count: number; percentage?: number }[];
  top_keywords: { term: string; count: number }[];
  trending_teams: { name: string; count: number }[];
  trending_players: { name: string; count: number }[];
  trending_sponsors: { name: string; count: number }[];
  topics: TopicRecord[];
  timeline: TimelinePoint[];
  top_users: {
    author_name: string;
    author_id: string | null;
    messages: number;
    average_sentiment: number;
  }[];
  top_messages: {
    id: number;
    author_name: string | null;
    message_text: string;
    sentiment: string | null;
    sentiment_score: number;
    platform: string;
    timestamp: string;
  }[];
  spikes: ActivitySpikeRecord[];
  sources?: {
    id: string;
    name: string;
    platform: string;
    source_type: string;
    status: SourceStatus;
    messages_collected: number;
    last_message_at: string | null;
    last_error: string | null;
  }[];
}

export interface EventAnalytics {
  event_id: string;
  event_code?: string;
  event_name?: string;
  generated_at: string;
  session_count: number;
  total_messages: number;
  unique_users: number;
  spike_count: number;
  sentiment: Record<string, number>;
  sentiment_ratio: Record<string, number>;
  platform_breakdown: Record<string, number>;
  language_breakdown: { code: string; label?: string; count: number }[];
  top_keywords: { term: string; count: number }[];
  trending_teams: { name: string; count: number }[];
  trending_players: { name: string; count: number }[];
  sessions: {
    id: string;
    session_code: string;
    name: string;
    status: SessionStatus;
    start_time: string | null;
    end_time: string | null;
    total_messages: number;
    unique_users: number;
    messages_per_minute: number;
    peak_messages_per_minute: number;
    sentiment: Record<string, number>;
  }[];
}

export interface SummaryRecord {
  id: string;
  event_id: string | null;
  session_id: string | null;
  summary_type: SummaryType;
  content: Record<string, unknown>;
  metadata: Record<string, unknown>;
  model: string | null;
  generated_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface DashboardOverview {
  generated_at: string;
  active_events: number;
  total_events_with_sessions: number;
  live_sessions: number;
  live_sources: number;
  messages_today: number;
  messages_per_minute: number;
  sentiment: Record<string, number>;
  trending_topics: { term: string; count: number }[];
  recent_sessions: {
    id: string;
    session_code: string;
    name: string;
    status: SessionStatus;
    message_count: number;
    event_id: string;
    updated_at: string;
  }[];
  connection_problems: {
    source_id: string;
    session_id: string;
    name: string;
    platform: string;
    status: SourceStatus;
    last_error: string | null;
    last_error_at: string | null;
  }[];
}

export interface SystemStatusFrame {
  type: "system_status";
  live_sessions: number;
  collecting_sources: number;
  sources_by_status: Record<string, number>;
  sources_in_error: number;
  processing_backlog: number;
  processing_failed: number;
}

export interface LiveMessageFrame {
  type: "messages";
  session_id: string;
  source_id: string;
  platform: Platform;
  count: number;
  messages: {
    external_message_id: string;
    author_name: string | null;
    author_id: string | null;
    message_text: string;
    message_type: MessageType;
    timestamp: string;
    platform: Platform;
    source_id: string;
    source_name: string;
  }[];
}

export interface LiveAnalyticsFrame {
  type: "analytics";
  session_id: string;
  total_messages: number;
  unique_users: number;
  messages_per_minute: number;
  peak_messages_per_minute: number;
  sentiment: Record<string, number>;
  sentiment_ratio: Record<string, number>;
  platform_breakdown: Record<string, number>;
  top_keywords: { term: string; count: number }[];
  sources: SessionAnalytics["sources"];
  spikes: ActivitySpikeRecord[];
  generated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface SearchResponse {
  items: (MessageRecord & { score: number | null })[];
  total: number;
  limit: number;
  offset: number;
  mode: "filter" | "text" | "exact" | "semantic";
  semantic_available: boolean;
  has_more: boolean;
}
