"use client";

import { useSyncExternalStore } from "react";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

const TOKEN_KEY = "ndr_console_token";
const NAME_KEY = "ndr_console_operator";
const listeners = new Set<() => void>();
let memoryToken: string | null = null; // fallback when the browser blocks localStorage

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function notify() {
  listeners.forEach((listener) => listener());
}

export function saveSession(token: string, operatorName: string) {
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
    window.localStorage.setItem(NAME_KEY, operatorName);
  } catch {
    /* storage blocked: the session lasts until the tab closes */
  }
  memoryToken = token;
  notify();
}

export function clearSession() {
  try {
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(NAME_KEY);
  } catch {
    /* ignore */
  }
  memoryToken = null;
  notify();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const onStorage = () => listener();
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

/** undefined = not known yet (server render / hydration), null = logged out, string = token. */
export function useToken(): string | null | undefined {
  return useSyncExternalStore(
    subscribe,
    () => readStorage(TOKEN_KEY) ?? memoryToken,
    () => undefined,
  );
}

export function useOperatorName(): string | null {
  return useSyncExternalStore(subscribe, () => readStorage(NAME_KEY), () => null);
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const token = readStorage(TOKEN_KEY) ?? memoryToken;
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: options.method ?? "GET",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. If it was asleep, it can take about a minute to wake up.");
  }
  if (response.status === 401 && token) {
    clearSession();
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") detail = data.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

// ---------------------------------------------------------------- response types (match app/api/console.py)

export type Metrics = {
  scope: string;
  total_cases: number;
  contacted: number;
  contacted_pct: number;
  contacted_within_sla: number;
  sla_pct: number;
  sla_from_attempt_pct: number;
  resolved: number;
  resolved_pct: number;
  rescued: number;
  rescued_pct: number;
  avg_resolution_minutes: number | null;
  needs_attention: number;
  human_active: number;
  by_status: Record<string, number>;
  by_outcome: Record<string, number>;
  generated_at: string;
};

export type ShipmentRow = {
  case_id: string;
  awb: string;
  brand: string | null;
  reason_code: string;
  status: string;
  attention_reason: string | null;
  mode: string | null;
  stage: string | null;
  language: string | null;
  outcome_type: string | null;
  next_attempt_date: string | null;
  next_attempt_slot: string | null;
  phone_masked: string | null;
  scope: string;
  attempted_at: string | null;
  first_contact_at: string | null;
  resolved_at: string | null;
  last_activity_at: string | null;
};

export type ShipmentPage = { items: ShipmentRow[]; page: number; per_page: number; total: number };

export type ChatMessage = {
  id: string;
  direction: string;
  sender: string;
  text: string;
  response_kind: string | null;
  created_at: string;
};

export type CaseDetail = {
  case_id: string;
  ndr_id: string;
  awb: string;
  brand: string | null;
  scope: string;
  reason_code: string;
  courier_remark: string | null;
  status: string;
  attention_reason: string | null;
  attempted_at: string | null;
  sla_deadline_at: string | null;
  first_contact_at: string | null;
  first_response_at: string | null;
  resolved_at: string | null;
  tms_status: string | null;
  payment_mode: string | null;
  cod_amount: number | null;
  next_attempt_date: string | null;
  next_attempt_slot: string | null;
  opted_out: boolean;
  customer_name_masked: string | null;
  phone_masked: string | null;
  city: string | null;
  pincode_masked: string | null;
  preferred_language: string | null;
  outcome_type: string | null;
  outcome_details: Record<string, string>;
  conversation: {
    id: string;
    channel: string;
    mode: string;
    stage: string;
    language: string | null;
    reminder_count: number;
    assigned_operator: string | null;
    messages: ChatMessage[];
  } | null;
  writebacks: {
    action: string;
    status: string;
    attempts: number;
    last_http_status: number | null;
    idempotency_key: string;
    created_at: string;
    completed_at: string | null;
  }[];
  timeline: { type: string; actor: string; data: Record<string, unknown> | null; occurred_at: string }[];
};