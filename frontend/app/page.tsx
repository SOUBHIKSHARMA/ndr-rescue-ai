"use client";

import Link from "next/link";
import { useState } from "react";
import { ScopePicker, type Scope } from "@/components/ScopePicker";
import { Shell } from "@/components/Shell";
import { Awb, Badge, ErrorNote } from "@/components/ui";
import { api, type Metrics, type ShipmentPage } from "@/lib/api";
import { formatMinutes, formatTime, label, statusTone } from "@/lib/format";
import { usePolling } from "@/lib/usePolling";

export default function OverviewPage() {
  return (
    <Shell>
      <Overview />
    </Shell>
  );
}

function Overview() {
  const [scope, setScope] = useState<Scope>("all");
  const metrics = usePolling(() => api<Metrics>(`/api/console/metrics?scope=${scope}`), scope, 15000);
  const attention = usePolling(
    () => api<ShipmentPage>(`/api/console/shipments?scope=${scope}&attention=true&per_page=8`),
    scope,
    15000,
  );
  const m = metrics.data;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Overview</h1>
          <p className="text-sm text-muted">
            Updates every 15 seconds{m ? `, last at ${formatTime(m.generated_at)}` : ""}.
          </p>
        </div>
        <ScopePicker value={scope} onChange={setScope} />
      </div>

      {metrics.error && <ErrorNote message={metrics.error} />}

      <section aria-label="Key numbers" className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line lg:grid-cols-4">
        <Figure
          title="Contacted"
          value={m ? m.contacted.toLocaleString("en-IN") : "—"}
          detail={m ? `${m.contacted_pct}% of ${m.total_cases.toLocaleString("en-IN")} failed deliveries` : ""}
        />
        <Figure
          title="Resolved"
          value={m ? m.resolved.toLocaleString("en-IN") : "—"}
          detail={m ? `${m.resolved_pct}% of contacted reached an outcome` : ""}
        />
        <Figure
          title="Rescued"
          value={m ? (m.rescued > 0 && m.rescued_pct < 0.1 ? "<0.1%" : `${m.rescued_pct}%`) : "—"}
          detail={m ? `${m.rescued.toLocaleString("en-IN")} deliveries saved and confirmed in the TMS` : ""}
          strong
        />
        <Figure
          title="Average resolution time"
          value={m ? formatMinutes(m.avg_resolution_minutes) : "—"}
          detail="From first message to agreed outcome"
        />
      </section>

      {scope !== "eval" && (
        <p className="-mt-4 text-sm text-muted">
          Our sandbox&apos;s customers are simulated and never reply, so most of these shipments end as no-reply
          hand-offs to the desk.{" "}
          <button type="button" onClick={() => setScope("eval")} className="text-action underline">
            See evaluator chats
          </button>{" "}
          for real conversations.
        </p>
      )}

      <section aria-label="Desk status" className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
        <span>
          <span className="font-semibold">{m ? `${m.sla_pct}%` : "—"}</span>{" "}
          <span className="text-muted">contacted within 30 minutes of the report reaching us</span>
        </span>
        <span>
          <span className="font-semibold">{m?.human_active ?? "—"}</span>{" "}
          <span className="text-muted">{m?.human_active === 1 ? "chat" : "chats"} handled by a person right now</span>
        </span>
        <span>
          <span className="font-semibold">{m?.needs_attention ?? "—"}</span>{" "}
          <span className="text-muted">need a person</span>
        </span>
      </section>

      <div className="grid gap-8 lg:grid-cols-[3fr_2fr]">
        <section>
          <div className="mb-3 flex items-baseline justify-between">
            <h2 className="text-lg font-semibold">Needs a person</h2>
            <Link href="/shipments?attention=1" className="text-sm text-action hover:underline">
              See all
            </Link>
          </div>
          {attention.error && <ErrorNote message={attention.error} />}
          <div className="overflow-hidden rounded-md border border-line bg-surface">
            {attention.data && attention.data.items.length === 0 && (
              <p className="px-4 py-6 text-sm text-muted">Nothing is waiting for a person. The bot is handling every chat.</p>
            )}
            <ul className="divide-y divide-line">
              {attention.data?.items.map((row) => (
                <li key={row.case_id}>
                  <Link
                    href={`/shipments?case=${row.case_id}`}
                    className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-paper"
                  >
                    <Awb>{row.awb}</Awb>
                    <span className="text-sm text-muted">{row.brand}</span>
                    <Badge tone="warn">{label(row.attention_reason)}</Badge>
                    <span className="ml-auto text-xs text-muted">{formatTime(row.last_activity_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section>
          <h2 className="mb-3 text-lg font-semibold">Where every shipment stands</h2>
          <div className="rounded-md border border-line bg-surface">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-line">
                {m &&
                  Object.entries(m.by_status)
                    .sort((a, b) => b[1] - a[1])
                    .map(([status, count]) => (
                      <tr key={status}>
                        <td className="px-4 py-2">
                          <Badge tone={statusTone(status)}>{label(status)}</Badge>
                        </td>
                        <td className="px-4 py-2 text-right tabular-nums">{count.toLocaleString("en-IN")}</td>
                      </tr>
                    ))}
                {m && Object.keys(m.by_status).length === 0 && (
                  <tr>
                    <td className="px-4 py-6 text-muted">No shipments yet. They appear after the first TMS sync.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {m && Object.keys(m.by_outcome).length > 0 && (
            <p className="mt-3 text-sm text-muted">
              Outcomes:{" "}
              {Object.entries(m.by_outcome)
                .map(([type, count]) => `${label(type)} ${count}`)
                .join(", ")}
            </p>
          )}
        </section>
      </div>
    </div>
  );
}

function Figure({ title, value, detail, strong }: { title: string; value: string; detail: string; strong?: boolean }) {
  return (
    <div className={`p-5 ${strong ? "bg-ink text-white" : "bg-surface"}`}>
      <p className={`text-sm ${strong ? "text-white/75" : "text-muted"}`}>{title}</p>
      <p className="mt-2 text-3xl font-semibold tabular-nums">{value}</p>
      <p className={`mt-1 text-xs ${strong ? "text-white/75" : "text-muted"}`}>{detail}</p>
    </div>
  );
}