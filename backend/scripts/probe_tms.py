import json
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
        if not val:
            return "list(len=0)"
        return [f"len={len(val)}", shape(val[0])]
    if isinstance(val, dict):
        return {k: shape(v) for k, v in val.items()}
    return type(val).__name__

def show_response(label: str, r: httpx.Response):
    print(f"\n=== {label} ===")
    print(f"status: {r.status_code}")
    interesting = {
        k: v for k, v in r.headers.items()
        if k.lower() in {"content-type", "retry-after"} or "rate" in k.lower()
    }
    if interesting:
        print(f"headers: {interesting}")
    try:
        data = r.json()
        print(json.dumps(shape(data), indent=2))
        return data
    except Exception:
        print(f"non-json body length: {len(r.text)}")
        return None

def main():
    env = load_env(Path(__file__).resolve().parents[1] / ".env")
    base_url = env["TMS_BASE_URL"].rstrip("/")
    headers = {"Authorization": f"Bearer {env['TMS_API_KEY']}"}

    with httpx.Client(base_url=base_url, headers=headers, timeout=15.0) as client:
        ndr_data = show_response(
            "GET /v1/ndr?status=open&page=1&per_page=2",
            client.get("/v1/ndr", params={"status": "open", "page": 1, "per_page": 2}),
        )

        # Pick first item dynamically without assuming the top-level list key
        items = []
        if isinstance(ndr_data, list):
            items = ndr_data
        elif isinstance(ndr_data, dict):
            for v in ndr_data.values():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    items = v
                    break

        if items:
            first = items[0]
            awb = first.get("awb")
            pincode = (first.get("address") or {}).get("pincode")
            if awb:
                show_response(
                    "GET /v1/shipments/{awb}",
                    client.get(f"/v1/shipments/{awb}"),
                )
            if pincode:
                show_response(
                    "GET /v1/pincodes/{valid_pincode}",
                    client.get(f"/v1/pincodes/{pincode}"),
                )
        else:
            print("\nNo items found in NDR response; skipping awb/pincode probes.")

        show_response(
            "GET /v1/pincodes/99999 (invalid)",
            client.get("/v1/pincodes/99999"),
        )
        show_response(
            "GET /v1/shipments/DOES_NOT_EXIST_000 (404)",
            client.get("/v1/shipments/DOES_NOT_EXIST_000"),
        )

if __name__ == "__main__":
    main()