"use client";

import { useCallback, useState } from "react";

import {
  EmptyState,
  ErrorNote,
  PageHeader,
  Panel,
  Spinner,
  Toolbar,
} from "@/components/ui";
import { useQuery } from "@/hooks/useApi";
import { formatDateTime } from "@/lib/format";
import { auditService } from "@/services";

const PAGE_SIZE = 100;

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [offset, setOffset] = useState(0);

  const actions = useQuery("audit-actions", auditService.actions);
  const logs = useQuery(
    `audit:${action}:${entityType}:${offset}`,
    useCallback(
      () =>
        auditService.list({
          action: action || undefined,
          entity_type: entityType || undefined,
          limit: PAGE_SIZE,
          offset,
        }),
      [action, entityType, offset],
    ),
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Administration"
        title="Audit logs"
        subtitle="Every login, collection change, credential change, export and summary"
      />

      <Toolbar>
        <div className="w-56">
          <label className="label" htmlFor="audit-action">
            Action
          </label>
          <select
            id="audit-action"
            className="field"
            value={action}
            onChange={(event) => {
              setAction(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All actions</option>
            {(actions.data ?? []).map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
        <div className="w-48">
          <label className="label" htmlFor="audit-entity">
            Entity type
          </label>
          <select
            id="audit-entity"
            className="field"
            value={entityType}
            onChange={(event) => {
              setEntityType(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">All</option>
            {["user", "event", "session", "source", "connection"].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
      </Toolbar>

      {logs.error ? <ErrorNote message={logs.error} /> : null}

      <Panel
        title={`Entries${logs.data ? ` · ${logs.data.total.toLocaleString()}` : ""}`}
        bodyClassName="p-0"
      >
        {logs.loading && !logs.data ? (
          <Spinner />
        ) : !logs.data || logs.data.items.length === 0 ? (
          <EmptyState title="No audit entries match" />
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="table-dense">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Who</th>
                    <th>Action</th>
                    <th>Entity</th>
                    <th>Change</th>
                    <th>IP</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.data.items.map((entry) => (
                    <tr key={entry.id}>
                      <td className="mono whitespace-nowrap">
                        {formatDateTime(entry.timestamp)}
                      </td>
                      <td className="text-ink">{entry.user_email ?? "—"}</td>
                      <td>
                        <span className="chip border-edge bg-surface-raised text-ink-secondary">
                          {entry.action.replace(/_/g, " ")}
                        </span>
                      </td>
                      <td className="mono">
                        {entry.entity_type ?? "—"}
                        {entry.entity_id ? (
                          <div className="text-ink-faint">{entry.entity_id}</div>
                        ) : null}
                      </td>
                      <td className="max-w-md">
                        {entry.previous_value ? (
                          <div className="mono break-words text-state-serious">
                            − {JSON.stringify(entry.previous_value)}
                          </div>
                        ) : null}
                        {entry.new_value ? (
                          <div className="mono break-words text-state-good">
                            + {JSON.stringify(entry.new_value)}
                          </div>
                        ) : null}
                      </td>
                      <td className="mono">{entry.ip_address ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between border-t border-hairline px-4 py-2.5">
              <span className="mono">
                {logs.data.offset + 1}–{logs.data.offset + logs.data.items.length} of{" "}
                {logs.data.total.toLocaleString()}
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
                  disabled={!logs.data.has_more}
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
