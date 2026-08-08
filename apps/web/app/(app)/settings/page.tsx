"use client";

import { useState, type FormEvent } from "react";

import {
  ErrorNote,
  Field,
  PageHeader,
  Panel,
  Spinner,
  StatusBadge,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatDateTime } from "@/lib/format";
import { authService, exportService, systemService } from "@/services";

export default function SettingsPage() {
  const { user, signOut } = useAuth();
  const capabilities = useQuery("capabilities", systemService.capabilities);
  const aiStatus = useQuery("ai-status", systemService.aiStatus);
  const formats = useQuery("export-formats", exportService.formats);

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Administration"
        title="Settings"
        subtitle="Your account and this deployment's runtime capabilities"
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Account">
          {user ? (
            <dl className="space-y-2 text-sm">
              <Row label="Name" value={user.name} />
              <Row label="Email" value={user.email} />
              <Row label="Role" value={<StatusBadge status={user.role} />} />
              <Row label="Last login" value={formatDateTime(user.last_login)} />
              <Row label="Member since" value={formatDateTime(user.created_at)} />
            </dl>
          ) : null}
        </Panel>

        <ChangePasswordPanel onChanged={() => void signOut()} />

        <Panel title="Runtime capabilities">
          {capabilities.loading && !capabilities.data ? (
            <Spinner />
          ) : capabilities.error ? (
            <ErrorNote message={capabilities.error} />
          ) : capabilities.data ? (
            <dl className="space-y-2 text-sm">
              <Row label="Version" value={capabilities.data.version} />
              <Row label="Environment" value={capabilities.data.environment} />
              <Row
                label="Semantic search"
                value={
                  <StatusBadge
                    status={capabilities.data.semantic_search ? "CONNECTED" : "DISCONNECTED"}
                  />
                }
              />
              <Row
                label="pgvector"
                value={capabilities.data.pgvector ? "installed" : "not installed"}
              />
              <Row
                label="Embedding dimensions"
                value={String(capabilities.data.embedding_dim)}
              />
              <Row
                label="AI summaries"
                value={
                  <StatusBadge
                    status={capabilities.data.ai_summaries ? "CONNECTED" : "DISCONNECTED"}
                  />
                }
              />
            </dl>
          ) : null}
          {!capabilities.data?.pgvector ? (
            <p className="mt-3 rounded border border-edge bg-surface-raised px-3 py-2 text-2xs leading-relaxed text-ink-muted">
              Semantic search is off because the <code className="font-mono">vector</code>{" "}
              extension is not installed. Full-text search is unaffected. Install pgvector
              and re-run the migration to enable it — no application changes are needed.
            </p>
          ) : null}
        </Panel>

        <Panel title="AI and exports">
          <dl className="space-y-2 text-sm">
            <Row
              label="Summariser"
              value={
                aiStatus.data?.enabled
                  ? `${aiStatus.data.model} · effort ${aiStatus.data.effort}`
                  : "Deterministic (no API key configured)"
              }
            />
            <Row
              label="Fallback"
              value={aiStatus.data?.fallback ?? "deterministic analytics summary"}
            />
            <Row
              label="Export formats"
              value={(formats.data?.formats ?? []).join(", ").toUpperCase() || "—"}
            />
            <Row
              label="Planned formats"
              value={(formats.data?.planned ?? []).join(", ").toUpperCase() || "—"}
            />
            <Row
              label="Max export rows"
              value={formats.data ? formats.data.max_rows.toLocaleString() : "—"}
            />
          </dl>
          <p className="mt-3 text-2xs leading-relaxed text-ink-muted">
            Collection cadence, analytics batch sizes, spike thresholds and credentials are
            server-side configuration. Change them in the deployment&rsquo;s environment
            file — they are deliberately not editable from the browser.
          </p>
        </Panel>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline gap-3">
      <dt className="w-40 shrink-0 text-2xs uppercase tracking-wider text-ink-muted">
        {label}
      </dt>
      <dd className="min-w-0 flex-1 break-words text-ink-secondary">{value}</dd>
    </div>
  );
}

function ChangePasswordPanel({ onChanged }: { onChanged: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const { run, pending, error } = useMutation(authService.changePassword);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setLocalError(null);
    if (next !== confirm) {
      setLocalError("The new passwords do not match.");
      return;
    }
    if (next.length < 12) {
      setLocalError("Use at least 12 characters.");
      return;
    }
    const result = await run(current, next);
    if (result !== null) onChanged();
  }

  return (
    <Panel title="Change password">
      <form onSubmit={onSubmit} className="space-y-4">
        <Field label="Current password">
          <input
            type="password"
            className="field"
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
            autoComplete="current-password"
            required
          />
        </Field>
        <Field label="New password" hint="At least 12 characters.">
          <input
            type="password"
            className="field"
            value={next}
            onChange={(event) => setNext(event.target.value)}
            autoComplete="new-password"
            required
          />
        </Field>
        <Field label="Confirm new password">
          <input
            type="password"
            className="field"
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
            autoComplete="new-password"
            required
          />
        </Field>
        {localError ? <ErrorNote message={localError} /> : null}
        {error ? <ErrorNote message={error} /> : null}
        <p className="text-2xs text-ink-muted">
          Changing your password signs out every active session, including this one.
        </p>
        <button type="submit" className="btn-primary" disabled={pending}>
          {pending ? "Updating…" : "Update password"}
        </button>
      </form>
    </Panel>
  );
}
