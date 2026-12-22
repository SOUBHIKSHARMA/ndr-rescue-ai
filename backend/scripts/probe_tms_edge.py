import uuid
from pathlib import Path
import httpx

def load_env(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env

def main():
    env = load_env(Path(__file__).resolve().parents[1] / ".env")
    headers = {"Authorization": f"Bearer {env['TMS_API_KEY']}"}
    run_id = uuid.uuid4().hex[:8]

    with httpx.Client(base_url=env["TMS_BASE_URL"].rstrip("/"), headers=headers, timeout=15.0) as c:
        created = c.post("/v1/sandbox/ndr", json={
            "reason_code": "ADDRESS_ISSUE",
            "language": "en",
            "customer_name": "Probe Edge",
        }).json()
        awb = created["awb"]
        real_pin = created["address"]["pincode"]

        # 1) Check why 560001 might have failed vs real_pin
        p560 = c.get("/v1/pincodes/560001").json()
        preal = c.get(f"/v1/pincodes/{real_pin}").json()
        print("pincode 560001:", {k: p560.get(k) for k in ("valid", "serviceable")})
        print("pincode from ndr:", {k: preal.get(k) for k in ("valid", "serviceable")})

        # 2) Try address with the NDR's own pincode
        r_addr = c.post(
            f"/v1/shipments/{awb}/address",
            headers={"Idempotency-Key": f"edge-{run_id}-addr"},
            json={
                "line1": "12 Sample Road",
                "landmark": "Near Park",
                "city": created["address"]["city"],
                "pincode": real_pin,
            },
        )
        print(f"address [{r_addr.status_code}]:",
              list(r_addr.json().keys()) if r_addr.status_code == 200 else r_addr.json().get("error", {}).get("code"))

        # 3) Try rto on this shipment (not opted out yet)
        r_rto = c.post(
            f"/v1/shipments/{awb}/rto",
            headers={"Idempotency-Key": f"edge-{run_id}-rto"},
            json={"reason": "probe_edge"},
        )
        rto_body = r_rto.json()
        print(f"rto [{r_rto.status_code}]:",
              {"status": rto_body.get("status"), "keys": list(rto_body.keys())}
              if r_rto.status_code == 200 else rto_body.get("error", {}).get("code"))

        # 4) Show only safe timeline event names & final shipment status
        ship = c.get(f"/v1/shipments/{awb}").json()
        print("final status:", ship.get("status"))
        print("timeline events:", [e.get("event") for e in ship.get("timeline", [])])

if __name__ == "__main__":
    main()