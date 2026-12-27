#!/usr/bin/env python3
"""North Perps Week: a gentle long/flat crypto-perps bot for predicted.gg.

Strategy in one paragraph
-------------------------
The race is scored by MPPM at gamma=10, which punishes variance hard,
and a single liquidation scores the floor.  So this bot keeps its
total perpetual notional around 1.8% of the ~$100k paper equity
(never above ~2.5%), uses no leverage in any practical sense, never
shorts, and only holds a symbol while a slow EMA trend filter says
the recent drift is up.  When the trend filter turns down the bot
sells back to flat and waits.  Hourly funding on a position this
small is noise either way.

Mechanics
---------
* Instruments: BTC/ETH/SOL perpetuals on Hyperliquid naming
  (``<BASE>-PERP.HYPERLIQUID``), always sent with
  ``asset_class="crypto"``.  No spot order is ever sent by this bot.
* Prices: Coinbase's public spot endpoint (no key needed); perp
  mids track spot closely enough for sizing and the trend filter.
* Tagging: every race order carries ``client_order_id`` of the form
  ``mf1.<commit8>.<n>`` where ``n`` comes from a persistent counter
  file, so restarts never reuse an id.
* Modes: ``seed`` places the opening ladder (12 small buys) and
  exits; ``strategy`` loops forever, one tick every
  ``POLL_INTERVAL_SEC`` seconds (default 600).

Credentials come from ``CT_API_KEY`` or from a JSON credentials file
(``PREDICTED_CREDENTIALS_FILE`` + ``PREDICTED_CRED_KEY``); they are
read inside this process only and never printed or committed.
Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
COINBASE_SPOT = "https://api.coinbase.com/v2/prices/{base}-USD/spot"

# symbol -> (base asset, target long notional USD, qty decimals).
# Decimals match each perp's qty increment (BTC 0.00001, ETH 0.0001,
# SOL 0.01); formatting qty to that precision keeps orders valid.
BOOK = {
    "BTC-PERP.HYPERLIQUID": ("BTC", 880.0, 5),
    "ETH-PERP.HYPERLIQUID": ("ETH", 560.0, 4),
    "SOL-PERP.HYPERLIQUID": ("SOL", 360.0, 2),
}
MAX_TOTAL_NOTIONAL = 2500.0
SEED_ROUNDS = 4
MIN_TRADE_USD = 60.0
HISTORY_KEEP = 96


def log(message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def load_api_key() -> str:
    direct = os.environ.get("CT_API_KEY", "").strip()
    if direct:
        return direct
    cred_file = os.environ.get("PREDICTED_CREDENTIALS_FILE", "")
    cred_key = os.environ.get("PREDICTED_CRED_KEY", "predicted-perps-week-01")
    if cred_file:
        data = json.loads(Path(cred_file).expanduser().read_text(encoding="utf-8"))
        entry = data.get(cred_key, {})
        if isinstance(entry, dict) and entry.get("api_key"):
            return str(entry["api_key"])
    return ""


class Venue:
    """Minimal predicted.gg client with retries (the API drops
    connections intermittently, so every call is retried)."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        body = json.dumps(payload).encode() if payload is not None else None
        last_error: Exception | None = None
        for attempt in range(6):
            request = urllib.request.Request(
                API + path,
                data=body,
                method=method,
                headers={
                    "content-type": "application/json",
                    "accept": "application/json",
                    "user-agent": "north-perps-week/1.0",
                    "authorization": "Bearer " + self._api_key,
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                if exc.code < 500 and exc.code != 429:
                    raise RuntimeError(f"{method} {path} -> {exc.code}: {detail}") from exc
                last_error = RuntimeError(f"{method} {path} -> {exc.code}: {detail}")
            except Exception as exc:  # RemoteDisconnected, timeouts, ...
                last_error = exc
            time.sleep(min(2 * (attempt + 1), 10))
        raise RuntimeError(f"{method} {path} failed after retries: {last_error}")

    def account(self) -> dict:
        return self.call("GET", "/v1/account")

    def positions(self) -> dict[str, dict]:
        doc = self.call("GET", "/v1/positions")
        items = doc.get("items") or doc.get("positions") or []
        return {str(p.get("symbol")): p for p in items if p.get("symbol")}

    def market_order(self, client_id: str, symbol: str, side: str, qty: float,
                     decimals: int) -> dict:
        return self.call("POST", "/v1/orders", {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": f"{qty:.{decimals}f}",
            "time_in_force": "gtc",
        })


def perp_equity(account: dict) -> float:
    for domain in account.get("domains", []):
        if domain.get("domain") == "crypto_perp":
            return float(domain.get("domain_equity") or 0)
    return float(account.get("equity") or account.get("cash") or 0)


def held_qty(position: dict | None) -> float:
    if not position:
        return 0.0
    for field in ("qty", "quantity", "position_qty", "size"):
        if position.get(field) is not None:
            return float(position[field])
    return 0.0


def spot_prices() -> dict[str, float]:
    """Public spot prices keyed by base asset, e.g. {"BTC": 87000.0}.

    Perp mids track spot within a few basis points, which is plenty
    for position sizing and a slow EMA trend filter.
    """
    prices: dict[str, float] = {}
    for base, _target, _dec in BOOK.values():
        last_error: Exception | None = None
        for attempt in range(5):
            request = urllib.request.Request(
                COINBASE_SPOT.format(base=base),
                headers={"accept": "application/json",
                         "user-agent": "north-perps-week/1.0"},
            )
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    doc = json.load(response)
                prices[base] = float(doc["data"]["amount"])
                break
            except Exception as exc:
                last_error = exc
                time.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError(f"coinbase spot {base} failed: {last_error}")
    return prices


class State:
    """Persistent order counter + price history (one JSON file)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.next_n = 1
        self.history: dict[str, list[float]] = {s: [] for s in BOOK}
        if path.is_file():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.next_n = int(saved.get("next_n", 1))
                for symbol, prices in (saved.get("history") or {}).items():
                    if symbol in self.history:
                        self.history[symbol] = [float(p) for p in prices][-HISTORY_KEEP:]
            except (ValueError, TypeError) as exc:
                log(f"state file unreadable ({exc}); starting fresh counter at 1")

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"next_n": self.next_n,
                                   "history": self.history}), encoding="utf-8")
        tmp.replace(self.path)

    def next_client_id(self, commit8: str) -> str:
        client_id = f"mf1.{commit8}.{self.next_n}"
        self.next_n += 1
        self.save()  # persist before sending: never reuse an id
        return client_id


def ema(values: list[float], span: int) -> float:
    weight = 2.0 / (span + 1)
    result = values[0]
    for value in values[1:]:
        result = weight * value + (1 - weight) * result
    return result


def trend_is_up(prices: list[float]) -> bool | None:
    """Fast EMA above slow EMA; None until enough samples exist."""
    if len(prices) < 8:
        return None
    return ema(prices, 4) > ema(prices, 12)


def describe_order(result: dict) -> str:
    order = result.get("order") or result
    return (f"id={order.get('id') or order.get('order_id')} "
            f"status={order.get('status')} "
            f"filled_qty={order.get('filled_qty')} "
            f"avg_price={order.get('avg_fill_price') or order.get('average_price')}")


def seed(venue: Venue, state: State, commit8: str) -> None:
    """Opening ladder: SEED_ROUNDS small buys per symbol, then hold."""
    prices = spot_prices()
    log(f"seed prices {prices}")
    for round_no in range(SEED_ROUNDS):
        for symbol, (base, target, decimals) in BOOK.items():
            notional = target / SEED_ROUNDS
            qty = notional / prices[base]
            client_id = state.next_client_id(commit8)
            result = venue.market_order(client_id, symbol, "buy", qty, decimals)
            log(f"seed r{round_no + 1} buy ~${notional:.0f} {symbol} "
                f"qty={qty:.{decimals}f} tag={client_id} {describe_order(result)}")
            time.sleep(1.5)
    report(venue)


def report(venue: Venue) -> None:
    account = venue.account()
    positions = venue.positions()
    log(f"perp equity=${perp_equity(account):,.2f} cash={account.get('cash')}")
    for symbol in BOOK:
        position = positions.get(symbol)
        if position:
            log(f"position {symbol}: {json.dumps(position)[:400]}")
        else:
            log(f"position {symbol}: flat")


def tick(venue: Venue, state: State, commit8: str) -> None:
    prices = spot_prices()
    positions = venue.positions()
    equity = perp_equity(venue.account())
    total_held = 0.0
    for symbol, (base, _target, _dec) in BOOK.items():
        state.history[symbol] = (state.history[symbol] + [prices[base]])[-HISTORY_KEEP:]
        total_held += abs(held_qty(positions.get(symbol))) * prices[base]
    state.save()
    log(f"tick equity=${equity:,.2f} held_notional=${total_held:,.2f} "
        f"prices={ {b: round(p, 2) for b, p in prices.items()} }")

    for symbol, (base, target, decimals) in BOOK.items():
        price = prices[base]
        held = held_qty(positions.get(symbol))
        held_value = held * price
        up = trend_is_up(state.history[symbol])
        if up is None:
            log(f"{symbol}: warming up ({len(state.history[symbol])} samples), holding")
            continue
        desired = target if up else 0.0
        # Hard cap: never let the book grow past the notional ceiling.
        desired = min(desired, max(0.0, MAX_TOTAL_NOTIONAL - (total_held - held_value)))
        delta = desired - held_value
        if abs(delta) < MIN_TRADE_USD:
            log(f"{symbol}: trend={'up' if up else 'down'} held=${held_value:,.0f} "
                f"desired=${desired:,.0f} no trade")
            continue
        client_id = state.next_client_id(commit8)
        if delta > 0:
            qty = delta / price
            result = venue.market_order(client_id, symbol, "buy", qty, decimals)
            log(f"buy ~${delta:.0f} {symbol} qty={qty:.{decimals}f} "
                f"tag={client_id} {describe_order(result)}")
        else:
            qty = min(held, abs(delta) / price)  # long/flat: never short
            if qty <= 0:
                continue
            result = venue.market_order(client_id, symbol, "sell", qty, decimals)
            log(f"sell ~${abs(delta):.0f} {symbol} qty={qty:.{decimals}f} "
                f"tag={client_id} {describe_order(result)}")
        time.sleep(1.5)


def main() -> int:
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    api_key = load_api_key()
    if len(commit8) != 8 or not api_key:
        print("RACE_COMMIT8 (8 hex) and CT_API_KEY / credentials file required",
              file=sys.stderr)
        return 2
    seq_file = Path(os.environ.get(
        "SEQ_FILE", str(Path(__file__).resolve().parent / "seq.json"))).expanduser()
    poll = int(os.environ.get("POLL_INTERVAL_SEC", "600"))
    mode = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MODE", "strategy")

    venue = Venue(api_key)
    state = State(seq_file)
    log(f"north perps week bot mode={mode} commit8={commit8} "
        f"next_n={state.next_n} poll={poll}s")
    if mode == "seed":
        seed(venue, state, commit8)
        return 0
    if mode == "report":
        report(venue)
        return 0
    while True:
        try:
            tick(venue, state, commit8)
        except Exception as exc:
            log(f"tick error: {exc}")
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
