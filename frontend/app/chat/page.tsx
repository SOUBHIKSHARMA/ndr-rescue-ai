"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { api, ApiError } from "@/lib/api";
import { formatClock, formatDay } from "@/lib/format";
import { usePolling } from "@/lib/usePolling";

type ChatMessage = { id: string; sender: "customer" | "bot" | "agent"; text: string; sent_at: string };
type ChatState = {
  conversation_id: string;
  awb: string;
  brand: string | null;
  reason_code: string;
  handled_by: "bot" | "agent";
  closed: boolean;
  opted_out: boolean;
  next_attempt_date: string | null;
  next_attempt_slot: string | null;
  messages: ChatMessage[];
};

const REASONS = [
  { value: "CUSTOMER_NOT_REACHABLE", label: "The courier couldn't reach me" },
  { value: "ADDRESS_ISSUE", label: "The courier couldn't find my address" },
  { value: "FUTURE_DELIVERY_REQUESTED", label: "I asked for delivery on another day" },
  { value: "COD_NOT_READY", label: "I didn't have the cash ready" },
  { value: "CUSTOMER_REFUSED", label: "I refused the parcel" },
];

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "hi", label: "हिन्दी (Hindi)" },
  { value: "hinglish", label: "Hinglish" },
  { value: "ta", label: "தமிழ் (Tamil)" },
];

// WhatsApp-like colours, used only on this page (the brief asks for a WhatsApp-style chat).
const WA = { header: "#008069", wallpaper: "#efeae2", mine: "#d9fdd3", send: "#00a884" };

function subscribeToUrl(listener: () => void) {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
}

export default function CustomerChatPage() {
  const urlChat = useSyncExternalStore(
    subscribeToUrl,
    () => new URLSearchParams(window.location.search).get("c"),
    () => null,
  );
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const chatId = picked === undefined ? urlChat : picked;

  function open(id: string | null) {
    setPicked(id);
    window.history.replaceState(null, "", id ? `/chat?c=${id}` : "/chat");
  }

  return (
    <main className="flex min-h-screen justify-center bg-[#d1d7db] sm:py-6">
      <div className="flex h-[100dvh] w-full max-w-md flex-col overflow-hidden bg-white shadow-sm sm:h-[calc(100dvh-3rem)] sm:rounded-lg">
        {chatId ? <Chat id={chatId} onNew={() => open(null)} /> : <Start onStarted={open} />}
      </div>
    </main>
  );
}

