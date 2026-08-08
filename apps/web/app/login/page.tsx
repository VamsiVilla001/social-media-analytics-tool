"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { ErrorNote } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const { user, ready, signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  // Navigation is driven by the signed-in user landing in context, never imperatively
  // after `signIn` resolves: `setUser` is a React state update, so redirecting in the
  // same tick lands on the app shell while its `user` is still null and it bounces
  // straight back here.
  useEffect(() => {
    if (ready && user) router.replace("/dashboard");
  }, [ready, user, router]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await signIn(email.trim(), password);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Could not reach the API. Check that it is running.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4">
      {/* Control-room backdrop: a faint scanline grid, no decorative imagery. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage:
            "linear-gradient(#2B3644 1px, transparent 1px), linear-gradient(90deg, #2B3644 1px, transparent 1px)",
          backgroundSize: "48px 48px",
          maskImage: "radial-gradient(ellipse at center, black 20%, transparent 72%)",
        }}
      />

      <div className="relative w-full max-w-sm">
        <div className="mb-7">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded border border-accent/40 bg-accent/10 font-mono text-sm font-bold text-accent">
              T
            </span>
            <div>
              <div className="text-sm font-semibold tracking-tight text-ink">
                Tesseract Social Intelligence
              </div>
              <div className="text-2xs uppercase tracking-[0.18em] text-ink-muted">
                Audience operations
              </div>
            </div>
          </div>
        </div>

        <form onSubmit={onSubmit} className="panel space-y-4 p-5">
          <div>
            <label className="label" htmlFor="email">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="field"
              placeholder="you@tesseract.gg"
            />
          </div>

          <div>
            <label className="label" htmlFor="password">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="field"
              placeholder="••••••••••••"
            />
          </div>

          {error ? <ErrorNote message={error} /> : null}

          <button type="submit" className="btn-primary w-full" disabled={pending}>
            {pending ? "Signing in…" : "Sign in"}
          </button>

          <p className="text-2xs leading-relaxed text-ink-faint">
            Internal system. Access is logged. Contact an administrator if you need an
            account or a password reset.
          </p>
        </form>
      </div>
    </main>
  );
}
