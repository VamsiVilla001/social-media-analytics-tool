/** Typed endpoint wrappers. Components never build URLs by hand. */

import { api, downloadFile } from "@/lib/api";
import type {
  AuditLogRecord,
  DashboardOverview,
  EventAnalytics,
  EventDetail,
  EventRecord,
  MessageRecord,
  OAuthProviderInfo,
  OAuthStartResponse,
  Page,
  PlatformConnectionRecord,
  Platform,
  SearchResponse,
  SessionAnalytics,
  SessionDetail,
  SessionRecord,
  SourceHealth,
  SourceRecord,
  SummaryRecord,
  TokenResponse,
  User,
} from "@tesseract/shared-types";

export const authService = {
  login: (email: string, password: string) =>
    api.post<TokenResponse>("/api/auth/login", { email, password }),
  logout: () => api.post<void>("/api/auth/logout"),
  me: () => api.get<User>("/api/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    api.post<void>("/api/auth/password", { current_password, new_password }),
};

export const systemService = {
  capabilities: () =>
    api.get<{
      version: string;
      environment: string;
      pgvector: boolean;
      semantic_search: boolean;
      ai_summaries: boolean;
      embedding_dim: number;
    }>("/api/system/capabilities"),
  dashboard: () => api.get<DashboardOverview>("/api/dashboard"),
  aiStatus: () =>
    api.get<{ enabled: boolean; model: string | null; effort: string; fallback: string }>(
      "/api/ai/status",
    ),
  searchCapabilities: () =>
    api.get<{ text: boolean; exact: boolean; semantic: boolean; notes: string }>(
      "/api/search/capabilities",
    ),
};

export const eventService = {
  list: (params?: Record<string, string | number | boolean | undefined>) =>
    api.get<Page<EventRecord>>("/api/events", params),
  get: (id: string) => api.get<EventDetail>(`/api/events/${id}`),
  create: (body: Partial<EventRecord> & { name: string }) =>
    api.post<EventRecord>("/api/events", body),
  update: (id: string, body: Record<string, unknown>) =>
    api.patch<EventRecord>(`/api/events/${id}`, body),
  archive: (id: string) => api.post<EventRecord>(`/api/events/${id}/archive`),
  sessions: (id: string, includeArchived = false) =>
    api.get<SessionRecord[]>(`/api/events/${id}/sessions`, {
      include_archived: includeArchived,
    }),
  analytics: (id: string) => api.get<EventAnalytics>(`/api/events/${id}/analytics`),
  summary: (id: string) => api.get<SummaryRecord>(`/api/events/${id}/summary`),
  generateSummary: (id: string) =>
    api.post<SummaryRecord>(`/api/events/${id}/summary`),
};

export const sessionService = {
  list: (params?: Record<string, string | number | boolean | undefined>) =>
    api.get<Page<SessionRecord>>("/api/sessions", params),
  get: (id: string) => api.get<SessionDetail>(`/api/sessions/${id}`),
  create: (body: {
    event_id: string;
    name: string;
    session_code?: string;
    description?: string;
    start_time?: string | null;
    metadata?: Record<string, unknown>;
  }) => api.post<SessionDetail>("/api/sessions", body),
  update: (id: string, body: Record<string, unknown>) =>
    api.patch<SessionDetail>(`/api/sessions/${id}`, body),
  start: (id: string) =>
    api.post<{
      session: SessionRecord;
      started_sources: string[];
      skipped_sources: { id: string; reason: string }[];
    }>(`/api/sessions/${id}/start`),
  stop: (id: string, complete = false) =>
    api.post<SessionDetail>(`/api/sessions/${id}/stop`, undefined, { complete }),
  archive: (id: string) => api.post<SessionRecord>(`/api/sessions/${id}/archive`),
  sources: (id: string) => api.get<SourceHealth[]>(`/api/sessions/${id}/sources`),
  addSource: (
    id: string,
    body: {
      session_id: string;
      platform: Platform;
      source_type: string;
      external_source_id: string;
      name: string;
      url?: string | null;
      connection_id?: string | null;
      configuration?: Record<string, unknown>;
    },
  ) => api.post<SourceRecord>(`/api/sessions/${id}/sources`, body),
  analytics: (id: string, refresh = false) =>
    api.get<SessionAnalytics>(`/api/sessions/${id}/analytics`, { refresh }),
  spikes: (id: string) =>
    api.get<SessionAnalytics["spikes"]>(`/api/sessions/${id}/spikes`),
  summary: (id: string) => api.get<SummaryRecord>(`/api/sessions/${id}/summary`),
  generateSummary: (id: string, live = false) =>
    api.post<SummaryRecord>(`/api/sessions/${id}/summary`, undefined, { live }),
};

export const sourceService = {
  get: (id: string) => api.get<SourceRecord>(`/api/sources/${id}`),
  update: (id: string, body: Record<string, unknown>) =>
    api.patch<SourceRecord>(`/api/sources/${id}`, body),
  remove: (id: string) => api.delete<void>(`/api/sources/${id}`),
  start: (id: string) => api.post<SourceRecord>(`/api/sources/${id}/start`),
  stop: (id: string) => api.post<SourceRecord>(`/api/sources/${id}/stop`),
  health: (id: string) =>
    api.get<{
      source_id: string;
      healthy: boolean;
      status: string;
      detail: string;
      checked_at: string;
      metadata: Record<string, unknown>;
    }>(`/api/sources/${id}/health`),
};

export const connectionService = {
  list: () => api.get<PlatformConnectionRecord[]>("/api/connections"),
  oauthProviders: () =>
    api.get<OAuthProviderInfo[]>("/api/connections/oauth/providers"),
  /** Returns the URL to send the operator to; the browser leaves the app from here. */
  startOAuth: (platform: Platform, body: { name?: string; return_path?: string }) =>
    api.post<OAuthStartResponse>(
      `/api/connections/oauth/${platform}/start`,
      body,
    ),
  refreshToken: (id: string) =>
    api.post<{ status: string; detail: string; token_expires_at: string | null }>(
      `/api/connections/oauth/${id}/refresh`,
    ),
  platforms: () =>
    api.get<
      {
        platform: Platform;
        implemented: boolean;
        credential_type: string | null;
        source_types: string[];
      }[]
    >("/api/connections/platforms"),
  create: (body: {
    name: string;
    platform: Platform;
    secret: string;
    configuration?: Record<string, unknown>;
  }) => api.post<PlatformConnectionRecord>("/api/connections", body),
  update: (id: string, body: Record<string, unknown>) =>
    api.patch<PlatformConnectionRecord>(`/api/connections/${id}`, body),
  test: (id: string) =>
    api.post<{
      status: string;
      detail: string;
      checked_at: string;
      metadata: Record<string, unknown>;
    }>(`/api/connections/${id}/test`),
  remove: (id: string) => api.delete<void>(`/api/connections/${id}`),
};

export const messageService = {
  feed: (params: Record<string, string | number | boolean | undefined>) =>
    api.get<{ items: MessageRecord[]; next_before_id: number | null; has_more: boolean }>(
      "/api/messages",
      params,
    ),
  get: (id: number) => api.get<MessageRecord>(`/api/messages/${id}`),
  search: (params: Record<string, string | number | boolean | undefined>) =>
    api.get<SearchResponse>("/api/messages/search", params),
};

export const userService = {
  list: (params?: Record<string, string | number | boolean | undefined>) =>
    api.get<Page<User>>("/api/users", params),
  create: (body: { name: string; email: string; role: string; password?: string }) =>
    api.post<{ user: User; generated_password: string | null }>("/api/users", body),
  update: (id: string, body: Record<string, unknown>) =>
    api.patch<User>(`/api/users/${id}`, body),
  resetPassword: (id: string) =>
    api.post<{ user: User; generated_password: string | null }>(
      `/api/users/${id}/reset-password`,
    ),
};

export const auditService = {
  list: (params?: Record<string, string | number | boolean | undefined>) =>
    api.get<Page<AuditLogRecord>>("/api/audit", params),
  actions: () => api.get<string[]>("/api/audit/actions"),
};

export const summaryService = {
  list: (params?: Record<string, string | number | boolean | undefined>) =>
    api.get<SummaryRecord[]>("/api/summaries", params),
};

export const exportService = {
  formats: () =>
    api.get<{ formats: string[]; planned: string[]; max_rows: number }>(
      "/api/exports/formats",
    ),
  messages: (params: Record<string, string | number | boolean | undefined>) =>
    downloadFile("/api/exports/messages", params, "messages"),
  analytics: (params: Record<string, string | number | boolean | undefined>) =>
    downloadFile("/api/exports/analytics", params, "analytics"),
};