function Start({ onStarted }: { onStarted: (id: string) => void }) {
  const [reason, setReason] = useState(REASONS[0].value);
  const [language, setLanguage] = useState("en");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const state = await api<ChatState>("/api/chat/start", { method: "POST", body: { reason_code: reason, language } });
      onStarted(state.conversation_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't start the chat. Try again.");
      setBusy(false);
    }
  }

  return (
    <>
      <header className="px-4 py-3 text-white" style={{ background: WA.header }}>
        <p className="font-semibold">Dellivery</p>
        <p className="text-xs text-white/80">Delivery help on chat</p>
      </header>
      <form onSubmit={start} className="flex flex-1 flex-col gap-5 overflow-y-auto p-5">
        <div>
          <h1 className="text-xl font-semibold text-[#111b21]">Play the customer</h1>
          <p className="mt-1 text-sm text-[#54656f]">
            Pick what went wrong with your delivery. We&apos;ll create a test parcel and the delivery assistant will message
            you, just like on WhatsApp.
          </p>
        </div>

        <fieldset className="space-y-2">
          <legend className="mb-1 text-sm font-medium text-[#111b21]">What happened?</legend>
          {REASONS.map((option) => (
            <label key={option.value} className="flex items-center gap-3 rounded-md border border-[#e9edef] px-3 py-2.5 text-sm">
              <input type="radio" name="reason" value={option.value} checked={reason === option.value} onChange={() => setReason(option.value)} />
              {option.label}
            </label>
          ))}
        </fieldset>

        <label className="text-sm font-medium text-[#111b21]">
          Language
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="mt-1 block w-full rounded-md border border-[#e9edef] bg-white px-3 py-2.5 text-sm font-normal"
          >
            {LANGUAGES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>

        {error && (
          <p role="alert" className="rounded-md bg-[#fde8e8] px-3 py-2 text-sm text-[#b42318]">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="rounded-full px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-60"
          style={{ background: WA.send }}
        >
          {busy ? "Starting… (can take a minute if the server was asleep)" : "Start chat"}
        </button>

        <p className="text-xs text-[#667781]">
          This is a demo on a test delivery system. Please don&apos;t type real personal details. Ops team?{" "}
          <Link href="/login" className="underline">
            Open the console
          </Link>{" "}
          to watch this chat live and take it over.
        </p>
      </form>
    </>
  );
}

function Chat({ id, onNew }: { id: string; onNew: () => void }) {
  const chat = usePolling(() => api<ChatState>(`/api/chat/${id}`), id, 4000);
  const [sent, setSent] = useState<ChatState | null>(null);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  // Show whichever copy is newer: the last poll or the reply to our own message.
  const polled = chat.stale ? null : chat.data;
  const state =
    sent && sent.conversation_id === id && (!polled || sent.messages.length >= polled.messages.length) ? sent : polled;
  const count = (state?.messages.length ?? 0) + (pending ? 1 : 0);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [count]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || pending) return;
    setDraft("");
    setPending(text);
    setError(null);
    try {
      setSent(await api<ChatState>(`/api/chat/${id}/messages`, { method: "POST", body: { text } }));
    } catch (err) {
      setDraft(text);
      setError(err instanceof ApiError ? err.message : "Message not sent. Try again.");
    } finally {
      setPending(null);
    }
  }

  if (!state) {
    return (
      <div className="flex flex-1 items-center justify-center p-6 text-sm text-[#54656f]">
        {chat.error ?? "Opening chat…"}
      </div>
    );
  }

  const brand = state.brand ?? "Your order";
  const ended = state.closed || state.opted_out;

  return (
    <>
      <header className="flex items-center gap-3 px-3 py-2.5 text-white" style={{ background: WA.header }}>
        <span aria-hidden className="flex h-10 w-10 items-center justify-center rounded-full bg-white/20 font-semibold">
          {brand.charAt(0)}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold">{brand} deliveries</p>
          <p className="truncate text-xs text-white/80">
            {state.handled_by === "agent" ? "Delivery desk is chatting" : "Delivery assistant"} · AWB {state.awb}
          </p>
        </div>
        <button type="button" onClick={onNew} className="rounded-full px-3 py-1 text-xs font-medium text-white hover:bg-white/15">
          New chat
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-3 py-4" style={{ background: WA.wallpaper }}>
        <p className="mx-auto mb-4 w-fit rounded-md bg-[#fff5c4] px-3 py-1.5 text-center text-xs text-[#54656f]">
          Demo chat on a test delivery system. Type STOP anytime to opt out.
        </p>
        <ol className="space-y-1.5">
          {state.messages.map((message) => (
            <Bubble key={message.id} message={message} />
          ))}
          {pending && (
            <Bubble message={{ id: "pending", sender: "customer", text: pending, sent_at: new Date().toISOString() }} pending />
          )}
        </ol>
        {state.handled_by === "agent" && !ended && (
          <p className="mx-auto mt-3 w-fit rounded-md bg-white/80 px-3 py-1 text-xs text-[#54656f]">
            A person from the delivery desk has joined the chat.
          </p>
        )}
        {state.next_attempt_date && (
          <p className="mx-auto mt-3 w-fit rounded-md bg-white/80 px-3 py-1 text-xs text-[#54656f]">
            Re-delivery booked: {formatDay(state.next_attempt_date)}, {state.next_attempt_slot}
          </p>
        )}
        <div ref={bottom} />
      </div>

      {error && (
        <p role="alert" className="bg-[#fde8e8] px-4 py-2 text-xs text-[#b42318]">
          {error}
        </p>
      )}

      {ended ? (
        <div className="flex items-center justify-between gap-3 border-t border-[#e9edef] bg-[#f0f2f5] px-4 py-3 text-sm text-[#54656f]">
          <span>{state.opted_out ? "You've opted out. No more messages will be sent." : "This chat has ended."}</span>
          <button type="button" onClick={onNew} className="rounded-full px-3 py-1.5 text-sm font-medium text-white" style={{ background: WA.send }}>
            New chat
          </button>
        </div>
      ) : (
        <form onSubmit={send} className="flex items-end gap-2 bg-[#f0f2f5] px-3 py-2.5">
          <label htmlFor="chat-message" className="sr-only">
            Message
          </label>
          <input
            id="chat-message"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={1000}
            autoComplete="off"
            placeholder="Type a message"
            className="flex-1 rounded-full border-none bg-white px-4 py-2.5 text-sm text-[#111b21] focus-visible:outline-2"
          />
          <button
            type="submit"
            disabled={!draft.trim() || Boolean(pending)}
            className="rounded-full px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
            style={{ background: WA.send }}
          >
            Send
          </button>
        </form>
      )}
    </>
  );
}

function Bubble({ message, pending }: { message: ChatMessage; pending?: boolean }) {
  const mine = message.sender === "customer";
  return (
    <li className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div
        className="max-w-[85%] rounded-lg px-2.5 py-1.5 text-sm text-[#111b21] shadow-[0_1px_0.5px_rgba(11,20,26,0.13)]"
        style={{ background: mine ? WA.mine : "#ffffff" }}
      >
        {message.sender === "agent" && <p className="text-xs font-semibold text-[#008069]">Delivery desk</p>}
        <p className="whitespace-pre-wrap">{message.text}</p>
        <p className="mt-0.5 text-right text-[11px] text-[#667781]">
          {pending ? "Sending…" : formatClock(message.sent_at)}
          {mine && !pending && <span aria-label="Delivered"> ✓✓</span>}
        </p>
      </div>
    </li>
  );
}
