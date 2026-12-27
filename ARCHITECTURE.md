# NDR Rescue AI — Architecture

How the system is built, what is stored, and the trade-offs behind it. For the problem and users see `docs/discovery.md`; for the observed TMS behaviour see `docs/tms-contract.md`.

## 1. System diagram

```mermaid
flowchart LR
    subgraph Vercel["Vercel (free)"]
        UI["Operations console<br/>Next.js 16"]
        WA["WhatsApp-style<br/>customer chat /chat"]
        RW["/api/*, /docs passed through<br/>to the backend"]
    end
    subgraph Render["Render web service (free, Singapore)"]
        API["FastAPI<br/>console · chat · eval API · health"]
        ENG["Conversation engine<br/>rules interpreter · policy · templates"]
        EXE["TMS executor<br/>outbox · idempotency · reconcile"]
        WRK["Background worker thread<br/>sync every 5 min · jobs every 30 s"]
        CLI["TMS client<br/>25 calls/min · retries · pagination"]
    end
    DB[("Neon Postgres (free, Singapore)<br/>cases · chats · outcomes · outbox · jobs · audit")]
    TMS["Dellivery TMS sandbox"]
    OPS(("NDR desk"))
    CUST(("Customer"))
    EVAL(("Evaluator"))

    OPS --> UI
    CUST --> WA
    WA -- "/api/chat/*" --> API
    UI -- "JSON + bearer token" --> API
    EVAL -- "POST /api/eval/*" --> RW --> API
    EVAL -.-> API
    API --> ENG --> EXE --> CLI --> TMS
    WRK --> CLI
    WRK --> ENG
    API --> DB
    ENG --> DB
    EXE --> DB
    WRK --> DB
```

The console's address (`…vercel.app`) passes `/api/*`, `/docs` and `/openapi.json` through to Render, so one live link serves both the console and the official eval API.

## 2. Components

| Component | Code | Responsibility |
|---|---|---|
| TMS client | `backend/app/tms/` | Bearer auth; `GET /v1/ndr` pagination (50 per page, follows `next_page`); a rolling 25-calls-per-60-s limiter shared by the whole process; up to 4 tries for reads and 3 for writes on 5xx, timeouts and 429, honouring `Retry-After` (capped at 120 s) or exponential backoff with jitter (1 s, 2 s, 4 s…, cap 30 s); maps 404/409/422 to typed errors; masks digits in logged paths |
| Idempotency and reconciliation | `tms/idempotency.py`, `tms/reconcile.py` | Stable key `ndr:{ndr_id}:{action}:{sha256(payload)[:16]}`. After a lost response (timeout or 5xx after sending), reads `GET /v1/shipments/{awb}` to decide whether the write already applied: `SUCCEEDED`, `RECONCILED` or `AMBIGUOUS` (retry later with the same key) |
| NDR intake | `services/sync.py`, `services/initiation.py` | Polls open NDRs, upserts shipments and cases (unique per data source, tenant and NDR id), sets the 30-minute deadline, logs each run (`sync_runs`) and call (`tms_calls`); then starts conversations for new cases, earliest deadline first |
| Conversation engine | `services/conversation_engine.py`, `agent/`, `policy/rules.py` | Detects language (English, Hindi, Hinglish, Tamil, Bangla, Telugu); interprets replies with deterministic rules; parses addresses locally; validates day, slot and pincode; picks a template; enforces STOP, the abuse close, the single reminder and the no-promise guard; commits one outcome per case |
| TMS executor | `services/tms_executor.py` | Outbox: saves and commits a `tms_writebacks` row *before* calling the TMS, sends with the row's idempotency key, mirrors the returned shipment summary, schedules retries (`WRITEBACK_RETRY` jobs, up to 8 attempts, then `DEAD` and the case goes to the desk) |
| Jobs and worker | `services/jobs.py`, `worker.py` | Postgres job queue (`FOR UPDATE SKIP LOCKED`): reminders, no-reply hand-offs, write-back retries. One in-process thread runs sync and initiation every 5 minutes and due jobs every 30 seconds |
| Eval API | `api/eval.py` | The official contract. Stores the evaluator's TMS key encrypted (Fernet), labelled by a hash; ingests that NDR from the evaluator's own tenant; replies only after any TMS write has finished |
| Customer chat | `api/chat.py`, `frontend/app/chat/` | The customer channel: a WhatsApp-style web chat. Starting a chat creates a real NDR in our sandbox tenant (`POST /v1/sandbox/ndr`, with an `Idempotency-Key`), ingests it and sends the bot's opening; replies run through the same engine and exactly-once write-backs; the page polls every 4 s, so operator messages appear after a takeover. Only our own tenant's simulated chats are reachable, and starts are capped at 20 per 10 minutes |
| Console API | `api/console.py` | Operator login (PBKDF2 hashes, signed 12-hour tokens), metrics, shipment list and filters, case detail, takeover, operator messages, hand back |
| Console UI | `frontend/` | Overview, Shipments with a chat panel, takeover; polls every 5–15 s while the tab is visible |
| Evaluation harness (G1) | `scripts/eval_harness.py` | Replays the 300 gold conversations through the real engine offline (HARNESS data source, simulated executor, local pincode checker, one rolled-back transaction) and scores action, day/slot, address fields, bad-pincode rejection and safety; prints anonymised failures and writes an aggregate-only report |
| Safety | `safety/` | PII masking (log filter on all handlers, masked message copies), salted phone hashes, STOP phrase list, forbidden-promise check |

