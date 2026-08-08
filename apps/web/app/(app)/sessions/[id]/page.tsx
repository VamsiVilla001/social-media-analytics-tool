"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useState, type FormEvent } from "react";

import {
  EmptyState,
  ErrorNote,
  Field,
  Modal,
  PageHeader,
  Panel,
  PlatformTag,
  Spinner,
  StatTile,
  StatusBadge,
  cx,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatCompact, formatDateTime, formatRelative } from "@/lib/format";
import { connectionService, sessionService, sourceService } from "@/services";
import type { Platform, SourceType } from "@tesseract/shared-types";

const SOURCE_TYPE_BY_PLATFORM: Record<string, { value: SourceType; label: string }[]> = {
  YOUTUBE: [
    { value: "LIVE_CHAT", label: "Live chat" },
    { value: "COMMENTS", label: "Video comments" },
  ],
  INSTAGRAM: [
    { value: "COMMENTS", label: "Post comments" },
    { value: "REEL", label: "Reel comments" },
    { value: "LIVE", label: "Live comments" },
  ],
};

export default function SessionDetailPage() {
  const params = useParams<{ id: string }>();
  const sessionId = params.id;
  const { can } = useAuth();
  const [addingSource, setAddingSource] = useState(false);
  const [editing, setEditing] = useState(false);

  const query = useQuery(
    `session:${sessionId}`,
    useCallback(() => sessionService.get(sessionId), [sessionId]),
    { refreshInterval: 10_000 },
  );

  const start = useMutation(sessionService.start);
  const stop = useMutation(sessionService.stop);

  if (query.loading && !query.data) return <Spinner label="Loading session" />;
  if (query.error) return <ErrorNote message={query.error} />;
  const session = query.data;
  if (!session) return null;

  const isLive = session.status === "LIVE";
  const collecting = session.sources.filter((source) => source.is_collecting).length;
  const failing = session.sources.filter((source) =>
    ["ERROR", "AUTH_REQUIRED", "NOT_SUPPORTED"].includes(source.status),
  ).length;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={
          <span className="flex items-center gap-2">
            <Link href="/sessions" className="hover:text-accent">
              Sessions
            </Link>
            <span aria-hidden>/</span>
            {session.event_id ? (
              <Link href={`/events/${session.event_id}`} className="hover:text-accent">
                {session.event_name ?? session.event_code}
              </Link>
            ) : null}
            <span aria-hidden>/</span>
            <span className="font-mono">{session.session_code}</span>
          </span>
        }
        title={session.name}
        subtitle={session.description ?? undefined}
        actions={
          <>
            <StatusBadge status={session.status} />
            {isLive ? (
              <Link href={`/live?session=${session.id}`} className="btn-secondary">
                Live Monitor
              </Link>
            ) : null}
            <Link href={`/sessions/${session.id}/analytics`} className="btn-secondary">
              Analytics
            </Link>
            {can("ANALYST") ? (
              <>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setEditing(true)}
                >
                  Edit
                </button>
                {isLive ? (
                  <button
                    type="button"
                    className="btn-danger"
                    disabled={stop.pending}
                    onClick={async () => {
                      await stop.run(session.id, false);
                      void query.refetch();
                    }}
                  >
                    {stop.pending ? "Stopping…" : "Stop collection"}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={start.pending || session.sources.length === 0}
                    onClick={async () => {
                      await start.run(session.id);
                      void query.refetch();
                    }}
                  >
                    {start.pending ? "Starting…" : "Start collection"}
                  </button>
                )}
              </>
            ) : null}
          </>
        }
      />

      {start.error ? <ErrorNote message={start.error} /> : null}
      {stop.error ? <ErrorNote message={stop.error} /> : null}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile label="Messages" value={session.message_count} />
        <StatTile
          label="Sources collecting"
          value={`${collecting} / ${session.sources.length}`}
          tone={collecting > 0 ? "good" : undefined}
          compact={false}
        />
        <StatTile
          label="Sources failing"
          value={failing}
          tone={failing > 0 ? "critical" : undefined}
          compact={false}
        />
        <StatTile
          label="Started"
          value={formatDateTime(session.start_time)}
          hint={session.end_time ? `Ended ${formatDateTime(session.end_time)}` : undefined}
          compact={false}
        />
      </div>

      <Panel
        title={`Sources · ${session.sources.length}`}
        bodyClassName="p-0"
        actions={
          can("ANALYST") ? (
            <button
              type="button"
              className="btn-secondary px-2 py-1 text-xs"
              onClick={() => setAddingSource(true)}
            >
              Add source
            </button>
          ) : null
        }
      >
        {session.sources.length === 0 ? (
          <EmptyState
            title="No sources attached"
            description="Add a YouTube live chat, a video's comments, or an Instagram post/reel/live before starting collection."
            action={
              can("ANALYST") ? (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => setAddingSource(true)}
                >
                  Add the first source
                </button>
              ) : null
            }
          />
        ) : (
          <ul className="divide-y divide-hairline/60">
            {session.sources.map((source) => (
              <SourceRow
                key={source.id}
                source={source}
                canManage={can("ANALYST")}
                onChanged={() => void query.refetch()}
              />
            ))}
          </ul>
        )}
      </Panel>

      {Object.keys(session.metadata ?? {}).length > 0 ? (
        <Panel title="Session metadata">
          <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
            {Object.entries(session.metadata).map(([key, value]) => {
              const display = Array.isArray(value)
                ? value.join(", ")
                : typeof value === "object" && value !== null
                  ? JSON.stringify(value)
                  : String(value ?? "");
              if (!display) return null;
              return (
                <div key={key} className="flex gap-3 text-sm">
                  <dt className="w-28 shrink-0 text-2xs uppercase tracking-wider text-ink-muted">
                    {key}
                  </dt>
                  <dd className="min-w-0 flex-1 break-words text-ink-secondary">
                    {display}
                  </dd>
                </div>
              );
            })}
          </dl>
        </Panel>
      ) : null}

      <AddSourceModal
        open={addingSource}
        sessionId={session.id}
        onClose={() => setAddingSource(false)}
        onCreated={() => {
          setAddingSource(false);
          void query.refetch();
        }}
      />

      <EditSessionModal
        open={editing}
        session={session}
        onClose={() => setEditing(false)}
        onSaved={() => {
          setEditing(false);
          void query.refetch();
        }}
      />
    </div>
  );
}

