"use client";

import { useState, useSyncExternalStore, type FormEvent } from "react";
import { CaseDetail } from "@/components/CaseDetail";
import { ScopePicker, type Scope } from "@/components/ScopePicker";
import { Shell } from "@/components/Shell";
import { Awb, Badge, Button, ErrorNote } from "@/components/ui";
import { api, type ShipmentPage } from "@/lib/api";
import { formatDay, formatTime, label, REASON_OPTIONS, STATUS_OPTIONS, statusTone } from "@/lib/format";
import { usePolling } from "@/lib/usePolling";

const PER_PAGE = 25;

function subscribeToUrl(listener: () => void) {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
}

function useUrlParam(name: string): string | null {
  return useSyncExternalStore(
    subscribeToUrl,
    () => new URLSearchParams(window.location.search).get(name),
    () => null,
  );
}

export default function ShipmentsPage() {
  return (
    <Shell>
      <Shipments />
    </Shell>
  );
}

function Shipments() {
  const urlCase = useUrlParam("case");
  const urlAttention = useUrlParam("attention") === "1";
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const selected = picked === undefined ? urlCase : picked;

  const [scope, setScope] = useState<Scope>("all");
  const [status, setStatus] = useState("");
  const [reason, setReason] = useState("");
  const [mode, setMode] = useState("");
  const [attentionPicked, setAttention] = useState<boolean | null>(null);
  const attention = attentionPicked ?? urlAttention;
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const params = new URLSearchParams({ scope, page: String(page), per_page: String(PER_PAGE) });
  if (status) params.set("status", status);
  if (reason) params.set("reason", reason);
  if (mode) params.set("mode", mode);
  if (attention) params.set("attention", "true");
  if (search) params.set("q", search);
  const query = params.toString();

  const list = usePolling(() => api<ShipmentPage>(`/api/console/shipments?${query}`), query, 10000);
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / PER_PAGE)) : 1;

  function choose(caseId: string | null) {
    setPicked(caseId);
    const url = caseId ? `/shipments?case=${caseId}` : "/shipments";
    window.history.replaceState(null, "", url);
  }

  function filter<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value);
      setPage(1);
    };
  }

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setSearch(searchInput.trim());
    setPage(1);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Shipments</h1>
          <p className="text-sm text-muted">
            {list.data ? `${list.data.total.toLocaleString("en-IN")} failed deliveries match` : "Loading…"}. Updates every 10 seconds.
          </p>
        </div>
        <ScopePicker value={scope} onChange={filter(setScope)} />
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface p-2">
        <form onSubmit={submitSearch} className="flex gap-2">
          <label htmlFor="awb-search" className="sr-only">
            Search by AWB
          </label>
          <input
            id="awb-search"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search AWB"
            className="w-44 rounded border border-line px-2.5 py-1.5 font-mono text-sm"
          />
          <Button type="submit" variant="secondary">
            Search
          </Button>
        </form>
        <Select label="Status" value={status} onChange={filter(setStatus)} options={STATUS_OPTIONS} />
        <Select label="Failure reason" value={reason} onChange={filter(setReason)} options={REASON_OPTIONS} />
        <Select label="Handled by" value={mode} onChange={filter(setMode)} options={["AI", "HUMAN"]} names={{ AI: "Bot", HUMAN: "Person" }} />
        <label className="flex items-center gap-2 px-2 text-sm">
          <input type="checkbox" checked={attention} onChange={(e) => filter(setAttention)(e.target.checked)} />
          Needs a person
        </label>
      </div>

      {list.error && <ErrorNote message={list.error} />}

      <div className={`grid gap-4 ${selected ? "xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]" : ""}`}>
        <div className="overflow-x-auto rounded-md border border-line bg-surface">
          <table className="w-full text-sm">
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                <th className="px-3 py-2 font-medium">AWB</th>
                <th className="px-3 py-2 font-medium">Why it failed</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="hidden px-3 py-2 font-medium md:table-cell">Next delivery</th>
                <th className="hidden px-3 py-2 font-medium lg:table-cell">Last activity</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {list.data?.items.map((row) => (
                <tr
                  key={row.case_id}
                  onClick={() => choose(row.case_id)}
                  className={`cursor-pointer hover:bg-paper ${selected === row.case_id ? "bg-blue-bg" : ""}`}
                >
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        choose(row.case_id);
                      }}
                      className="text-left"
                    >
                      <Awb>{row.awb}</Awb>
                      <span className="block text-xs text-muted">
                        {row.brand}
                        {row.scope === "eval" ? ", evaluator" : ""}
                      </span>
                    </button>
                  </td>
                  <td className="px-3 py-2">{label(row.reason_code)}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      <Badge tone={statusTone(row.status)}>{label(row.status)}</Badge>
                      {row.mode === "HUMAN" && <Badge tone="warn">Person</Badge>}
                      {row.attention_reason && row.mode !== "HUMAN" && row.attention_reason !== row.status && (
                        <Badge tone="warn">{label(row.attention_reason)}</Badge>
                      )}
                    </div>
                  </td>
                  <td className="hidden px-3 py-2 md:table-cell">
                    {row.next_attempt_date ? `${formatDay(row.next_attempt_date)}, ${row.next_attempt_slot}` : "—"}
                  </td>
                  <td className="hidden px-3 py-2 text-muted lg:table-cell">{formatTime(row.last_activity_at)}</td>
                </tr>
              ))}
              {list.data && list.data.items.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-muted">
                    No shipments match these filters. Clear a filter to see more.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-line px-3 py-2 text-sm">
            <span className="text-muted">
              Page {page} of {pages}
            </span>
            <div className="flex gap-2">
              <Button variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                Previous
              </Button>
              <Button variant="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                Next
              </Button>
            </div>
          </div>
        </div>

        {selected && (
          <div className="order-first rounded-md border border-line bg-surface p-4 xl:sticky xl:top-4 xl:order-none xl:self-start">
            <CaseDetail caseId={selected} onClose={() => choose(null)} onChanged={() => void list.refresh()} />
          </div>
        )}
      </div>
    </div>
  );
}

function Select({
  label: name,
  value,
  onChange,
  options,
  names,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: string[];
  names?: Record<string, string>;
}) {
  return (
    <label className="flex items-center gap-1.5 text-sm">
      <span className="text-muted">{name}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="rounded border border-line bg-surface px-2 py-1.5">
        <option value="">Any</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {names?.[option] ?? label(option)}
          </option>
        ))}
      </select>
    </label>
  );
}