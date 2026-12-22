# NDR Rescue AI

AI-assisted delivery recovery for failed deliveries (NDRs). It contacts customers in English, Hindi, Hinglish and Tamil, captures a structured outcome, validates it against business rules, and writes it back to the TMS exactly once. Built for Dellivery's NDR pilot (FDE Round 2).

## Status
Work in progress. Stage S1 (project scaffold) complete.

## Local setup (Windows 11, PowerShell)
Backend:

    cd backend
    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    Copy-Item .env.example .env
    python -m uvicorn app.main:app --reload --port 8000

Frontend:

    cd frontend
    Copy-Item .env.example .env.local
    npm.cmd install
    npm.cmd run dev

Health check: http://localhost:8000/api/health
Console: http://localhost:3000

## Feature status
| Feature | Status |
|---|---|
| Backend health endpoint + console scaffold | Done (S1) |
| TMS integration (pagination, rate limit, retries, idempotency, lost-response handling) | Planned |
| Conversation agent (English, Hindi, Hinglish, Tamil) | Planned |
| Write-back + per-shipment timeline | Planned |
| Operations console (shipments, conversations, takeover, metrics) | Planned |
| Evaluation API (/api/eval/*) | Planned |
| Evaluation harness (300 conversations) | Planned |

## Test log
| Date | Stage | Test | Result |
|---|---|---|---|
| 2026-12-22 | S1 | pytest: GET /api/health returns status ok | Pass |
| 2026-12-22 | S1 | Manual: console at localhost:3000 shows live backend status (ok, v0.1.0, local) | Pass |

## AI usage log
| Date | Tool | Used for | Human verification |
|---|---|---|---|
| 2026-12-21 | Claude (Anthropic) | Discovery, architecture and plan drafts | Reviewed and revised |
| 2026-12-22 | Claude (Anthropic) | S1 scaffold code and setup commands | Run and tested locally |

## Data and privacy
Pilot data contains customer PII. It is kept only in backend/data/ (git-ignored), is never committed, and is never sent to third-party AI services. Secrets live only in local .env files, which are git-ignored.