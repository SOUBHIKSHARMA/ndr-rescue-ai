# TMS Sandbox Contract (Verified by S2 Probe)

> Observed on 22 Dec 2026 against `https://d2fx6o52qv8n2b.cloudfront.net`.
> Contains **keys, types, and non-PII status/event names only**.

## Auth & Limits
- Header: `Authorization: Bearer <TMS_API_KEY>`
- Rate limit: 30 req/min per key (`429` + `Retry-After`)
- Idempotency: `Idempotency-Key` header on writes. Verified on `POST /v1/shipments/{awb}/reattempt` — repeating the same key returned `200` with an **exact body match**.

## Endpoints

### `POST /v1/sandbox/tenants`
- Request: `{ "name": "str" }`
- Response `200`: `{ "tenant_id": "str", "api_key": "str", "ndr_events": "int" }` (created `2000` events)

### `POST /v1/sandbox/ndr`
- Request: `{ "reason_code": "str", "language": "str", "customer_name": "str" }`
- Response `201`: same shape as an item in `GET /v1/ndr`

### `GET /v1/ndr?status=open&page=1&per_page=N`
- Response `200`:
  - `data`: list of NDR objects
  - `per_page`: `int`
  - `total`: `int`
  - `next_page`: `int` (null at end per docs)
- Item shape:
  - `ndr_id`: `str`
  - `awb`: `str`
  - `brand`: `str`
  - `reason_code`: `str`
  - `courier_remark`: `str`
  - `attempt_no`: `int`
  - `attempted_at`: `str`
  - `payment_mode`: `str`
  - `cod_amount`: `int`
  - `customer`: `{ "name": "str", "phone": "str", "preferred_language": "str|null" }`
  - `address`: `{ "line1": "str", "city": "str", "pincode": "str" }`
  - `items`: `[{ "sku": "str", "name": "str", "qty": "int" }]`

### `GET /v1/shipments/{awb}`
- Response `200`:
  - `awb`, `brand`, `status`, `payment_mode`: `str`
  - `cod_amount`: `int`
  - `address`: `{ "line1": "str", "city": "str", "pincode": "str" }`
  - `next_attempt`: `null` initially; `{ "date": "str", "slot": "str" }` after reattempt
  - `opted_out`: `bool`
  - `payment_link`: present as `str` after prepaid conversion
  - `timeline`: `[{ "at": "str", "event": "str", "detail": "str" }]`
- Observed timeline event names: `DELIVERY_FAILED`, `ADDRESS_UPDATED`, `RTO_CONFIRMED`
- Observed shipment status after RTO: `RTO_CONFIRMED`

### `GET /v1/pincodes/{pincode}`
- Returns **`200` for both valid and invalid pincodes** (e.g. `99999`).
- Response `200`: `{ "pincode": "str", "valid": "bool", "serviceable": "bool" }`
- Must check `valid` **and** `serviceable`, not just HTTP status.
- Verified: `560001` returned `valid: true, serviceable: false`; NDR's own pincode returned `valid: true, serviceable: true`.

### Shipment Write Endpoints
All successful writes (`200`) return the same shipment summary shape:
`{ "awb": "str", "status": "str", "next_attempt": "null|{date,slot}", "address": "{line1,city,pincode}", "payment_mode": "str", "payment_link": "null|str", "opted_out": "bool" }`

- `POST /v1/shipments/{awb}/reattempt` — `200`; duplicate `Idempotency-Key` returns exact same body (`200`)
- `POST /v1/shipments/{awb}/address` — `200` on serviceable pincode; **`422`** when unserviceable
- `POST /v1/shipments/{awb}/payment-mode` (`{"mode": "prepaid"}`) — `200`; populates `payment_link` (`str`)
- `POST /v1/shipments/{awb}/opt-out` (`{}`) — `200`
- `POST /v1/shipments/{awb}/rto` (`{"reason": "..."}`) — `200` (`status: RTO_CONFIRMED`); **`409`** if shipment state conflicts

### Error Shape
Observed on `404`, `409`, and `422`:
`{ "error": { "code": "str", "message": "str" } }`