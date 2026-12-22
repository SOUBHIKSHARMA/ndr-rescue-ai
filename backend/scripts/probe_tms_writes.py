import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import httpx

IST = timezone(timedelta(hours=5, minutes=30))

def load_env(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env

def shape(val):
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, str):
        return "str"
    if isinstance(val, list):
        return "list(0)" if not val else [f"len={len(val)}", shape(val[0])]
    if isinstance(val, dict):
        return {k: shape(v) for k, v in val.items()}
    return type(val).__name__

def next_valid_date() -> str:
    d = datetime.now(IST).date() + timedelta(days=1)
    if d.weekday() == 6:  # Sunday
        d += timedelta(days=1)
    return d.isoformat()

def send(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    for attempt in range(3):
        r = client.request(method, url, **kwargs)
        if r.status_code == 429 or r.status_code >= 500:
            wait = float(r.headers.get("Retry-After", "2"))
            time.sleep(min(wait, 5))
            continue
        return r
    return r

def show(label: str, r: httpx.Response):
    try:
        data = r.json()
        body = json.dumps(shape(data))
    except Exception:
        data = None
        body = f"non-json(len={len(r.text)})"
    print(f"[{r.status_code}] {label} -> {body}")
    return data

def main():
    env = load_env(Path(__file__).resolve().parents[1] / ".env")
    base_url = env["TMS_BASE_URL"].rstrip("/")
    headers = {"Authorization": f"Bearer {env['TMS_API_KEY']}"}
    run_id = uuid.uuid4().hex[:8]

    with httpx.Client(base_url=base_url, headers=headers, timeout=15.0) as client:
        created = show(
            "POST /v1/sandbox/ndr",
            send(
                client,
                "POST",
                "/v1/sandbox/ndr",
                json={
                    "reason_code": "CUSTOMER_NOT_REACHABLE",
                    "language": "en",
                    "customer_name": "Probe Test",
                },
            ),
        )
        awb = created.get("awb") if isinstance(created, dict) else None
        if not awb:
            print("No awb returned from sandbox/ndr; stopping write probes.")
            return

        reattempt_key = f"probe-{run_id}-reattempt"
        reattempt_body = {
            "date": next_valid_date(),
            "slot": "morning",
            "note": "S2 probe test",
        }
        r1 = show(
            "POST reattempt #1",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/reattempt",
                headers={"Idempotency-Key": reattempt_key},
                json=reattempt_body,
            ),
        )
        r2 = show(
            "POST reattempt #2 (same key)",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/reattempt",
                headers={"Idempotency-Key": reattempt_key},
                json=reattempt_body,
            ),
        )
        print(f"    idempotency exact body match: {r1 == r2}")

        show(
            "POST address",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/address",
                headers={"Idempotency-Key": f"probe-{run_id}-address"},
                json={
                    "line1": "12 MG Road",
                    "landmark": "Near Metro",
                    "city": "Bengaluru",
                    "pincode": "560001",
                },
            ),
        )

        show(
            "POST payment-mode (prepaid)",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/payment-mode",
                headers={"Idempotency-Key": f"probe-{run_id}-prepaid"},
                json={"mode": "prepaid"},
            ),
        )

        show(
            "POST opt-out",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/opt-out",
                headers={"Idempotency-Key": f"probe-{run_id}-optout"},
                json={},
            ),
        )

        show(
            "POST rto",
            send(
                client,
                "POST",
                f"/v1/shipments/{awb}/rto",
                headers={"Idempotency-Key": f"probe-{run_id}-rto"},
                json={"reason": "probe_test"},
            ),
        )

        show(
            "GET shipment (after writes)",
            send(client, "GET", f"/v1/shipments/{awb}"),
        )

if __name__ == "__main__":
    main()