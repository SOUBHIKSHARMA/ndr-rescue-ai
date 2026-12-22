"use client";

import { useEffect, useState } from "react";

type Health = {
  status: string;
  service: string;
  version: string;
  environment: string;
  time: string;
};

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/api/health`, { cache: "no-store" })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<Health>;
      })
      .then(setHealth)
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#0B0D12] p-8 text-[#E6E8EE]">
      <div className="w-full max-w-md rounded-xl border border-[#2A3040] bg-[#11141B] p-6">
        <p className="text-xs uppercase tracking-wider text-[#9AA3B2]">NDR Rescue AI</p>
        <h1 className="mt-1 text-xl font-semibold">Operations console</h1>
        <div className="mt-6 flex items-center justify-between rounded-lg bg-[#171B24] px-4 py-3 text-sm">
          <span className="text-[#9AA3B2]">Backend API</span>
          {health && (
            <span className="text-[#53C556]">
              ● {health.status} · v{health.version} · {health.environment}
            </span>
          )}
          {error && <span className="text-[#EB6263]">● unreachable ({error})</span>}
          {!health && !error && <span className="text-[#9AA3B2]">checking…</span>}
        </div>
      </div>
    </main>
  );
}