## 3. Main flows

**Intake → first message.** The worker polls `GET /v1/ndr?status=open` page by page, then starts every new case: an opening template in the customer's preferred language (English if unknown), naming the brand and the valid options. A reminder job is queued for 60 minutes later.

**Reply → outcome.** Every inbound message is stored, masked and checked in this order: opted out or closed (stop, except a new STOP is still honoured), STOP, abuse, then interpretation. The interpreter proposes an action (re-attempt with day and slot, address, prepaid, RTO, clarify); the policy layer validates it (window today to +3 days IST, no Sundays, known slot, address has house number, landmark and a pincode the TMS reports as valid and serviceable). Only a valid proposal is committed.

**Outcome → TMS, exactly once.**
1. One committed outcome per case (partial unique index).
2. One write-back row per case and action (unique), with a unique idempotency key, committed before the HTTP call.
3. The same key is reused on every retry; the TMS returns the identical response for a repeated key.
4. After a lost response, the executor reads the shipment back before deciding to retry.
5. Only `data_source = TMS` cases ever write. Demo and test data are simulated.

**Eval API.** `POST /api/eval/conversations {awb, tms_api_key}` → fetch that NDR with the evaluator's key → reuse or start the conversation → `{conversation_id, messages:[{text}]}`. `POST …/{id}/messages {text}` locks the conversation row, runs the engine (including any TMS write, synchronously) and returns `{messages:[{text}]}`.

**Customer chat.** `POST /api/chat/start {reason_code, language}` → sandbox NDR created and ingested → opening message. `POST /api/chat/{id}/messages {text}` → engine (with any TMS write) → the whole chat. `GET /api/chat/{id}` returns the chat including operator messages. Moving to the real WhatsApp Business API would replace only this sending layer.

**Human takeover.** Takeover sets the conversation to `HUMAN`, assigns the operator, cancels the pending reminder and clears the attention flag. Operator messages are refused after STOP (409) or if they offer refunds, discounts or free delivery (422). Hand back returns the chat to the bot.

## 4. Data model

```mermaid
erDiagram
    shipments ||--o{ ndr_cases : has
    shipments ||--o{ shipment_events : timeline
    ndr_cases ||--o| conversations : has
    conversations ||--o{ messages : contains
    ndr_cases ||--o{ outcomes : proposes
    ndr_cases ||--o{ tms_writebacks : "outbox"
    outcomes ||--o{ tms_writebacks : anchors
    operators ||--o{ messages : sends
    conversations ||--o{ jobs : schedules
```

