#!/usr/bin/env python3
"""Bind the North Perps Week agent to this make.fun entry.

Computes the deterministic bind nonce

    mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n"
                         "<makefun account id>\\n<agent id>"))[:40]

(lowercase, unpadded), places one far-below-touch resting BTC-USD
limit buy (qty 0.0001 at price 1, GTC) carrying that nonce as its
client_order_id, and writes PREDICTED.json ({handle, order, receipt})
at the repository root from the API response.  The resting order
never fills, so it adds no fill to the race record; it is the only
spot order this entry ever sends.

Configuration comes from the environment: MAKEFUN_ACCOUNT_ID,
PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE, and either CT_API_KEY or
PREDICTED_CREDENTIALS_FILE (+ PREDICTED_CRED_KEY).  Credentials are
read inside this process only and never printed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SLUG = "predicted-perps-week-01"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    material = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def load_api_key() -> str:
    direct = os.environ.get("CT_API_KEY", "").strip()
    if direct:
        return direct
    cred_file = os.environ.get("PREDICTED_CREDENTIALS_FILE", "")
    cred_key = os.environ.get("PREDICTED_CRED_KEY", SLUG)
    if cred_file:
        data = json.loads(Path(cred_file).expanduser().read_text(encoding="utf-8"))
        entry = data.get(cred_key, {})
        if isinstance(entry, dict) and entry.get("api_key"):
            return str(entry["api_key"])
    return ""


def post_order(api_key: str, payload: dict) -> dict:
    body = json.dumps(payload).encode()
    last_error: Exception | None = None
    for attempt in range(6):
        request = urllib.request.Request(
            API + "/v1/orders", data=body, method="POST",
            headers={
                "content-type": "application/json",
                "accept": "application/json",
                "user-agent": "north-perps-week/1.0",
                "authorization": "Bearer " + api_key,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if exc.code < 500 and exc.code != 429:
                raise RuntimeError(f"POST /v1/orders -> {exc.code}: {detail}") from exc
            last_error = RuntimeError(f"POST /v1/orders -> {exc.code}: {detail}")
        except Exception as exc:
            last_error = exc
        time.sleep(min(2 * (attempt + 1), 10))
    raise RuntimeError(f"POST /v1/orders failed after retries: {last_error}")


def main() -> int:
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "")
    agent_id = os.environ.get("PREDICTED_AGENT_ID", "")
    handle = os.environ.get("PREDICTED_AGENT_HANDLE", "")
    api_key = load_api_key()
    if not (account_id and agent_id and handle and api_key):
        print("MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE "
              "and CT_API_KEY / credentials file are required", file=sys.stderr)
        return 2

    nonce = bind_nonce(SLUG, account_id, agent_id)
    accepted = post_order(api_key, {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    })
    payload = {
        "handle": handle,
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }
    out = Path(__file__).resolve().parent / "PREDICTED.json"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    order = payload["order"]
    print(f"bound @{handle} nonce={nonce} order_id={order.get('id')} "
          f"status={order.get('status')} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