function SourceRow({
  source,
  canManage,
  onChanged,
}: {
  source: {
    id: string;
    name: string;
    platform: string;
    source_type: string;
    status: string;
    is_collecting: boolean;
    messages_collected: number;
    last_message_at: string | null;
    last_polled_at: string | null;
    last_error: string | null;
    consecutive_errors: number;
  };
  canManage: boolean;
  onChanged: () => void;
}) {
  const [health, setHealth] = useState<string | null>(null);
  const start = useMutation(sourceService.start);
  const stop = useMutation(sourceService.stop);
  const remove = useMutation(sourceService.remove);
  const check = useMutation(sourceService.health);

  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <PlatformTag platform={source.platform} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm text-ink">{source.name}</span>
            <span className="mono">{source.source_type.replace(/_/g, " ")}</span>
          </div>
          <div className="mono mt-0.5">
            {formatCompact(source.messages_collected)} collected
            {source.last_message_at
              ? ` · last message ${formatRelative(source.last_message_at)}`
              : ""}
            {source.last_polled_at
              ? ` · polled ${formatRelative(source.last_polled_at)}`
              : ""}
          </div>
        </div>

        <StatusBadge status={source.status} />

        {canManage ? (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              className="btn-ghost px-2 py-1 text-xs"
              disabled={check.pending}
              onClick={async () => {
                const result = await check.run(source.id);
                setHealth(result ? result.detail : (check.error ?? "Check failed"));
              }}
            >
              {check.pending ? "Checking…" : "Health"}
            </button>
            {source.is_collecting ? (
              <button
                type="button"
                className="btn-secondary px-2 py-1 text-xs"
                disabled={stop.pending}
                onClick={async () => {
                  await stop.run(source.id);
                  onChanged();
                }}
              >
                Stop
              </button>
            ) : (
              <button
                type="button"
                className="btn-secondary px-2 py-1 text-xs"
                disabled={start.pending}
                onClick={async () => {
                  await start.run(source.id);
                  onChanged();
                }}
              >
                Start
              </button>
            )}
            <button
              type="button"
              className="btn-ghost px-2 py-1 text-xs text-state-critical"
              disabled={remove.pending || source.is_collecting}
              title={
                source.is_collecting ? "Stop the source before removing it" : "Remove"
              }
              onClick={async () => {
                if (!window.confirm(`Remove "${source.name}" from this session?`)) return;
                await remove.run(source.id);
                onChanged();
              }}
            >
              Remove
            </button>
          </div>
        ) : null}
      </div>

      {source.last_error ? (
        <p
          className={cx(
            "mt-2 rounded border px-2 py-1.5 text-2xs",
            "border-state-critical/30 bg-state-critical/5 text-state-critical",
          )}
        >
          {source.last_error}
          {source.consecutive_errors > 1
            ? ` (${source.consecutive_errors} consecutive failures)`
            : ""}
        </p>
      ) : null}

      {health ? (
        <p className="mt-2 rounded border border-edge bg-surface-raised px-2 py-1.5 text-2xs text-ink-secondary">
          {health}
        </p>
      ) : null}

      {start.error ? <ErrorNote message={start.error} /> : null}
      {stop.error ? <ErrorNote message={stop.error} /> : null}
      {remove.error ? <ErrorNote message={remove.error} /> : null}
    </li>
  );
}

