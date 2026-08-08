"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import {
  EmptyState,
  ErrorNote,
  Field,
  Modal,
  PageHeader,
  Panel,
  PlatformTag,
  Spinner,
  StatusBadge,
  cx,
} from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { PlatformLogin } from "@/features/connections/PlatformLogin";
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatDateTime } from "@/lib/format";
import { connectionService } from "@/services";
import type { Platform } from "@tesseract/shared-types";

type Tab = "login" | "keys";

export default function ConnectionsPage() {
  return (
    <Suspense fallback={<Spinner label="Loading connections" />}>
      <Connections />
    </Suspense>
  );
}

function Connections() {
  const params = useSearchParams();
  const { can } = useAuth();
  const [tab, setTab] = useState<Tab>("login");
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState<
    { kind: "success" | "error"; message: string } | null
  >(null);

  const connections = useQuery("connections", connectionService.list);
  const providers = useQuery("oauth-providers", connectionService.oauthProviders);
  const platforms = useQuery("platform-capabilities", connectionService.platforms);
  const test = useMutation(connectionService.test);
  const remove = useMutation(connectionService.remove);

  // The OAuth callback bounces the browser back here with the outcome.
  useEffect(() => {
    const outcome = params.get("oauth");
    if (!outcome) return;
    if (outcome === "success") {
      const account = params.get("account");
      setNotice({
        kind: "success",
        message: account
          ? `Connected ${account}. It is ready to use on a source.`
          : "Platform account connected.",
      });
      void connections.refetch();
    } else {
      setNotice({
        kind: "error",
        message: params.get("message") ?? "Platform sign-in did not complete.",
      });
    }
    // Drop the query string so a refresh does not replay the banner.
    window.history.replaceState({}, "", "/connections");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  const manualConnections = (connections.data ?? []).filter(
    (connection) => connection.auth_provider === "manual",
  );

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Platforms"
        title="Connections"
        subtitle="Sign in to YouTube and Instagram, or store an API key. Secrets are encrypted at rest and never returned by the API."
        actions={
          tab === "keys" && can("ADMIN") ? (
            <button type="button" className="btn-primary" onClick={() => setCreating(true)}>
              Add API key
            </button>
          ) : null
        }
      />

      {notice ? (
        <div
          role="status"
          className={cx(
            "flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm",
            notice.kind === "success"
              ? "border-state-good/40 bg-state-good/10 text-state-good"
              : "border-state-critical/40 bg-state-critical/10 text-state-critical",
          )}
        >
          <span>{notice.message}</span>
          <button
            type="button"
            className="shrink-0 text-2xs uppercase tracking-wider opacity-70 hover:opacity-100"
            onClick={() => setNotice(null)}
          >
            Dismiss
          </button>
        </div>
      ) : null}

      <div
        role="tablist"
        aria-label="Connection method"
        className="flex gap-1 border-b border-hairline"
      >
        {(
          [
            ["login", "Platform login"],
            ["keys", "API keys"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            role="tab"
            aria-selected={tab === value}
            type="button"
            onClick={() => setTab(value)}
            className={cx(
              "-mb-px border-b-2 px-3 py-2 text-sm transition",
              tab === value
                ? "border-accent font-medium text-accent"
                : "border-transparent text-ink-secondary hover:text-ink",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {connections.error ? <ErrorNote message={connections.error} /> : null}
      {providers.error ? <ErrorNote message={providers.error} /> : null}

      {tab === "login" ? (
        <PlatformLogin
          providers={providers.data ?? []}
          connections={connections.data ?? []}
          loading={providers.loading}
          canManage={can("ADMIN")}
          onChanged={() => void connections.refetch()}
        />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(platforms.data ?? []).map((platform) => (
              <div
                key={platform.platform}
                className="panel flex items-start gap-3 px-4 py-3"
              >
                <PlatformTag platform={platform.platform} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm text-ink">{platform.platform}</span>
                    {platform.implemented ? (
                      <StatusBadge status="CONNECTED" />
                    ) : (
                      <span className="chip border-edge bg-surface-raised text-ink-muted">
                        Not implemented
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-2xs text-ink-muted">
                    {platform.implemented
                      ? platform.source_types.join(" · ").replace(/_/g, " ")
                      : "Connector not built yet — the registry rejects sources for this platform."}
                  </p>
                </div>
              </div>
            ))}
          </div>

          {test.error ? <ErrorNote message={test.error} /> : null}
          {remove.error ? <ErrorNote message={remove.error} /> : null}

          <Panel title="Stored API keys" bodyClassName="p-0">
            {connections.loading && !connections.data ? (
              <Spinner />
            ) : manualConnections.length === 0 ? (
              <EmptyState
                title="No API keys stored"
                description="Prefer Platform login where possible — Instagram tokens can only be issued through Facebook Login. An API key still works for public YouTube chat and comments."
                action={
                  can("ADMIN") ? (
                    <button
                      type="button"
                      className="btn-primary"
                      onClick={() => setCreating(true)}
                    >
                      Add an API key
                    </button>
                  ) : null
                }
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table-dense">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Platform</th>
                      <th>Type</th>
                      <th>Secret</th>
                      <th>Status</th>
                      <th>Last checked</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {manualConnections.map((connection) => (
                      <tr key={connection.id}>
                        <td className="text-ink">
                          {connection.name}
                          {!connection.is_active ? (
                            <span className="mono ml-2">inactive</span>
                          ) : null}
                        </td>
                        <td>
                          <PlatformTag platform={connection.platform} />
                        </td>
                        <td className="mono">{connection.credential_type}</td>
                        <td className="mono">{connection.secret_hint ?? "••••"}</td>
                        <td>
                          <StatusBadge status={connection.status} />
                          {connection.last_error ? (
                            <p className="mt-1 max-w-xs text-2xs text-state-critical">
                              {connection.last_error}
                            </p>
                          ) : null}
                        </td>
                        <td className="mono">
                          {formatDateTime(connection.last_checked_at)}
                        </td>
                        <td className="whitespace-nowrap text-right">
                          {can("ADMIN") ? (
                            <>
                              <button
                                type="button"
                                className="btn-ghost px-2 py-1 text-xs"
                                disabled={test.pending}
                                onClick={async () => {
                                  await test.run(connection.id);
                                  void connections.refetch();
                                }}
                              >
                                Test
                              </button>
                              <button
                                type="button"
                                className="btn-ghost px-2 py-1 text-xs text-state-critical"
                                disabled={remove.pending}
                                onClick={async () => {
                                  if (
                                    !window.confirm(
                                      `Delete connection "${connection.name}"?`,
                                    )
                                  )
                                    return;
                                  await remove.run(connection.id);
                                  void connections.refetch();
                                }}
                              >
                                Delete
                              </button>
                            </>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}

      <CreateConnectionModal
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={() => {
          setCreating(false);
          void connections.refetch();
        }}
      />
    </div>
  );
}

function CreateConnectionModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [name, setName] = useState("");
  const [platform, setPlatform] = useState<Platform>("YOUTUBE");
  const [secret, setSecret] = useState("");
  const { run, pending, error } = useMutation(connectionService.create);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const created = await run({ name: name.trim(), platform, secret: secret.trim() });
    if (created) {
      setName("");
      setSecret("");
      onCreated();
    }
  }

  return (
    <Modal
      open={open}
      title="Add API key"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="create-connection"
            className="btn-primary"
            disabled={pending || !name.trim() || secret.trim().length < 8}
          >
            {pending ? "Saving…" : "Save connection"}
          </button>
        </>
      }
    >
      <form id="create-connection" onSubmit={onSubmit} className="space-y-4">
        <Field label="Name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Broadcast desk — YouTube"
            required
          />
        </Field>
        <Field label="Platform">
          <select
            className="field"
            value={platform}
            onChange={(event) => setPlatform(event.target.value as Platform)}
          >
            <option value="YOUTUBE">YouTube (Data API v3 key)</option>
            <option value="INSTAGRAM">Instagram (Graph API access token)</option>
          </select>
        </Field>
        <Field
          label="Secret"
          hint="Stored encrypted with the server's credential key. It is never returned to any client after this."
        >
          <input
            className="field font-mono"
            type="password"
            value={secret}
            onChange={(event) => setSecret(event.target.value)}
            placeholder={platform === "YOUTUBE" ? "AIza…" : "EAAG…"}
            required
          />
        </Field>
        {platform === "INSTAGRAM" ? (
          <p className="rounded border border-edge bg-surface-raised px-3 py-2 text-2xs leading-relaxed text-ink-muted">
            Instagram Graph tokens expire and can only be issued through Facebook Login.
            Use <strong className="text-ink">Platform login</strong> instead unless you
            are pasting a token you generated elsewhere.
          </p>
        ) : null}
        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}
