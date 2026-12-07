"""Refresh daily BDT, INR, AED, SGD, MYR, THB, AUD, CAD and JPY rates per USD from the public Currency API snapshots."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
from urllib.request import Request, urlopen

from .store import Store

ROOT = Path(__file__).resolve().parents[2]
RESOURCE = "/v1/currencies/usd.min.json"
PAGES = "https://{day}.currency-api.pages.dev"
CDN = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{day}"


def snapshot(body: dict, day: str, today: date) -> tuple[str, dict[str, float]]:
    published = body["date"]
    parsed = date.fromisoformat(published)
    if parsed.isoformat() != published or parsed > today or (day != "latest" and day != published):
        raise ValueError("unexpected exchange-rate date")
    # BDT/INR are the original two; AED/SGD/MYR/THB are the regional shops
    # from issue #21 (UAE, Singapore, Malaysia, Thailand); AUD/CAD/JPY are
    # the Australia/Canada/Japan shops (2026-12-08).
    rates = {quote: body["usd"][quote.lower()] for quote in ("BDT", "INR", "AED", "SGD", "MYR", "THB", "AUD", "CAD", "JPY")}
    if not all(type(rate) in (int, float) and math.isfinite(rate) and rate > 0 for rate in rates.values()):
        raise ValueError("invalid exchange rates")
    return published, rates


def fetch_snapshot(day: str, today: date) -> tuple[str, dict[str, float]] | None:
    hosts = (PAGES, CDN) if day == "latest" else (CDN, PAGES)
    for host in hosts:
        try:
            request = Request(host.format(day=day) + RESOURCE, headers={"User-Agent": "PC-Graph-FX/1.0"})
            with urlopen(request, timeout=12) as reply:
                return snapshot(json.load(reply), day, today)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def refresh(store: Store, today: date, start: date | None = None) -> int:
    latest = fetch_snapshot("latest", today)
    if latest is None:
        raise ValueError("no valid latest exchange-rate snapshot")
    latest_day, latest_rates = latest
    end = date.fromisoformat(latest_day)
    if end < today - timedelta(days=3):
        raise ValueError(f"latest exchange-rate snapshot is dated {latest_day}")
    existing = store.fx()
    if existing and latest_day < max(existing):
        print(f"[fx] Ignoring an older snapshot dated {latest_day}", flush=True)
        return 0
    first = start or date.fromisoformat(max(existing, default=latest_day)) - timedelta(days=6)
    missing = [
        (first + timedelta(days=n)).isoformat()
        for n in range((end - first).days)
        if (first + timedelta(days=n)).isoformat() not in existing
    ]
    rates = {**existing, latest_day: latest_rates}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for day, found in zip(missing, pool.map(lambda day: fetch_snapshot(day, today), missing)):
            if found is None:
                print(f"[fx] No dated snapshot for {day}", flush=True)
                continue
            published, values = found
            rates[published] = values
    if rates != existing:
        store.write_fx(rates)
    print(f"[fx] {len(rates)} dated snapshots. Latest from feed: {latest_day}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", type=date.fromisoformat, help="start of a historical backfill")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    try:
        return refresh(Store(args.data_dir), datetime.now(timezone.utc).date(), args.start)
    except ValueError as exc:
        parser.exit(1, f"[fx] {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