function AddSourceModal({
  open,
  sessionId,
  onClose,
  onCreated,
}: {
  open: boolean;
  sessionId: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [platform, setPlatform] = useState<Platform>("YOUTUBE");
  const [sourceType, setSourceType] = useState<SourceType>("LIVE_CHAT");
  const [name, setName] = useState("");
  const [externalId, setExternalId] = useState("");
  const [connectionId, setConnectionId] = useState("");

  const connections = useQuery("connections", connectionService.list, { enabled: open });
  const { run, pending, error } = useMutation(sessionService.addSource);

  const options = SOURCE_TYPE_BY_PLATFORM[platform] ?? [];
  const platformConnections = (connections.data ?? []).filter(
    (connection) => connection.platform === platform && connection.is_active,
  );

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const created = await run(sessionId, {
      session_id: sessionId,
      platform,
      source_type: sourceType,
      external_source_id: externalId.trim(),
      name: name.trim(),
      connection_id: connectionId || null,
    });
    if (created) {
      setName("");
      setExternalId("");
      onCreated();
    }
  }

  return (
    <Modal
      open={open}
      title="Add source"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="add-source"
            className="btn-primary"
            disabled={pending || !name.trim() || !externalId.trim()}
          >
            {pending ? "Adding…" : "Add source"}
          </button>
        </>
      }
    >
      <form id="add-source" onSubmit={onSubmit} className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Platform">
            <select
              className="field"
              value={platform}
              onChange={(event) => {
                const next = event.target.value as Platform;
                setPlatform(next);
                const first = SOURCE_TYPE_BY_PLATFORM[next]?.[0]?.value;
                if (first) setSourceType(first);
                setConnectionId("");
              }}
            >
              <option value="YOUTUBE">YouTube</option>
              <option value="INSTAGRAM">Instagram</option>
            </select>
          </Field>
          <Field label="Source type">
            <select
              className="field"
              value={sourceType}
              onChange={(event) => setSourceType(event.target.value as SourceType)}
            >
              {options.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <Field label="Display name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={
              platform === "YOUTUBE" ? "Main stream — Hindi cast" : "Grand final reel"
            }
            required
          />
        </Field>

        <Field
          label={platform === "YOUTUBE" ? "Video ID or URL" : "Instagram media ID"}
          hint={
            platform === "YOUTUBE"
              ? "A watch/live/youtu.be URL or the bare 11-character ID."
              : "The numeric media ID from the Graph API (not the shortcode)."
          }
        >
          <input
            className="field font-mono"
            value={externalId}
            onChange={(event) => setExternalId(event.target.value)}
            placeholder={
              platform === "YOUTUBE"
                ? "https://www.youtube.com/watch?v=…"
                : "17895695668004550"
            }
            required
          />
        </Field>

        <Field
          label="Connection"
          hint={
            platformConnections.length === 0
              ? "No active connection for this platform — add one on the Connections screen, or the server falls back to its environment credentials."
              : "Credentials used when collecting this source."
          }
        >
          <select
            className="field"
            value={connectionId}
            onChange={(event) => setConnectionId(event.target.value)}
          >
            <option value="">Use server default</option>
            {platformConnections.map((connection) => (
              <option key={connection.id} value={connection.id}>
                {connection.name} ({connection.status})
              </option>
            ))}
          </select>
        </Field>

        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}

function EditSessionModal({
  open,
  session,
  onClose,
  onSaved,
}: {
  open: boolean;
  session: { id: string; name: string; description: string | null };
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(session.name);
  const [description, setDescription] = useState(session.description ?? "");
  const { run, pending, error } = useMutation(sessionService.update);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const saved = await run(session.id, {
      name: name.trim(),
      description: description.trim() || null,
    });
    if (saved) onSaved();
  }

  return (
    <Modal
      open={open}
      title="Edit session"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="edit-session"
            className="btn-primary"
            disabled={pending}
          >
            {pending ? "Saving…" : "Save"}
          </button>
        </>
      }
    >
      <form id="edit-session" onSubmit={onSubmit} className="space-y-4">
        <Field label="Name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
          />
        </Field>
        <Field label="Description">
          <textarea
            className="field min-h-[96px]"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}
