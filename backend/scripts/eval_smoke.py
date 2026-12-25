"""Live smoke test of the eval API against the real TMS sandbox, using OUR sandbox key. Prints no customer data.

Usage (backend running with EVAL_API_ENABLED=true):
    python -m scripts.eval_smoke                         # local server at http://localhost:8000
    python -m scripts.eval_smoke https://your-app.onrender.com
Note: this makes ONE real re-attempt write in our own sandbox tenant.
"""
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from app.config import get_settings
from app.services.runtime import make_tms_client


def main() -> None:
    settings = get_settings()
    base_url = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8000"

    with make_tms_client(settings) as tms:
        page = tms.list_ndrs(status="open", page=1, per_page=50)
    target = next(
        (r for r in page.data if r.reason_code in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED")),
        page.data[0],
    )
    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    reply_text = "monday evening" if tomorrow.weekday() == 6 else "tomorrow evening"  # never ask for a Sunday
    print(f"AWB: {target.awb} | reason: {target.reason_code}")

    with httpx.Client(base_url=base_url, timeout=90) as api:
        created = api.post("/api/eval/conversations", json={"awb": target.awb, "tms_api_key": settings.tms_api_key})
        print("create status:", created.status_code)
        if created.status_code != 200:
            print("detail:", created.json().get("detail"))
            return
        body = created.json()
        print("response keys:", sorted(body))
        print("opening:", [m["text"] for m in body["messages"]])

        sent = api.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": reply_text})
        print(f"customer says: {reply_text!r} -> status {sent.status_code}")
        if sent.status_code != 200:
            print("detail:", sent.json().get("detail"))
            return
        print("reply:", [m["text"] for m in sent.json()["messages"]])

    with make_tms_client(settings) as tms:
        shipment = tms.get_shipment(target.awb)
    print("TMS now shows next_attempt:",
          f"{shipment.next_attempt.date} {shipment.next_attempt.slot}" if shipment.next_attempt else None)


if __name__ == "__main__":
    main()