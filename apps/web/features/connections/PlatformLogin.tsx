"use client";

import { useState } from "react";

import {
  EmptyState,
  ErrorNote,
  Field,
  Panel,
  PlatformTag,
  Spinner,
  StatusBadge,
  cx,
} from "@/components/ui";
import { useMutation } from "@/hooks/useApi";
import { formatDateTime, formatRelative } from "@/lib/format";
import { connectionService } from "@/services";
import type {
  OAuthProviderInfo,
  PlatformConnectionRecord,
} from "@tesseract/shared-types";

/**
 * Platform sign-in.
 *
 * This is how live YouTube and Instagram credentials are actually obtained: an
 * Instagram Graph token can only be issued through Facebook Login, and reading a
 * broadcast's live chat on the operator's behalf needs an OAuth token, not an API key.
 * The browser never sees a token — it only follows a URL and comes back.
 */
export function PlatformLogin({
  providers,
  connections,
  loading,
  canManage,
  onChanged,
}: {
  providers: OAuthProviderInfo[];
  connections: PlatformConnectionRecord[];
  loading: boolean;
  canManage: boolean;
  onChanged: () => void;
}) {
  if (loading && providers.length === 0) return <Spinner label="Loading providers" />;

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        {providers.map((provider) => (
          <ProviderCard
            key={provider.provider}
            provider={provider}
            accounts={connections.filter(
              (connection) =>
                connection.platform === provider.platform &&
                connection.auth_provider === provider.provider,
            )}
            canManage={canManage}
            onChanged={onChanged}
          />
        ))}
      </div>
    </div>
  );
}

function ProviderCard({
  provider,
  accounts,
  canManage,
  onChanged,
}: {
  provider: OAuthProviderInfo;
  accounts: PlatformConnectionRecord[];
  canManage: boolean;
  onChanged: () => void;
}) {
  const [label, setLabel] = useState("");
  const [showSetup, setShowSetup] = useState(false);
  const start = useMutation(connectionService.startOAuth);
  const refresh = useMutation(connectionService.refreshToken);

  async function connect() {
    const result = await start.run(provider.platform, {
      name: label.trim() || undefined,
      return_path: "/connections",
    });
    if (result) {
      // Full-page navigation: the provider owns the next screen.
      window.location.href = result.authorization_url;
    }
  }

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          <PlatformTag platform={provider.platform} />
          {provider.platform}
        </span>
      }
      actions={
        provider.configured ? (
          <StatusBadge status={accounts.length > 0 ? "CONNECTED" : "DISCONNECTED"} />
        ) : (
          <span className="chip border-state-warn/40 bg-state-warn/10 text-state-warn">
            Not set up
          </span>
        )
      }
    >
      <div className="space-y-4">
        <p className="text-sm leading-relaxed text-ink-secondary">
          {provider.description}
        </p>

        {provider.configured ? (
          <>
            {canManage ? (
              <div className="flex flex-wrap items-end gap-2">
                <div className="min-w-[12rem] flex-1">
                  <Field
                    label="Label (optional)"
                    hint="Defaults to the account name reported by the platform."
                  >
                    <input
                      className="field"
                      value={label}
                      onChange={(event) => setLabel(event.target.value)}
                      placeholder={
                        provider.platform === "YOUTUBE"
                          ? "Broadcast desk"
                          : "Social team"
                      }
                    />
                  </Field>
                </div>
                <button
                  type="button"
                  className="btn-primary mb-[1px]"
                  disabled={start.pending}
                  onClick={() => void connect()}
                >
                  {start.pending ? "Redirecting…" : provider.label}
                </button>
              </div>
            ) : (
              <p className="text-2xs text-ink-muted">
                Only administrators can connect a platform account.
              </p>
            )}

            {start.error ? <ErrorNote message={start.error} /> : null}
            {refresh.error ? <ErrorNote message={refresh.error} /> : null}

            <div>
              <h4 className="panel-title mb-2">
                Connected accounts · {accounts.length}
              </h4>
              {accounts.length === 0 ? (
                <EmptyState
                  title="No account connected"
                  description="Sign in above to let this deployment collect on that account's behalf."
                />
              ) : (
                <ul className="divide-y divide-hairline/60 rounded border border-hairline">
                  {accounts.map((account) => (
                    <AccountRow
                      key={account.id}
                      account={account}
                      canManage={canManage}
                      pending={refresh.pending}
                      onRefresh={async () => {
                        await refresh.run(account.id);
                        onChanged();
                      }}
                    />
                  ))}
                </ul>
              )}
            </div>
          </>
        ) : (
          <div className="rounded border border-edge bg-surface-raised p-3">
            <p className="text-xs leading-relaxed text-ink-secondary">
              {provider.setup_hint}
            </p>
            <button
              type="button"
              className="btn-ghost mt-2 px-0 text-xs text-accent"
              onClick={() => setShowSetup((open) => !open)}
            >
              {showSetup ? "Hide redirect URI" : "Show redirect URI"}
            </button>
            {showSetup ? (
              <div className="mt-2 space-y-2">
                <p className="text-2xs uppercase tracking-wider text-ink-muted">
                  Authorised redirect URI
                </p>
                <code className="block select-all break-all rounded border border-edge bg-surface px-2 py-1.5 font-mono text-2xs text-ink">
                  {provider.redirect_uri}
                </code>
                <p className="text-2xs text-ink-faint">
                  Requested scopes: {provider.scopes.join(", ")}
                </p>
                <a
                  href={provider.setup_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-block text-2xs text-accent hover:underline"
                >
                  Open the provider console ↗
                </a>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </Panel>
  );
}

function AccountRow({
  account,
  canManage,
  pending,
  onRefresh,
}: {
  account: PlatformConnectionRecord;
  canManage: boolean;
  pending: boolean;
  onRefresh: () => void;
}) {
  const expiring =
    account.token_expires_at !== null &&
    new Date(account.token_expires_at).getTime() - Date.now() < 24 * 3600 * 1000;

  return (
    <li className="px-3 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm text-ink">
              {account.account_label ?? account.name}
            </span>
            <StatusBadge status={account.status} />
          </div>
          <div className="mono mt-0.5">
            {account.name}
            {account.account_id ? ` · ${account.account_id}` : ""}
          </div>
        </div>
        {canManage ? (
          <button
            type="button"
            className="btn-secondary px-2 py-1 text-xs"
            disabled={pending}
            onClick={onRefresh}
          >
            {pending ? "Refreshing…" : "Refresh token"}
          </button>
        ) : null}
      </div>

      <div className="mono mt-1">
        {account.token_expires_at ? (
          <span className={cx(expiring && "text-state-warn")}>
            token expires {formatRelative(account.token_expires_at)} (
            {formatDateTime(account.token_expires_at)})
          </span>
        ) : (
          "no expiry reported"
        )}
        {account.last_checked_at
          ? ` · checked ${formatRelative(account.last_checked_at)}`
          : ""}
      </div>

      {account.scopes.length > 0 ? (
        <p className="mt-1 break-words text-2xs text-ink-faint">
          {account.scopes.join(" · ")}
        </p>
      ) : null}

      {account.last_error ? (
        <p className="mt-1 rounded border border-state-critical/30 bg-state-critical/5 px-2 py-1 text-2xs text-state-critical">
          {account.last_error}
        </p>
      ) : null}
    </li>
  );
}
