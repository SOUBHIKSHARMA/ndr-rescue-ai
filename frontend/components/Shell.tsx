"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { clearSession, useOperatorName, useToken } from "@/lib/api";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/shipments", label: "Shipments" },
];

/** Signed-in frame: top bar with navigation. Sends visitors without a session to the login page. */
export function Shell({ children }: { children: ReactNode }) {
  const token = useToken();
  const operator = useOperatorName();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (token === null) router.replace("/login");
  }, [token, router]);

  if (!token) {
    return <div className="p-8 text-sm text-muted">{token === null ? "Redirecting to login…" : "Loading…"}</div>;
  }

  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-[1400px] items-center gap-6 px-4 py-3 sm:px-6">
          <Link href="/" className="font-semibold whitespace-nowrap">
            NDR Rescue
          </Link>
          <nav className="flex gap-1">
            {NAV.map((item) => {
              const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`rounded px-2.5 py-1 text-sm ${active ? "bg-paper font-medium text-ink" : "text-muted hover:text-ink"}`}
                >
                  {item.label}
                </Link>
              );
            })}
            <a
              href="/chat"
              target="_blank"
              rel="noopener"
              className="rounded px-2.5 py-1 text-sm text-muted hover:text-ink"
            >
              Customer chat
            </a>
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="hidden text-muted sm:inline">{operator ?? "Operator"}</span>
            <button
              type="button"
              onClick={() => {
                clearSession();
                router.replace("/login");
              }}
              className="rounded border border-line px-2.5 py-1 whitespace-nowrap hover:bg-paper"
            >
              Log out
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1400px] flex-1 px-4 py-6 sm:px-6">{children}</main>
    </div>
  );
}