# NDR Rescue AI

AI-assisted recovery for failed cash-on-delivery shipments (NDRs) for Dellivery's pilot (FDE Round 2). When a delivery fails, it messages the customer within 30 minutes in English, Hindi, Hinglish or Tamil (plus Bangla and Telugu), agrees a fix (a new slot, a corrected address, paying online, or a return), writes it to the TMS exactly once, and gives the NDR desk a console to watch every chat and take over.

## Live

| What | Link |
|---|---|
| Console (and the eval API through the same address) | https://ndr-rescue-ai-inky.vercel.app |
| WhatsApp-style customer chat (play the customer) | https://ndr-rescue-ai-inky.vercel.app/chat |
| Backend API | https://ndr-rescue-ai.onrender.com |
| API docs | https://ndr-rescue-ai.onrender.com/docs (also `/docs` on the console address) |
| Health | https://ndr-rescue-ai.onrender.com/api/health |

Hosting is free (Render web service + Neon Postgres in Singapore, console on Vercel) and stays live until at least 31 Jan 2027. The free backend sleeps after 15 idle minutes, so **the first request after a quiet period can take about a minute**.

**Official eval API** (exact contract, enabled in production):
- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{conversation_id}/messages` with `{"text"}` → `{"messages": [{"text"}]}` (returned after any TMS write-back has finished)

## Test logins

| Where | Login | Notes |
|---|---|---|
| Console | `ops@ndr-rescue.demo` / `rescue-demo-2026` | Demo operator, created automatically at startup. Customer names, phones, addresses and pincodes are masked everywhere in the console |
| Customer chat | No login | Pick what went wrong and a language; a test delivery is created in our TMS sandbox and the bot messages you. Open the console alongside to watch the chat live and take it over |

## Feature status

| Requirement | What's built | Status |
|---|---|---|
| M1 Discovery | `docs/discovery.md` (problem, users, workflow, metrics, scope, assumptions, risks) | Done |
| M2 TMS integration | Pagination, 25-calls/min limiter (under the 30 limit), retries with backoff and `Retry-After`, `Idempotency-Key` on every write, lost-response reconciliation by reading the shipment back | Done |
| M3 Agent | Deterministic 6-language engine: openings by failure reason, day/slot within today to +3 days (no Sundays), address with house number, landmark and TMS-validated pincode, prepaid switch, RTO after one gentle check, one reminder then hand-off, abuse close, off-topic redirect | Done |
| M4 Write-back | Re-attempt, address, payment mode, RTO and opt-out written through an outbox, exactly once; shipment timeline | Done |
| M5 Console | Login, live shipment list with filters, conversation view, human takeover and hand back, metrics (contacted, resolved, rescued %, average resolution time, 30-min SLA) | Done |
| M6 Safety | PII masked in logs and the console, addresses never sent to AI services, STOP honoured (even during takeover or after a chat closed), no refunds/discounts/free delivery from the bot or operators | Done |
| Customer channel | WhatsApp-style web chat at `/chat`: creates a real sandbox NDR, chats through the same engine and write-backs, shows operator messages after takeover | Done |
| Official eval API | `/api/eval/*`, evaluator keys encrypted at rest, synchronous write-backs | Done |
| LLM fallback for unclear replies | Designed (model proposes, the same policy validates); not enabled | Not built |
| G2 per-brand configuration | — | Not built |
| G1 evaluation harness | `python -m scripts.eval_harness`: runs the 300 gold conversations from the pilot pack through the real engine **on the local machine** (simulated TMS, rolled-back transaction, anonymised failure output). Results in [docs/eval-results.md](docs/eval-results.md) | Done |
| Real WhatsApp Business API | The WhatsApp-style web chat is the channel (the brief allows it); going live on WhatsApp only swaps the sending layer | Out of scope |

## Bonus features (working live)

| Bonus | How to see it |
|---|---|
| Pincode serviceability check | In the customer chat pick "The courier couldn't find my address" and send an address with a 6-digit pincode. The bot calls the TMS pincode endpoint and writes the address only if the pincode is valid **and** serviceable; otherwise it asks for another pincode |
| Replies in Tamil or Hindi script | In the customer chat pick தமிழ் (Tamil) or हिन्दी (Hindi): the bot writes in Tamil script or Devanagari. Customers who reply in Roman-script Hindi get Hinglish |
| Outbound voice call for non-responders | Not built (needs a paid calling provider); non-responders get one reminder and then go to the desk's "Needs a person" queue |

Also beyond the brief: Bangla and Telugu; the WhatsApp-style customer chat; STOP honoured even during a human takeover or after a chat has closed; one live link that serves the console, the eval API and the API docs.

## Evaluation (G1)

| Run | Overall | Notes |
|---|---|---|
| First run of the harness (before tuning) | 205/300 (68.3%) | Weak on addresses (20%), returns (0%), off-topic redirects (22%) |
| After two rounds of rule fixes driven by the anonymised failures | 300/300 (100%) | All 9 actions, all 4 languages, every slot/day/address field, 11/11 bad pincodes rejected, 0 forbidden promises. Tuned on this set |
| **Held-out set**: 61 new conversations written separately (`backend/eval/holdout_conversations.jsonl`), scored **before** any rule changes | **52/61 (85.2%)** | The honest "unseen" number. None of the 9 misses took a wrong action: the bot asked a clarifying question or redirected. Misses: clock times ("after 5 pm", "from 9 to 12"), "tmrw", Tamil weekday names, "I'll transfer the money", "Yes, I'm sure", two opt-out phrasings |
| Held-out set after fixing those patterns | 61/61 (100%) | Now tuned on it too. The fixes also caught an old bug: "Thurs**day after** 5 pm" matched "day after (tomorrow)" and booked Wednesday; dates now match whole words only |

**Read the 100% figures carefully:** each set was tuned on after its first run, so 100% is accuracy on known patterns. The best estimate for unseen conversations is the held-out first run, **85.2%**, with no wrong actions. Run it with `python -m scripts.eval_harness --data eval/holdout_conversations.jsonl`. Every fixed phrasing is kept as a regression test (`tests/test_agent_phrasings.py`). AI cost per rescued shipment is ₹0.00 because the engine makes no model calls; messaging-channel cost is not included. The pilot data stays in git-ignored `backend/data/` and never leaves the machine.

## Console metrics (definitions)

- **Contacted:** cases where the first message was sent.
- **Resolved:** contacted cases with an agreed outcome (re-delivery, address fix, prepaid, return or STOP). No-reply, abusive and escalated chats are hand-offs, not resolutions.
- **Rescued:** cases whose re-delivery, address correction or prepaid switch was confirmed written to the TMS. Rescued % = rescued ÷ contacted.
- **Average resolution time:** first message → agreed outcome.
- **Contacted within 30 minutes:** counted from when the NDR reached our system (sandbox NDRs carry historical attempt times). The from-attempt figure is also returned by `GET /api/console/metrics` as `sla_from_attempt_pct`.

The sandbox's simulated customers never reply, so **"Our sandbox"** shows mostly no-reply hand-offs; **"Evaluator chats"** shows real end-to-end conversations.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for the diagram, data model and trade-offs, and `docs/tms-contract.md` for the TMS behaviour observed on the sandbox.

## Local setup (Windows 11, PowerShell)

Prerequisites: Python 3.12, Node.js LTS, PostgreSQL (17 or 18).

Database: create a PostgreSQL user and database for the app, then set `DATABASE_URL` in `backend/.env` (see `backend/.env.example`).

Backend:

    cd backend
    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    Copy-Item .env.example .env        # then fill in real values (never commit .env)
    python -m alembic upgrade head     # creates the database tables
    python -m pytest -q                # 202 tests
    python -m uvicorn app.main:app --reload --port 8000

Frontend:

    cd frontend
    Copy-Item .env.example .env.local
    npm.cmd install
    npm.cmd run dev

Health check: http://localhost:8000/api/health · Console: http://localhost:3000 (log in with the demo operator above).

`backend/.env.example` lists every setting. `APP_ENCRYPTION_KEY` (a Fernet key) is required for the eval API and the console; `WORKER_ENABLED=true` turns on the 5-minute sync and the reminder/retry jobs.

## Deployment

| Piece | Host | Settings |
|---|---|---|
| Backend | Render web service (free), root `backend` | Build `pip install -r requirements.txt`; start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`; health check `/api/health`; env vars as in `.env.example` with `EVAL_API_ENABLED=true`, `WORKER_ENABLED=true`, `INITIATE_BATCH_SIZE=2000` |
| Database | Neon Postgres (free, no expiry) | Direct (non-pooled) connection string as `DATABASE_URL` |
| Console | Vercel (free), root `frontend` | `NEXT_PUBLIC_API_BASE_URL=https://ndr-rescue-ai.onrender.com`; the console address must be listed in the backend's `CORS_ORIGINS` |

## Data and privacy
Pilot data contains customer PII. It is kept only in `backend/data/` (git-ignored), is never committed, and is never sent to third-party AI services; only aggregate statistics were used during discovery. Secrets live only in local `.env` files and the hosts' environment settings. Every commit is scanned with `gitleaks git . --redact`. TMS probe output records field names and types only, never values.
