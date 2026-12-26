const IST = "Asia/Kolkata";

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: IST, day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
  }).format(new Date(value));
}

export function formatClock(value: string | null | undefined): string {
  if (!value) return "";
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" }).format(
    new Date(value),
  );
}

export function formatDay(value: string | null | undefined): string {
  if (!value) return "—";
  const [y, m, d] = value.split("-").map(Number);
  return new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(
    new Date(Date.UTC(y, m - 1, d)),
  );
}

export function timeAgo(value: string | null | undefined, now: number): string {
  if (!value) return "—";
  const minutes = Math.max(0, Math.round((now - new Date(value).getTime()) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

export function formatMinutes(value: number | null): string {
  if (value === null) return "—";
  if (value < 60) return `${Math.round(value)} min`;
  const hours = Math.floor(value / 60);
  return `${hours} h ${Math.round(value - hours * 60)} min`;
}

const WORDS: Record<string, string> = {
  CUSTOMER_NOT_REACHABLE: "Customer not reachable",
  ADDRESS_ISSUE: "Address issue",
  FUTURE_DELIVERY_REQUESTED: "Asked for later delivery",
  CUSTOMER_REFUSED: "Customer refused",
  COD_NOT_READY: "Cash not ready",
  OTHER: "Other",
  NEW: "Not contacted yet",
  NOT_CONTACTABLE: "No phone number",
  CONTACTED: "Contacted",
  REMINDED: "Reminder sent",
  ENGAGED: "In conversation",
  OUTCOME_COMMITTED: "Outcome agreed",
  SYNCED: "Saved in TMS",
  WRITEBACK_FAILED: "TMS update failed",
  NO_RESPONSE: "No reply",
  CLOSED_ABUSIVE: "Closed (abusive)",
  ESCALATED: "Escalated",
  OPTED_OUT: "Opted out (STOP)",
  ESCALATED_HUMAN: "Asked for a person",
  ESCALATED_COMPLAINT: "Complaint",
  PINCODE_UNRESOLVED: "Pincode not serviceable",
  OPT_OUT_SYNC_FAILED: "Opt-out not saved in TMS",
  AI_FALLBACK: "Bot unsure",
  RESCHEDULE: "Re-delivery booked",
  ADDRESS_UPDATE: "Address corrected",
  PREPAID_SWITCH: "Switched to prepaid",
  RTO: "Return to seller",
  REATTEMPT: "Re-attempt",
  ADDRESS: "Address",
  PAYMENT_MODE: "Payment mode",
  OPT_OUT: "Opt-out",
  SUCCEEDED: "Saved",
  RETRY_SCHEDULED: "Retrying",
  FAILED: "Failed",
  DEAD: "Gave up",
  PENDING: "Queued",
  IN_FLIGHT: "Sending",
  SIMULATED: "Simulated",
  en: "English",
  hi: "Hindi",
  hinglish: "Hinglish",
  ta: "Tamil",
  bn: "Bangla",
  te: "Telugu",
};

export function label(value: string | null | undefined): string {
  if (!value) return "—";
  return WORDS[value] ?? value.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

export const STATUS_OPTIONS = [
  "NEW", "CONTACTED", "REMINDED", "ENGAGED", "SYNCED", "WRITEBACK_FAILED", "NO_RESPONSE",
  "ESCALATED", "OPTED_OUT", "CLOSED_ABUSIVE", "NOT_CONTACTABLE",
];

export const REASON_OPTIONS = [
  "CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY", "OTHER",
];

export type Tone = "good" | "warn" | "bad" | "info" | "quiet";

export function statusTone(status: string): Tone {
  if (status === "SYNCED") return "good";
  if (["WRITEBACK_FAILED", "CLOSED_ABUSIVE"].includes(status)) return "bad";
  if (["NO_RESPONSE", "ESCALATED"].includes(status)) return "warn";
  if (["CONTACTED", "REMINDED", "ENGAGED", "OUTCOME_COMMITTED"].includes(status)) return "info";
  return "quiet";
}