# NDR Rescue AI — Discovery (M1)

**Client:** Dellivery, last-mile logistics for D2C brands · **Users:** NDR desk (Gurugram), Head of Last-Mile Ops, TMS team · **Date:** Dec 2026

## 1. The problem

About 18% of cash-on-delivery (COD) shipments fail at the first attempt (an NDR, "non-delivery report"). A 40-person desk calls customers from a spreadsheet and reaches about 35% of them, often after the courier has already marked the parcel for return (RTO). Each RTO costs the brand ₹150–200 in two-way freight, and brands are leaving over RTO rates. The TMS is slow and sometimes fails, and couriers are penalised when a re-attempt is booked twice (a vendor's retry did exactly that last quarter).

**What the pilot must do:** reach every NDR customer on chat within 30 minutes, in their language; fix what can be fixed (a new slot, a corrected address, paying online instead of cash); write the outcome into the TMS exactly once; let the desk watch and take over any chat; and show the ops head what was rescued.

## 2. Users and what they need

| User | Needs |
|---|---|
| Head of Last-Mile Ops (buyer) | Every conversation visible; contacted, resolved and rescued numbers; cost per rescue; no promises that brands bill back |
| NDR desk lead and agents | One queue of chats that need a person (no reply, abuse, failures); full history before taking over |
| TMS engineer | Stay under 30 requests/min, retry 500s carefully, `Idempotency-Key` on every write, use the pincode endpoint |
| Legal | No customer phone numbers or addresses in third-party AI logs; STOP honoured through the opt-out endpoint |
| Customers | Short messages in English, Hindi (Devanagari), Hinglish (Roman) or Tamil; simple options; a way to stop |
| Couriers | One clear instruction per shipment, never a double booking |

## 3. Workflow

**Today:** NDR appears in the TMS → desk calls from a spreadsheet → ~35% reached, often too late → outcomes typed into the TMS by hand → the rest return to the seller.

**With NDR Rescue:** the TMS NDR feed is polled every 5 minutes (the webhook is known to drop events) → the first message goes out within 30 minutes in the customer's language → the bot understands the reply and proposes an outcome → deterministic business rules validate it → the outcome is written to the TMS once, with an idempotency key → no reply after one reminder, abuse, or a failed write goes to the desk's "Needs a person" queue, where an operator can take over.

**Recovery playbook (confirmed in the kick-off):**

| Situation | What the bot does | TMS action |
|---|---|---|
| Not reachable / wants a later day | Offer a day (today to +3 days, IST, no Sundays) and slot (morning, afternoon, evening) | `POST /reattempt` |
| Address issue | Collect house number, landmark and pincode; check the pincode is valid and serviceable before writing | `GET /pincodes/{p}` then `POST /address` |
| Cash not ready | Offer to pay online; the TMS sends the payment link | `POST /payment-mode` (prepaid) |
| Refused / "never ordered" | One gentle check; if they insist, return it without arguing | `POST /rto` |
| STOP | Confirm once and never message again | `POST /opt-out` |
| Abuse | End politely and point to the desk; no write | — |
| Refund, discount, free delivery | Never promise; offer a re-attempt or return | — |
| No reply | One reminder, then hand to the desk | — |

## 4. Success metrics

**Client targets for the 4-week pilot:** RTO rate under 24% (baseline 31%), re-attempt success over 70%, median time to resolve under 2 hours, every customer reached within 30 minutes, cost per rescued shipment under ₹10.

**What this build measures live** (console Overview): contacted; contacted within 30 minutes of the NDR reaching us; resolved (an agreed outcome); rescued (re-delivery, address fix or prepaid switch confirmed written to the TMS); average resolution time.

**What we do not claim:** RTO-rate or delivery-success changes. Those need weeks of real delivery results, and the sandbox's simulated customers never reply, so live rescue rates come only from real evaluator conversations.

## 5. Scope

**In:** a WhatsApp-style web chat as the customer channel (the brief allows it); TMS client (pagination, rate limit, retries, idempotent writes, lost-response handling); NDR intake; deterministic conversation engine in English, Hindi, Hinglish and Tamil (plus Bangla and Telugu as extras); all five TMS write-backs; the official eval API; an operations console with takeover; PII masking, STOP and a no-promise guard.

**Out:** the real WhatsApp Business API or SMS (only the sending layer would change); voice calls; refunds or payments; courier routing; per-person accounts and roles (one demo operator).

## 6. Assumptions and how we resolved unknowns

- **TMS behaviour** was observed on the sandbox before coding (shapes only, no customer data): pagination envelope, the 422 for unserviceable pincodes, the 409 for RTO after a re-attempt, and identical responses for a repeated `Idempotency-Key`. See `docs/tms-contract.md`.
- **Reminder after 60 minutes, hand-off 60 minutes later:** fits the under-2-hour target; both are settings.
- **30-minute clock:** sandbox NDRs carry historical attempt times, so the console counts from when the NDR reaches our system (the from-attempt figure is also reported by the API).
- **Opt-out is per phone number** across brands (safest reading; stored as a salted hash, never the number).
- **"Rescued"** means the rescue action was confirmed written to the TMS, since delivery results aren't available during the build.

## 7. Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Double-booked re-attempt | One committed outcome per case (database rule); outbox row saved before the call; the same `Idempotency-Key` on every retry; after a timeout, read the shipment back before retrying |
| Breaking the TMS | Client-side limit of 25 calls/min (under 30), honour `Retry-After`, capped exponential backoff with jitter |
| PII reaching AI services or logs | Addresses parsed locally; masking filter on all logs; no model calls in this build |
| Promising refunds or discounts | No such action exists; every outgoing message, bot or operator, passes a forbidden-promise check |
| Missing the 30-minute window | Polling every 5 minutes, templated first message, contact-time tracking on every case |
