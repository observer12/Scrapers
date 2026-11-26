"""Copy PC Graph's prices into Firestore (project pc-graph-0), after each daily scrape.

The website keeps reading the JSON files in data/; Firestore gets a copy for analysis and
other projects. Visitors never read these collections, so they cannot use up the free quota.

Collections (private: the security rules do not open them, only this script's key can write):

    shops/{shop}            source configuration and latest scraper status when available
    parts/{part}            part metadata and current lowest offer in each configured market
    price_days/{date}       historical lowest native price by model and market, plus dated FX
    scrape_days/{date}      distinct recorded models by category, shop, market and country

Counts use recorded daily prices. SSD comparison groups have a separate count. The website
continues to read the original history. Sync uses content hashes to skip unchanged documents.

    python scripts/firestore_sync.py            # send what changed
    python scripts/firestore_sync.py --all      # send everything again
    python scripts/firestore_sync.py --dry-run  # only count, no key needed

Needs the FIREBASE_SERVICE_ACCOUNT secret (a service-account key as JSON). Without it the
script says so and exits without an error, so the daily scrape is never held up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATE = DATA / "firestore_sync.json"
LAST_ERROR = DATA / "firestore_sync_error.txt"  # kept in the repo so a failure can be read later
# A day document holds ~1,000 indexed prices, so a commit can only carry a few of them
# ("transaction too big" otherwise). Small documents go 200 at a time.
BATCH = {"price_days": 6, "default": 200}
sys.path.insert(0, str(ROOT / "scraper"))
from pcgraph.models import is_group

COUNTRY_FOR_MARKET = {"used": "bd", "intl": "us"}
STALE_DAYS = 3  # a shop's latest price older than this (before the last run) is not "current"


def load_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return fallback


def valid_price(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def cheapest(prices: dict[str, float], region_of: dict[str, str]) -> dict[str, dict]:
    """{shop: price} -> {region: {price, shop}} keeping the lowest price in each market."""
    out: dict[str, dict] = {}
    for shop, price in prices.items():
        r = region_of.get(shop)
        if r and valid_price(price) and (r not in out or price < out[r]["price"]):
            out[r] = {"price": price, "shop": shop}
    return out


def add_coverage(report: dict, pid: str, category: str, markets: dict, shops: dict) -> None:
    if is_group(pid):
        report["comparison_groups"] += 1
        return
    report["models"] += 1
    dimensions = {
        "by_category": [category],
        "by_market": markets,
        "by_country": {COUNTRY_FOR_MARKET.get(market, market) for market in markets},
        "by_shop": shops,
    }
    for field, keys in dimensions.items():
        counts = report[field]
        for key in keys:
            counts[key] = counts.get(key, 0) + 1


def build_docs() -> dict[str, dict]:
    """Every document Firestore should hold, keyed by its path."""
    from datetime import datetime, timedelta

    shops = yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))["shops"]
    region_of = {sid: s.get("region") for sid, s in shops.items()}
    meta = {p["id"]: p for p in load_json(DATA / "meta.json", {}).get("products", [])}
    fx = load_json(DATA / "fx.json", {})
    status = load_json(DATA / "status.json", {})
    run_at = status.get("run_at")
    cutoff = (datetime.fromisoformat(run_at) - timedelta(days=STALE_DAYS)).isoformat() if run_at else ""
    docs: dict[str, dict] = {}

    for sid, s in shops.items():
        docs[f"shops/{sid}"] = {
            "name": s.get("name", sid), "region": s.get("region"), "currency": s.get("currency"),
            "url": s.get("home"), "archived": s.get("method") == "archive",
        }

        last_scrape = status.get("shops", {}).get(sid)
        if last_scrape:
            docs[f"shops/{sid}"]["last_scrape"] = last_scrape

    coverage: dict[str, dict] = {}
    days: dict[str, dict[str, dict]] = {}
    for f in sorted((DATA / "history").glob("*.json")):
        h = load_json(f, None)
        if not h or "id" not in h:
            continue
        pid = h["id"]
        m = meta.get(pid, {})
        dates = sorted(h.get("days", {}))
        # cheapest current offer in each market, with its link
        best: dict[str, dict] = {}
        for shop, o in (h.get("latest") or {}).items():
            r = region_of.get(shop)
            if not r or not valid_price(o.get("price")) or (o.get("seen") or "") < cutoff:
                continue
            if r not in best or o["price"] < best[r]["price"]:
                best[r] = {"price": o["price"], "currency": shops[shop].get("currency"), "shop": shop,
                           "url": o.get("url"), "title": o.get("title"), "seen": o.get("seen")}
        docs[f"parts/{pid}"] = {
            "name": h.get("name") or m.get("name") or pid,
            "category": h.get("category") or m.get("category"),
            "rank": m.get("rank"),
            "listed": pid in meta,  # still shown on the site
            "first_seen": dates[0] if dates else None,
            "last_seen": dates[-1] if dates else None,
            "cheapest": best,
        }
        for d, prices in h.get("days", {}).items():
            low = cheapest(prices or {}, region_of)
            if low:
                days.setdefault(d, {})[pid] = low
                valid_shops = {shop for shop, price in prices.items() if region_of.get(shop) and valid_price(price)}
                if d not in coverage:
                    coverage[d] = {"date": d, "models": 0, "comparison_groups": 0, "by_market": {},
                                   "by_country": {}, "by_shop": {}, "by_category": {}}
                add_coverage(coverage[d], pid, docs[f"parts/{pid}"]["category"] or "unknown", low, valid_shops)

    for d, prices in days.items():
        docs[f"price_days/{d}"] = {"date": d, "fx": fx.get(d), "prices": prices}
        docs[f"scrape_days/{d}"] = coverage[d]
    return docs


def digest(doc: dict) -> str:
    return hashlib.sha1(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--all", action="store_true", help="send every document again")
    ap.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    ap.add_argument("--report-day", metavar="DATE", help="print a daily coverage summary (YYYY-MM-DD or latest)")
    ap.add_argument("--database", default="(default)")
    args = ap.parse_args()

    docs = build_docs()
    if args.report_day:
        key = args.report_day
        if key == "latest":
            key = max((doc["date"] for path, doc in docs.items() if path.startswith("scrape_days/")), default="")
        report = docs.get(f"scrape_days/{key}")
        if report is None:
            print(f"No recorded price day: {key}", file=sys.stderr)
            return 1
        print("Recorded coverage: " + json.dumps(report, sort_keys=True))
    sent = {} if args.all else load_json(STATE, {})
    todo = {path: doc for path, doc in docs.items() if sent.get(path) != digest(doc)}
    biggest = max((len(json.dumps(d)) for d in docs.values()), default=0)
    print(f"{len(docs)} documents ({sum(p.startswith('price_days/') for p in docs)} days, "
          f"{sum(p.startswith('parts/') for p in docs)} parts); {len(todo)} new or changed; "
          f"largest {biggest / 1024:.0f} KB")
    if biggest > 900_000:
        print("A document is close to Firestore's 1 MB limit; split price_days by category.", file=sys.stderr)
        return 1
    if args.dry_run or not todo:
        return 0

    key = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    if not key:
        print("FIREBASE_SERVICE_ACCOUNT is not set, so nothing was copied to Firestore.")
        return 0

    from google.cloud import firestore
    from google.oauth2 import service_account

    info = json.loads(key)
    creds = service_account.Credentials.from_service_account_info(info)
    db = firestore.Client(project=info["project_id"], credentials=creds, database=args.database)

    import time

    paths = sorted(todo)
    chunks: list[list[str]] = []
    for path in paths:
        size = BATCH.get(path.split("/")[0], BATCH["default"])
        if chunks and len(chunks[-1]) < size and chunks[-1][0].split("/")[0] == path.split("/")[0]:
            chunks[-1].append(path)
        else:
            chunks.append([path])

    done = 0
    error = ""
    try:
        for chunk in chunks:
            for attempt in (1, 2, 3):
                try:
                    batch = db.batch()
                    for path in chunk:
                        batch.set(db.document(path), todo[path])
                    batch.commit()
                    break
                except Exception as exc:  # retry short hiccups, give up on the rest
                    if attempt == 3 or "too big" in str(exc).lower() or "exhausted" in str(exc).lower():
                        raise
                    time.sleep(5 * attempt)
            for path in chunk:
                sent[path] = digest(todo[path])
            done += len(chunk)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:2000]
        print(f"Stopped: {error}", file=sys.stderr)
    finally:
        # keep a record of what arrived, even if a later batch failed (e.g. quota reached)
        for path in [p for p in sent if p not in docs]:
            del sent[path]
        STATE.write_text(json.dumps(sent, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        if error:
            LAST_ERROR.write_text(error + "\n", encoding="utf-8")
        elif LAST_ERROR.exists():
            LAST_ERROR.unlink()
        print(f"Copied {done} of {len(paths)} documents to Firestore.")
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
