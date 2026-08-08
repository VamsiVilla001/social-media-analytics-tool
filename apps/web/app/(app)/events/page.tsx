"use client";

import Link from "next/link";
import { useCallback, useState, type FormEvent } from "react";

import {
  EmptyState,
  ErrorNote,
  Field,
  Modal,
  PageHeader,
  Panel,
  Spinner,
  StatusBadge,
  Toolbar,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatDate } from "@/lib/format";
import { eventService } from "@/services";
import { EVENT_STATUSES, type EventStatus } from "@tesseract/shared-types";

export default function EventsPage() {
  const { can } = useAuth();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<EventStatus | "">("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [creating, setCreating] = useState(false);

  const fetcher = useCallback(
    () =>
      eventService.list({
        q: search || undefined,
        status: status || undefined,
        include_archived: includeArchived,
        limit: 100,
      }),
    [search, status, includeArchived],
  );

  const { data, error, loading, refetch } = useQuery(
    `events:${search}:${status}:${includeArchived}`,
    fetcher,
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Collection"
        title="Events"
        subtitle="Tournaments, campaigns and broadcast programmes"
        actions={
          can("ANALYST") ? (
            <button
              type="button"
              className="btn-primary"
              onClick={() => setCreating(true)}
            >
              New event
            </button>
          ) : null
        }
      />

      <Toolbar>
        <div className="min-w-[16rem] flex-1">
          <label className="label" htmlFor="event-search">
            Search
          </label>
          <input
            id="event-search"
            className="field"
            placeholder="Name or code…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <div className="w-44">
          <label className="label" htmlFor="event-status">
            Status
          </label>
          <select
            id="event-status"
            className="field"
            value={status}
            onChange={(event) => setStatus(event.target.value as EventStatus | "")}
          >
            <option value="">All</option>
            {EVENT_STATUSES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
        <label className="flex items-center gap-2 pb-2 text-xs text-ink-secondary">
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(event) => setIncludeArchived(event.target.checked)}
            className="h-3.5 w-3.5 rounded border-edge bg-surface-raised"
          />
          Include archived
        </label>
      </Toolbar>

      {error ? <ErrorNote message={error} /> : null}

      <Panel title={`Events${data ? ` · ${data.total}` : ""}`} bodyClassName="p-0">
        {loading && !data ? (
          <Spinner />
        ) : !data || data.items.length === 0 ? (
          <EmptyState
            title="No events match"
            description="Events group sessions. Create one for each tournament, broadcast programme or campaign."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Code</th>
                  <th>Game</th>
                  <th>Status</th>
                  <th>Dates</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.items.map((event) => (
                  <tr key={event.id}>
                    <td className="text-ink">
                      <Link href={`/events/${event.id}`} className="hover:text-accent">
                        {event.name}
                      </Link>
                      {event.organizer ? (
                        <div className="text-2xs text-ink-faint">{event.organizer}</div>
                      ) : null}
                    </td>
                    <td className="mono">{event.event_code}</td>
                    <td>{event.game ?? "—"}</td>
                    <td>
                      <StatusBadge status={event.status} />
                    </td>
                    <td className="mono">
                      {event.start_date ? formatDate(event.start_date) : "—"}
                      {event.end_date ? ` → ${formatDate(event.end_date)}` : ""}
                    </td>
                    <td className="text-right">
                      <Link
                        href={`/events/${event.id}`}
                        className="text-2xs text-accent hover:underline"
                      >
                        Open
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <CreateEventModal
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={() => {
          setCreating(false);
          void refetch();
        }}
      />
    </div>
  );
}

function CreateEventModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [game, setGame] = useState("");
  const [organizer, setOrganizer] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");

  const { run, pending, error } = useMutation(eventService.create);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const created = await run({
      name: name.trim(),
      event_code: code.trim() || undefined,
      game: game.trim() || null,
      organizer: organizer.trim() || null,
      start_date: startDate ? new Date(startDate).toISOString() : null,
      end_date: endDate ? new Date(endDate).toISOString() : null,
    } as never);
    if (created) {
      setName("");
      setCode("");
      setGame("");
      setOrganizer("");
      setStartDate("");
      setEndDate("");
      onCreated();
    }
  }

  return (
    <Modal
      open={open}
      title="New event"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="create-event"
            className="btn-primary"
            disabled={pending || name.trim().length < 2}
          >
            {pending ? "Creating…" : "Create event"}
          </button>
        </>
      }
    >
      <form id="create-event" onSubmit={onSubmit} className="space-y-4">
        <Field label="Name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="BGIS 2026"
            required
          />
        </Field>
        <Field
          label="Event code"
          hint="Leave blank to derive it from the name (BGIS 2026 → BGIS_2026)."
        >
          <input
            className="field font-mono"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            placeholder="BGIS_2026"
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Game">
            <input
              className="field"
              value={game}
              onChange={(event) => setGame(event.target.value)}
              placeholder="BGMI"
            />
          </Field>
          <Field label="Organiser">
            <input
              className="field"
              value={organizer}
              onChange={(event) => setOrganizer(event.target.value)}
              placeholder="Krafton"
            />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Start date">
            <input
              type="date"
              className="field"
              value={startDate}
              onChange={(event) => setStartDate(event.target.value)}
            />
          </Field>
          <Field label="End date">
            <input
              type="date"
              className="field"
              value={endDate}
              onChange={(event) => setEndDate(event.target.value)}
            />
          </Field>
        </div>
        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}
