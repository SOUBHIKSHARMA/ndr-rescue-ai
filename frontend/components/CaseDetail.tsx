"use client";

import { useState, type FormEvent } from "react";
import { Awb, Badge, Button, ErrorNote } from "@/components/ui";
import { api, ApiError, type CaseDetail as Detail, type ChatMessage } from "@/lib/api";
import { formatClock, formatDay, formatTime, label, statusTone } from "@/lib/format";
import { usePolling } from "@/lib/usePolling";

/** One shipment: summary, the chat (with takeover), TMS write-backs and the full timeline. Refreshes every 5 s. */
export function CaseDetail({
  caseId,
  onClose,
  onChanged,
}: {
  caseId: string;
  onClose: () => void;
  onChanged?: () => void;
}) {
  const detail = usePolling(() => api<Detail>(`/api/console/cases/${caseId}`), caseId, 5000);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState("");
  const d = detail.stale ? null : detail.data;

  async function act(path: string, body?: unknown) {
    setBusy(true);
    setActionError(null);
    try {
      await api<Detail>(`/api/console/cases/${caseId}/${path}`, { method: "POST", body });
      await detail.refresh();
      onChanged?.();
      return true;
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "That didn't work. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim()) return;
    if (await act("messages", { text: draft })) setDraft("");
  }

  if (detail.error && !d) return <ErrorNote message={detail.error} />;
  if (!d) return <p className="p-4 text-sm text-muted">Loading shipment…</p>;

  const conv = d.conversation;
  const human = conv?.mode === "HUMAN";

  return (
    <article aria-label={`Shipment ${d.awb}`} className="flex flex-col gap-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">
            <Awb>{d.awb}</Awb>
          </h2>
          <p className="text-sm text-muted">
            {d.brand ?? "Unknown brand"}, {label(d.reason_code).toLowerCase()}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone={statusTone(d.status)}>{label(d.status)}</Badge>
          {d.attention_reason && d.attention_reason !== d.status && <Badge tone="warn">{label(d.attention_reason)}</Badge>}
          <button type="button" onClick={onClose} className="rounded px-2 py-1 text-sm text-muted hover:bg-paper" aria-label="Close shipment">
            Close
          </button>
        </div>
      </header>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
        <Fact term="Customer" value={`${d.customer_name_masked ?? "—"}, ${d.phone_masked ?? "no phone"}`} />
        <Fact term="Delivery area" value={`${d.city ?? "—"} ${d.pincode_masked ?? ""}`} />
        <Fact term="Payment" value={`${d.payment_mode ?? "—"}${d.cod_amount ? `, ₹${d.cod_amount.toLocaleString("en-IN")}` : ""}`} />
        <Fact term="Failed attempt" value={formatTime(d.attempted_at)} />
        <Fact term="First message" value={formatTime(d.first_contact_at)} />
        <Fact
          term="Next delivery"
          value={d.next_attempt_date ? `${formatDay(d.next_attempt_date)}, ${d.next_attempt_slot ?? ""}` : "Not booked"}
        />
        <Fact term="Outcome" value={d.outcome_type ? label(d.outcome_type) : "None yet"} />
        <Fact term="TMS status" value={d.tms_status ?? "—"} />
        <Fact term="Data from" value={d.scope === "eval" ? "Evaluator's TMS tenant" : "Our sandbox tenant"} />
      </dl>

      <section aria-label="Conversation" className="overflow-hidden rounded-md border border-line bg-surface">
        {human && (
          <div className="tape border-b border-line px-4 py-2 text-sm text-amber">
            <strong>{conv?.assigned_operator ?? "An operator"} is handling this chat.</strong> The bot is paused until you hand it back.
          </div>
        )}
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2">
          <p className="text-sm text-muted">
            {conv ? `${label(conv.language)} chat, ${conv.stage === "CLOSED" ? "closed" : "open"}` : "No conversation yet"}
          </p>
          {conv && !d.opted_out && (
            human ? (
              <Button variant="secondary" disabled={busy} onClick={() => act("release")}>
                Hand back to bot
              </Button>
            ) : (
              <Button variant="amber" disabled={busy} onClick={() => act("takeover")}>
                Take over chat
              </Button>
            )
          )}
        </div>

        <ol className="max-h-[420px] space-y-3 overflow-y-auto px-4 py-4">
          {conv?.messages.map((message) => <Bubble key={message.id} message={message} />)}
          {conv && conv.messages.length === 0 && <li className="text-sm text-muted">No messages yet.</li>}
          {!conv && (
            <li className="text-sm text-muted">
              {d.status === "NOT_CONTACTABLE"
                ? "This customer has no phone number, so the bot can't start a chat."
                : "The bot starts the chat on its next cycle, within 30 minutes of the failed attempt."}
            </li>
          )}
        </ol>

        {d.opted_out && (
          <p className="border-t border-line bg-red-bg px-4 py-2 text-sm text-red">The customer sent STOP. No more messages can be sent.</p>
        )}

        {human && !d.opted_out && (
          <form onSubmit={send} className="flex gap-2 border-t border-line p-3">
            <label htmlFor="operator-message" className="sr-only">
              Message to the customer
            </label>
            <textarea
              id="operator-message"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              maxLength={1000}
              rows={2}
              placeholder="Write to the customer. Refunds, discounts and free delivery can't be offered."
              className="flex-1 resize-none rounded border border-line px-3 py-2 text-sm"
            />
            <Button type="submit" disabled={busy || !draft.trim()}>
              Send
            </Button>
          </form>
        )}
      </section>

      {(actionError || detail.error) && <ErrorNote message={actionError ?? detail.error ?? ""} />}

      {d.writebacks.length > 0 && (
        <section aria-label="TMS updates">
          <h3 className="mb-2 font-semibold">TMS updates</h3>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full text-sm">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="px-3 py-2 font-medium">Update</th>
                  <th className="px-3 py-2 font-medium">Result</th>
                  <th className="px-3 py-2 font-medium">Tries</th>
                  <th className="px-3 py-2 font-medium">Idempotency key</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {d.writebacks.map((w) => (
                  <tr key={w.idempotency_key}>
                    <td className="px-3 py-2">{label(w.action)}</td>
                    <td className="px-3 py-2">
                      <Badge tone={w.status === "SUCCEEDED" ? "good" : ["FAILED", "DEAD"].includes(w.status) ? "bad" : "warn"}>
                        {label(w.status)}
                        {w.last_http_status ? ` (HTTP ${w.last_http_status})` : ""}
                      </Badge>
                    </td>
                    <td className="px-3 py-2 tabular-nums">{w.attempts}</td>
                    <td className="px-3 py-2 font-mono text-xs text-muted">{w.idempotency_key}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section aria-label="Timeline">
        <h3 className="mb-2 font-semibold">Timeline</h3>
        <ol className="relative space-y-2 border-l border-line pl-4 text-sm">
          {d.timeline.map((event, index) => (
            <li key={`${event.type}-${event.occurred_at}-${index}`} className="relative">
              <span className="absolute top-2 -left-[21px] h-2 w-2 rounded-full bg-muted" aria-hidden />
              <span className="font-medium">{label(event.type)}</span>{" "}
              <span className="text-muted">
                by {event.actor.toLowerCase()}, {formatTime(event.occurred_at)}
              </span>
            </li>
          ))}
          {d.timeline.length === 0 && <li className="text-muted">Nothing has happened to this shipment yet.</li>}
        </ol>
      </section>
    </article>
  );
}

function Fact({ term, value }: { term: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{term}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
  const fromCustomer = message.direction === "INBOUND";
  const style = fromCustomer
    ? "bg-paper text-ink"
    : message.sender === "OPERATOR"
      ? "bg-amber-bg text-ink"
      : "bg-blue-bg text-ink";
  const who = fromCustomer ? "Customer" : message.sender === "OPERATOR" ? "Operator" : "Bot";
  return (
    <li className={`flex ${fromCustomer ? "justify-start" : "justify-end"}`}>
      <div className={`max-w-[80%] rounded-md px-3 py-2 text-sm ${style}`}>
        <p className="whitespace-pre-wrap">{message.text}</p>
        <p className="mt-1 text-xs text-muted">
          {who}, {formatClock(message.created_at)}
        </p>
      </div>
    </li>
  );
}