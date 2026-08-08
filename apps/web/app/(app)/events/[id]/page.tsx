"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useState, type FormEvent } from "react";

import {
  EmptyState,
  ErrorNote,
  Field,
  Modal,
  PageHeader,
  Panel,
  Spinner,
  StatTile,
  StatusBadge,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatCompact, formatDate, formatDateTime } from "@/lib/format";
import { eventService, sessionService } from "@/services";

export default function EventDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const eventId = params.id;
  const { can } = useAuth();
  const [creatingSession, setCreatingSession] = useState(false);

  const eventQuery = useQuery(`event:${eventId}`, () => eventService.get(eventId));
  const sessionsQuery = useQuery(
    `event-sessions:${eventId}`,
    useCallback(() => eventService.sessions(eventId), [eventId]),
  );
  const archive = useMutation(eventService.archive);

  if (eventQuery.loading && !eventQuery.data) return <Spinner label="Loading event" />;
  if (eventQuery.error) return <ErrorNote message={eventQuery.error} />;
  const event = eventQuery.data;
  if (!event) return null;

  const sessions = sessionsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={
          <span className="flex items-center gap-2">
            <Link href="/events" className="hover:text-accent">
              Events
            </Link>
            <span aria-hidden>/</span>
            <span className="font-mono">{event.event_code}</span>
          </span>
        }
        title={event.name}
        subtitle={[event.game, event.organizer].filter(Boolean).join(" · ") || undefined}
        actions={
          <>
            <StatusBadge status={event.status} />
            <Link href={`/analytics?event=${event.id}`} className="btn-secondary">
              Event analytics
            </Link>
            {can("ANALYST") ? (
              <>
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => setCreatingSession(true)}
                >
                  New session
                </button>
                {event.status !== "ARCHIVED" ? (
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={archive.pending}
                    onClick={async () => {
                      const result = await archive.run(event.id);
                      if (result) void eventQuery.refetch();
                    }}
                  >
                    Archive
                  </button>
                ) : null}
              </>
            ) : null}
          </>
        }
      />

      {archive.error ? <ErrorNote message={archive.error} /> : null}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile label="Sessions" value={event.stats.session_count} compact={false} />
        <StatTile
          label="Live now"
          value={event.stats.live_session_count}
          tone={event.stats.live_session_count > 0 ? "live" : undefined}
          compact={false}
        />
        <StatTile label="Messages" value={event.stats.message_count} />
        <StatTile
          label="Window"
          value={
            event.start_date
              ? `${formatDate(event.start_date)}${event.end_date ? ` → ${formatDate(event.end_date)}` : ""}`
              : "Not scheduled"
          }
          compact={false}
        />
      </div>

      {event.description ? (
        <Panel title="Description">
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-secondary">
            {event.description}
          </p>
        </Panel>
      ) : null}

      <Panel title={`Sessions · ${sessions.length}`} bodyClassName="p-0">
        {sessionsQuery.loading && sessions.length === 0 ? (
          <Spinner />
        ) : sessions.length === 0 ? (
          <EmptyState
            title="No sessions yet"
            description="A session is one day, match or broadcast window. Add sources to it, then start collection."
            action={
              can("ANALYST") ? (
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => setCreatingSession(true)}
                >
                  Create the first session
                </button>
              ) : null
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>Session</th>
                  <th>Code</th>
                  <th>Status</th>
                  <th className="text-right">Messages</th>
                  <th>Start</th>
                  <th>End</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sessions.map((session) => (
                  <tr key={session.id}>
                    <td className="text-ink">
                      <Link
                        href={`/sessions/${session.id}`}
                        className="hover:text-accent"
                      >
                        {session.name}
                      </Link>
                    </td>
                    <td className="mono">{session.session_code}</td>
                    <td>
                      <StatusBadge status={session.status} />
                    </td>
                    <td className="text-right tabular-nums text-ink">
                      {formatCompact(session.message_count)}
                    </td>
                    <td className="mono">{formatDateTime(session.start_time)}</td>
                    <td className="mono">{formatDateTime(session.end_time)}</td>
                    <td className="whitespace-nowrap text-right">
                      <Link
                        href={`/sessions/${session.id}/analytics`}
                        className="text-2xs text-accent hover:underline"
                      >
                        Analytics
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <CreateSessionModal
        open={creatingSession}
        eventId={event.id}
        eventCode={event.event_code}
        onClose={() => setCreatingSession(false)}
        onCreated={(sessionId) => {
          setCreatingSession(false);
          router.push(`/sessions/${sessionId}`);
        }}
      />
    </div>
  );
}

function CreateSessionModal({
  open,
  eventId,
  eventCode,
  onClose,
  onCreated,
}: {
  open: boolean;
  eventId: string;
  eventCode: string;
  onClose: () => void;
  onCreated: (sessionId: string) => void;
}) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [startTime, setStartTime] = useState("");
  const [teams, setTeams] = useState("");
  const [players, setPlayers] = useState("");

  const { run, pending, error } = useMutation(sessionService.create);

  const derived =
    code.trim() ||
    (name.trim()
      ? `${eventCode}_${name.trim().toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "")}`
      : "");

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const created = await run({
      event_id: eventId,
      name: name.trim(),
      session_code: code.trim() || undefined,
      description: description.trim() || undefined,
      start_time: startTime ? new Date(startTime).toISOString() : null,
      metadata: {
        teams: teams
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
        players: players
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
      },
    });
    if (created) onCreated(created.id);
  }

  return (
    <Modal
      open={open}
      title="New session"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="create-session"
            className="btn-primary"
            disabled={pending || name.trim().length < 2}
          >
            {pending ? "Creating…" : "Create session"}
          </button>
        </>
      }
    >
      <form id="create-session" onSubmit={onSubmit} className="space-y-4">
        <Field label="Name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Grand Final D1"
            required
          />
        </Field>
        <Field
          label="Session code"
          hint={derived ? `Will be created as ${derived}` : "Derived from the name"}
        >
          <input
            className="field font-mono"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            placeholder={`${eventCode}_GRAND_FINAL_D1`}
          />
        </Field>
        <Field label="Scheduled start">
          <input
            type="datetime-local"
            className="field"
            value={startTime}
            onChange={(event) => setStartTime(event.target.value)}
          />
        </Field>
        <Field label="Description">
          <textarea
            className="field min-h-[72px]"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Day 1 of the grand finals, 12 matches"
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Teams" hint="Comma separated — improves entity detection">
            <input
              className="field"
              value={teams}
              onChange={(event) => setTeams(event.target.value)}
              placeholder="Team Soul, GodLike, Orangutan"
            />
          </Field>
          <Field label="Players" hint="Comma separated">
            <input
              className="field"
              value={players}
              onChange={(event) => setPlayers(event.target.value)}
              placeholder="Jonathan, Scout, Mavi"
            />
          </Field>
        </div>
        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}
