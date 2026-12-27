"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { api, ApiError, saveSession, useToken } from "@/lib/api";

type LoginResponse = { token: string; operator: { name: string } };

export default function LoginPage() {
  const router = useRouter();
  const token = useToken();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (token) router.replace("/");
  }, [token, router]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await api<LoginResponse>("/api/console/auth/login", { method: "POST", body: { email, password } });
      saveSession(result.token, result.operator.name);
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not log in.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={submit} className="w-full max-w-sm rounded-md border border-line bg-surface p-6">
        <h1 className="text-xl font-semibold">NDR Rescue console</h1>
        <p className="mt-1 text-sm text-muted">Log in to monitor failed-delivery chats and take them over.</p>

        <label className="mt-6 block text-sm font-medium" htmlFor="email">
          Email
        </label>
        <input
          id="email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="mt-1 w-full rounded border border-line px-3 py-2 text-sm"
        />

        <label className="mt-4 block text-sm font-medium" htmlFor="password">
          Password
        </label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="mt-1 w-full rounded border border-line px-3 py-2 text-sm"
        />

        {error && (
          <div className="mt-4">
            <ErrorNote message={error} />
          </div>
        )}

        <div className="mt-6">
          <Button type="submit" disabled={busy}>
            {busy ? "Logging in…" : "Log in"}
          </Button>
        </div>

        <p className="mt-6 border-t border-line pt-4 text-xs text-muted">
          Demo login: <span className="font-mono">ops@ndr-rescue.demo</span> /{" "}
          <span className="font-mono">rescue-demo-2026</span>. Customer details are masked.
        </p>
        <p className="mt-2 text-xs text-muted">
          Want to play the customer?{" "}
          <a href="/chat" className="text-action underline">
            Open the WhatsApp-style chat
          </a>
          .
        </p>
      </form>
    </main>
  );
}