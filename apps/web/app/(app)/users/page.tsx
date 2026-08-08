"use client";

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
import { useMutation, useQuery } from "@/hooks/useApi";
import { formatDateTime } from "@/lib/format";
import { userService } from "@/services";
import { ROLES, type Role } from "@tesseract/shared-types";

export default function UsersPage() {
  const [search, setSearch] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<{ email: string; password: string } | null>(null);

  const users = useQuery(
    `users:${search}:${role}`,
    useCallback(
      () => userService.list({ q: search || undefined, role: role || undefined, limit: 100 }),
      [search, role],
    ),
  );
  const update = useMutation(userService.update);
  const reset = useMutation(userService.resetPassword);

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Administration"
        title="Users"
        subtitle="Admins manage everything, analysts run collection, viewers read dashboards"
        actions={
          <button type="button" className="btn-primary" onClick={() => setCreating(true)}>
            New user
          </button>
        }
      />

      <Toolbar>
        <div className="min-w-[16rem] flex-1">
          <label className="label" htmlFor="user-search">
            Search
          </label>
          <input
            id="user-search"
            className="field"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Name or email…"
          />
        </div>
        <div className="w-44">
          <label className="label" htmlFor="user-role">
            Role
          </label>
          <select
            id="user-role"
            className="field"
            value={role}
            onChange={(event) => setRole(event.target.value as Role | "")}
          >
            <option value="">All</option>
            {ROLES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </div>
      </Toolbar>

      {users.error ? <ErrorNote message={users.error} /> : null}
      {update.error ? <ErrorNote message={update.error} /> : null}
      {reset.error ? <ErrorNote message={reset.error} /> : null}

      <Panel title={`Users${users.data ? ` · ${users.data.total}` : ""}`} bodyClassName="p-0">
        {users.loading && !users.data ? (
          <Spinner />
        ) : !users.data || users.data.items.length === 0 ? (
          <EmptyState title="No users match" />
        ) : (
          <div className="overflow-x-auto">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Last login</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {users.data.items.map((user) => (
                  <tr key={user.id}>
                    <td className="text-ink">{user.name}</td>
                    <td className="mono">{user.email}</td>
                    <td>
                      <select
                        className="field w-32 py-1 text-xs"
                        value={user.role}
                        onChange={async (event) => {
                          await update.run(user.id, { role: event.target.value });
                          void users.refetch();
                        }}
                      >
                        {ROLES.map((value) => (
                          <option key={value} value={value}>
                            {value}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <StatusBadge status={user.is_active ? "CONNECTED" : "DISCONNECTED"} />
                    </td>
                    <td className="mono">{formatDateTime(user.last_login)}</td>
                    <td className="whitespace-nowrap text-right">
                      <button
                        type="button"
                        className="btn-ghost px-2 py-1 text-xs"
                        disabled={reset.pending}
                        onClick={async () => {
                          if (!window.confirm(`Issue a new password for ${user.email}?`))
                            return;
                          const result = await reset.run(user.id);
                          if (result?.generated_password) {
                            setIssued({
                              email: user.email,
                              password: result.generated_password,
                            });
                          }
                        }}
                      >
                        Reset password
                      </button>
                      <button
                        type="button"
                        className="btn-ghost px-2 py-1 text-xs"
                        disabled={update.pending}
                        onClick={async () => {
                          await update.run(user.id, { is_active: !user.is_active });
                          void users.refetch();
                        }}
                      >
                        {user.is_active ? "Deactivate" : "Activate"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <CreateUserModal
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(credentials) => {
          setCreating(false);
          if (credentials) setIssued(credentials);
          void users.refetch();
        }}
      />

      <Modal
        open={issued !== null}
        title="Password issued"
        onClose={() => setIssued(null)}
        footer={
          <button type="button" className="btn-primary" onClick={() => setIssued(null)}>
            Done
          </button>
        }
      >
        <p className="text-sm text-ink-secondary">
          Share this with <span className="text-ink">{issued?.email}</span> over a secure
          channel. It is shown once and cannot be retrieved again.
        </p>
        <p className="mt-3 select-all rounded border border-edge bg-surface-raised px-3 py-2 font-mono text-sm text-ink">
          {issued?.password}
        </p>
      </Modal>
    </div>
  );
}

function CreateUserModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (credentials: { email: string; password: string } | null) => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("VIEWER");
  const { run, pending, error } = useMutation(userService.create);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const created = await run({ name: name.trim(), email: email.trim(), role });
    if (created) {
      setName("");
      setEmail("");
      onCreated(
        created.generated_password
          ? { email: created.user.email, password: created.generated_password }
          : null,
      );
    }
  }

  return (
    <Modal
      open={open}
      title="New user"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            form="create-user"
            className="btn-primary"
            disabled={pending || !name.trim() || !email.trim()}
          >
            {pending ? "Creating…" : "Create user"}
          </button>
        </>
      }
    >
      <form id="create-user" onSubmit={onSubmit} className="space-y-4">
        <Field label="Name">
          <input
            className="field"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
          />
        </Field>
        <Field label="Email">
          <input
            type="email"
            className="field"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </Field>
        <Field label="Role" hint="A strong password is generated and shown once.">
          <select
            className="field"
            value={role}
            onChange={(event) => setRole(event.target.value as Role)}
          >
            {ROLES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </Field>
        {error ? <ErrorNote message={error} /> : null}
      </form>
    </Modal>
  );
}