| Table | Holds | Key rules |
|---|---|---|
| `shipments` | AWB, brand, payment mode, COD amount, customer and address (PII, never sent to AI services), phone hash and last 4 digits, mirrored TMS status and next attempt | Unique (data source, tenant, AWB) |
| `ndr_cases` | One failed attempt: reason, attempt time, 30-min deadline, status, attention reason, first contact, resolved time | Unique (data source, tenant, NDR id); `data_source` is `TMS`, `DEMO` or `HARNESS` |
| `conversations` | Channel (simulated or eval API), mode (bot or human), stage, language, assigned operator | `reminder_count` between 0 and 1 |
| `messages` | Direction, sender (customer, bot, operator), original text, masked copy, template used | Ordered by a strictly increasing timestamp |
| `outcomes` | Proposed or committed outcome with a PII-free payload (date, slot, reason, mode) | At most one `COMMITTED` per case |
| `tms_writebacks` | The outbox: action, request body, idempotency key, status, attempts, last HTTP status, response digest | Unique (case, action) and unique key |
| `contact_preferences` | STOP list by salted phone hash | One row per phone hash |
| `jobs` | Reminders, hand-offs, write-back retries | Deduplication key; `SKIP LOCKED` claiming |
| `shipment_events` | Timeline: NDR received, messages, outcome, write attempts, takeover | Masked data only |
| `sync_runs`, `tms_calls` | Audit of every sync and TMS call (path, status, latency, retries) | Digits masked |
| `tenant_credentials` | Evaluator TMS keys, Fernet-encrypted | Labelled by a hash of the key, never the key |
| `operators` | Console users (PBKDF2 password hashes) | Unique email |
| `llm_calls` | Reserved for a future model fallback (token and cost accounting) | Unused in this build |

Schema changes go through Alembic migrations (`backend/alembic/versions/`).

## 5. Trade-offs

| Decision | Why | Cost |
|---|---|---|
| **Deterministic rules engine, no LLM in the loop** | Predictable, testable (202 tests; 85.2% on a held-out set before tuning, no wrong actions), zero per-message AI cost, and nothing leaves the system, so the "no PII in AI logs" rule holds by construction | Less flexible with unusual phrasing; unclear replies get a clarifying question instead of a guess. A masked LLM fallback (the model proposes, the same policy validates) is the planned next step |
| **Polling, not the webhook** | The kick-off confirmed the webhook drops events; polling every 5 minutes is reliable and keeps first contact well inside 30 minutes | Up to 5 minutes' delay; ~40 calls per full sync, within the rate budget |
| **Outbox before every TMS write** | A crash or timeout can never lose or duplicate a write; retries reuse the same key | One extra database write per action |
| **Synchronous writes in the eval API** | The contract says replies come after processing, including write-back, so the evaluator can check the TMS straight away | A slow TMS makes that reply slow (bounded by a 10 s client timeout, then a scheduled retry) |
| **One process: API plus worker thread** | Simple and fits the free tier; no separate queue service | The worker runs only while the service is awake |
| **Postgres as the job queue** | Jobs commit in the same transaction as the state that created them | Fine at pilot scale; a dedicated queue would be needed much higher up |
| **Masked PII in the console** | The demo login is public for judging, so it must never reveal customer details | Operators can't see full phone numbers; a real deployment would add role-based reveal |
| **30-min SLA counted from receipt** | Sandbox NDRs carry historical attempt times; counting from receipt measures what the system controls | Reported alongside the from-attempt figure |
| **Free hosting (Render + Neon + Vercel)** | Stays live until 31 Jan at no cost; Neon's free database doesn't expire | Render sleeps after 15 idle minutes, so the first request can take about a minute. No keep-alive pinger, because it would use up Neon's free compute hours |

## 6. Deployment

| Piece | Where | Notes |
|---|---|---|
| Console | Vercel, root `frontend/` | `NEXT_PUBLIC_API_BASE_URL` points at Render; rewrites pass `/api/*` through |
| Backend | Render web service, root `backend/` | Start: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`; health check `/api/health` |
| Database | Neon Postgres, Singapore | `postgres://` URLs are normalised to the psycopg driver automatically |

Secrets (TMS key, database URL, salts, encryption key) live only in the hosts' environment settings and local `.env` files, never in the repository. Every commit is scanned with `gitleaks git . --redact`.

## 7. What's next

1. Masked LLM fallback for replies the rules can't classify, with token cost per rescue tracked in `llm_calls`.
2. A held-out set of new conversations to measure the engine on phrasings it was not tuned on (the G1 harness already scores the 300 gold conversations).
3. A real messaging channel (WhatsApp Business), which also brings the true cost per rescued shipment.
4. Per-brand configuration (tone, slots, languages) and per-person operator accounts with role-based PII reveal.
