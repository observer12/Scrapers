"""Collect today's prices for every GPU, CPU, RAM, SSD, motherboard and power supply and save them in data/.

    python -m pcgraph.run                        # everything
    python -m pcgraph.run --shops startech       # one shop
    python -m pcgraph.run --dry-run              # print results, save nothing

1. Read every listing from the Bangladeshi shops, the second-hand shops and MDComputers (India).
2. Work out which model each listing is (pcgraph/models.py). Every model sold in
   Bangladesh gets a page on the site; the catalog grows by itself.
3. Search Amazon for those models (a daily share of them, oldest first).
4. Save each model's prices: the cheapest per shop for the chart, and every version
   (brand, shop, link, price) for the price list on the model's page.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, tiers
from .http import Fetcher
from .remote import shop_hosts
from dataclasses import replace

from .models import Model, is_group, ssd_group
from .sources import SALEECOM, Item, ShopResult, run_shop
from .store import Store

TZ = ZoneInfo("Asia/Dhaka")
KEEP_OFFER_DAYS = {"search": 7, "default": 2}   # how long an offer survives when its shop wasn't re-read
ACTIVE_DAYS = 30                                   # models seen in BD within this many days are listed
SEARCH_DAYS = 14                                   # ... and searched on Amazon within this many days

# rough sanity bounds in taka; anything outside is a typo, an accessory or a whole PC
BOUNDS_BDT = {"gpu": (2500, 1_500_000), "cpu": (1500, 600_000), "ram": (400, 600_000), "ssd": (700, 600_000),
              "mb": (3000, 400_000), "psu": (1000, 250_000), "mac": (40_000, 2_000_000)}


def to_bdt(price: float, currency: str, rates: dict | None) -> float | None:
    if currency == "BDT":
        return price
    if not rates:
        return None
    bdt = rates.get("BDT")
    if bdt is None:
        return None
    if currency == "USD":
        return price * bdt
    # A dated snapshot without this currency (e.g. an old day saved before the
    # regional currencies were added) keeps the native price, not a crash.
    rate = rates.get(currency)
    if rate is None:
        return None
    return price / rate * bdt


def _filter_bd(offers: list[tuple[str, Item]], category: str) -> list[tuple[str, Item]]:
    lo, hi = BOUNDS_BDT[category]
    offers = [(s, it) for s, it in offers if lo <= it.price <= hi]
    if len(offers) >= 3:
        mid = statistics.median(it.price for _, it in offers)
        offers = [(s, it) for s, it in offers if 0.45 * mid <= it.price <= 3 * mid]
    return offers


def record_shop_days(days: dict, run_day: str, sid: str, items: list[Item]) -> None:
    """Group accepted quotes by collection day when a sitemap run crosses Dhaka midnight."""
    minima: dict[str, float] = {}
    for item in items:
        # Older sitemap cache entries retain the existing rolling-offer policy.
        day = item.observed_at[:10] if item.observed_at else run_day
        if day < run_day:
            continue
        minima[day] = min(minima.get(day, item.price), item.price)
    for day, price in minima.items():
        days.setdefault(day, {})[sid] = round(price, 2)


def with_groups(items: list[Item]) -> list[Item]:
    """Each SSD listing also counts towards its size-and-type group ("1TB NVMe SSD (any brand)")."""
    out = list(items)
    for it in items:
        if it.model and it.model.category == "ssd":
            g = ssd_group(it.title)
            if g:
                out.append(replace(it, model=g))
    return out


def popular_first(models: list[Model], bd_today: dict[str, list], store: Store, all_shops: dict) -> list[Model]:
    """Most-sold in Bangladesh first (by number of shops), so popular models get a US price before
    obscure ones. The run on our server reads no Bangladeshi shop, so there each model's latest
    Bangladeshi prices are counted instead."""
    def shops_selling(key: str) -> int:
        if bd_today:
            return len({sid for sid, _ in bd_today.get(key, [])})
        days = store.history(key).get("days", {})
        for d in sorted(days, reverse=True):
            n = sum(1 for sid in days[d] if all_shops.get(sid, {}).get("region") == "bd")
            if n:
                return n
        return 0
    count = {m.key: shops_selling(m.key) for m in models}
    return sorted(models, key=lambda m: -count[m.key])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Collect PC part prices.")
    ap.add_argument("--shops", help="comma-separated shop ids (default: all)")
    ap.add_argument("--runner", default="github", choices=["github", "home"],
                    help="read the shops meant for this machine (shops.yaml 'runner', default github)")
    ap.add_argument("--dry-run", action="store_true", help="print results without saving")
    ap.add_argument("--refresh-sitemaps", action="store_true", help="re-read sitemaps now")
    args = ap.parse_args(argv)

    try:
        settings, all_shops = config.load()
    except config.ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    # "archive" shops only hold old prices (imported from the first PC Graph); they are never read
    shops = {k: v for k, v in all_shops.items() if v["method"] != "archive"}
    if args.shops:
        wanted = set(args.shops.split(","))
        unknown = wanted - set(shops)
        if unknown:
            print(f"Unknown shop(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        shops = {k: v for k, v in shops.items() if k in wanted}
    else:
        # shops marked "runner: home" are read by the self-hosted runner, the rest on GitHub
        shops = {k: v for k, v in shops.items() if v.get("runner", "github") == args.runner}

    store = Store(config.ROOT / "data", write_caches=not args.dry_run)
    now = datetime.now(TZ)
    day, stamp = now.date().isoformat(), now.isoformat(timespec="seconds")

    def new_fetcher(shop: dict | None = None) -> Fetcher:
        shop = shop or {}
        hosts = shop_hosts(shop, (SALEECOM,) if shop.get("method") == "saleecom" else ())
        return Fetcher(settings.get("user_agent", "pc-graph-tracker/1.0"),
                       delay=float(shop.get("delay_seconds", settings.get("delay_seconds", 1.5))),
                       timeout=float(settings.get("timeout_seconds", 30)),
                       engine=shop.get("engine", "requests"), allowed_hosts=hosts)

    rates = store.latest_fx()
    print(f"[fx] 1 USD = {rates}" if rates else "[fx] no exchange rate available", flush=True)

    # ---- 1. shops that list everything (each in its own thread, each with its own polite fetcher)
    listing_shops = {sid: s for sid, s in shops.items() if s["method"] not in ("search", "shared")}
    search_shops = {sid: s for sid, s in shops.items() if s["method"] == "search"}
    fetchers = {sid: new_fetcher(shop) for sid, shop in listing_shops.items()}
    try:
        with ThreadPoolExecutor(max_workers=max(1, len(listing_shops))) as pool:
            futures = {sid: pool.submit(run_shop, sid, shop, fetchers[sid], store, args.refresh_sitemaps)
                       for sid, shop in listing_shops.items()}
            results: dict[str, ShopResult] = {sid: f.result() for sid, f in futures.items()}
    finally:
        # A Playwright fetcher holds a real browser: shut it down. A no-op for the other engines.
        for fetcher in fetchers.values():
            fetcher.close()
    # shops selling new and used: the used half of the feed is the second-hand market entry
    for sid, shop in shops.items():
        parent = results.get(shop.get("feed_of", ""))
        if shop["method"] == "shared" and parent:
            res = ShopResult(sid, items=[it for it in parent.items if it.used], complete=set(parent.complete),
                             errors=list(parent.errors))
            parent.items = [it for it in parent.items if not it.used]
            results[sid] = res

    # ---- 2. models on sale in Bangladesh today
    catalog = store.catalog()
    bd_today: dict[str, list[tuple[str, Item]]] = defaultdict(list)
    models: dict[str, Model] = {}
    for sid, res in results.items():
        if shops[sid]["region"] != "bd":
            continue
        for it in with_groups(res.items):
            if it.model and it.in_stock and it.price > 0:
                bd_today[it.model.key].append((sid, it))
                models.setdefault(it.model.key, it.model)
    for key in list(bd_today):
        bd_today[key] = _filter_bd(bd_today[key], models[key].category)
        if not bd_today[key]:
            del bd_today[key]
    for key in bd_today:
        m = models[key]
        entry = catalog.setdefault(key, {"first_seen": day})
        entry.update({"name": m.name, "category": m.category, "rank": round(m.rank, 4), "last_seen": day,
                      "new_seen": day})
    # the second-hand market: older models that are only sold used get a page too
    used_today: set[str] = set()
    for sid, res in results.items():
        if shops[sid]["region"] != "used":
            continue
        for it in with_groups(res.items):
            m = it.model
            if not (m and it.in_stock and it.price > 0):
                continue
            lo, hi = BOUNDS_BDT[m.category]
            if lo * 0.5 <= it.price <= hi:
                used_today.add(m.key)
                entry = catalog.setdefault(m.key, {"first_seen": day})
                entry.update({"name": m.name, "category": m.category, "rank": round(m.rank, 4), "last_seen": day, "used_seen": day})
    print(f"\n[catalog] {len(bd_today)} models in stock in Bangladesh today, {len(used_today)} sold second-hand, "
          f"{len(catalog)} known in total", flush=True)

    # ---- 3. search shops (Amazon) for models recently on sale in Bangladesh
    cutoff_search = (now.date() - timedelta(days=SEARCH_DAYS)).isoformat()
    to_search = [Model(k, v["name"], v["category"], v.get("rank", 0)) for k, v in catalog.items()
                 if v.get("new_seen", v.get("last_seen", "")) >= cutoff_search   # sold new in BD lately
                 and not is_group(k)]                                           # groups aren't searched
    to_search = popular_first(to_search, bd_today, store, all_shops)
    for sid, shop in search_shops.items():
        fetcher = new_fetcher(shop)
        try:
            results[sid] = run_shop(sid, shop, fetcher, store, models=to_search)
        finally:
            fetcher.close()

    if args.dry_run:
        for sid, res in sorted(results.items()):
            matches = sum(1 for item in res.items if item.model and item.in_stock and item.price > 0)
            print(f"[{sid}] {res.pages_read} pages, {matches} in-stock matches, {len(res.errors)} errors")
            for detail in [*res.notes, *res.errors]:
                print(f"  {detail}")
        for key in sorted(bd_today, key=lambda k: (models[k].category, -models[k].rank))[:400]:
            offers = sorted(bd_today[key], key=lambda o: o[1].price)
            print(f"  {key:<32} {offers[0][1].price:>10,.0f}  ({len(offers)} offers)")
        print("\n(dry run: nothing saved)")
        return 0

    # ---- 4. save every model's prices
    fresh: dict[str, dict[str, list[Item]]] = defaultdict(lambda: defaultdict(list))   # key -> shop -> items
    for sid, res in results.items():
        for it in with_groups(res.items):
            if it.model and it.in_stock and it.price > 0 and it.model.key in catalog:
                fresh[it.model.key][sid].append(it)
    for key in list(fresh):
        for sid in [s for s in fresh[key] if all_shops[s]["region"] == "bd"]:
            fresh[key][sid] = [it for s, it in bd_today.get(key, []) if s == sid]   # after the sanity filter

    def covered(sid: str, key: str) -> bool:
        """Was this shop fully read for this model's category today (so a missing offer means 'not sold')?"""
        res = results.get(sid)
        if not res:
            return False
        if shops[sid]["method"] == "search":
            return key in res.searched
        return catalog[key]["category"] in res.complete

    written = 0
    active_cut = (now.date() - timedelta(days=ACTIVE_DAYS)).isoformat()
    for key, entry in catalog.items():
        touched = key in fresh or entry.get("last_seen", "") >= active_cut
        if not touched:
            continue
        hist = store.history(key)
        hist.update({"name": entry["name"], "category": entry["category"]})
        bd_min = min((it.price for s, its in fresh.get(key, {}).items() if all_shops[s]["region"] == "bd" for it in its),
                     default=None)
        bd_mid = statistics.median([it.price for s, its in fresh.get(key, {}).items()
                                    if all_shops[s]["region"] == "bd" for it in its]) if bd_min else None
        if bd_min is None:
            # no Bangladeshi shop read in this run (e.g. the Newegg-only run on our server):
            # compare with the most recent Bangladeshi prices of the last two weeks instead
            for past in sorted(hist.get("days", {}), reverse=True):
                if past < (now.date() - timedelta(days=14)).isoformat():
                    break
                recent = [v for s, v in hist["days"][past].items() if all_shops.get(s, {}).get("region") == "bd"]
                if recent:
                    bd_min, bd_mid = min(recent), statistics.median(recent)
                    break
        today_prices: dict[str, float] = {}
        new_offers = []
        for sid, its in fresh.get(key, {}).items():
            shop = all_shops[sid]
            if shop["region"] == "used":
                # second-hand: below the new price, within reason; else only the category's bounds
                lo, hi = BOUNDS_BDT[entry["category"]]
                if bd_mid:
                    its = [it for it in its if 0.15 * bd_mid <= it.price <= 1.3 * bd_mid]
                else:
                    its = [it for it in its if lo * 0.5 <= it.price <= hi]
            elif shop["region"] != "bd" and bd_min:
                # India / Amazon: drop results that cannot be the same part (accessories, bundles, used)
                its = [it for it in its
                       if (b := to_bdt(it.price, shop["currency"], rates)) is None or 0.3 * bd_min <= b <= 3 * bd_mid]
            if not its:
                continue
            today_prices[sid] = round(min(it.price for it in its), 2)
            record_shop_days(hist["days"], day, sid, its)
            for it in sorted(its, key=lambda x: x.price):
                new_offers.append({"shop": sid, "title": it.title[:200], "url": it.url,
                                   "price": round(it.price, 2), "seen": it.observed_at or stamp, **({"note": it.note} if it.note else {})})
        # offers from shops that were not (fully) read today stay for a short while
        kept = []
        for o in hist.get("offers", []):
            sid = o.get("shop")
            if sid not in all_shops or sid in today_prices or covered(sid, key):
                continue
            limit = KEEP_OFFER_DAYS["search" if all_shops[sid]["method"] == "search" else "default"]
            try:
                age = (now - datetime.fromisoformat(o["seen"])).days
            except (KeyError, ValueError):
                continue
            if age <= limit:
                kept.append(o)
        offers = new_offers + kept
        latest = {}
        for o in offers:
            if o["shop"] not in latest or o["price"] < latest[o["shop"]]["price"]:
                latest[o["shop"]] = {k: o[k] for k in ("price", "url", "title", "seen", "note") if k in o}
        hist["latest"] = latest
        hist["offers"] = sorted(offers, key=lambda o: (to_bdt(o["price"], all_shops[o["shop"]]["currency"], rates) or 1e12))
        if today_prices or offers or store.has_history(key):
            store.save_history(key, hist)
            written += 1
    store.save_catalog(catalog)

    # ---- status + metadata for the website
    status = store.status()
    status_shops = {k: v for k, v in status.get("shops", {}).items() if k in all_shops}
    for sid, res in results.items():
        recognised = sum(1 for it in res.items if it.model)
        priced_models = len({it.model.key for it in res.items if it.model and it.in_stock})
        status_shops[sid] = {
            "ok": res.ok if res.ok is not None else priced_models > 0,
            "priced": priced_models,
            "tracked": len(to_search) if shops[sid]["method"] == "search" else len(bd_today),
            "listings": len(res.items),
            "recognised": recognised,
            "pages": res.pages_read,
            "requests": res.requests,
            "problems": res.errors[:8],
            "problem_count": len(res.errors),
            "checked": stamp,
        }
        if res.notes:
            status_shops[sid]["notes"] = res.notes[:8]
    store.write_status({"run_at": stamp, "fx": rates, "shops": status_shops})
    for sid, res in results.items():
        if res.seen:
            store.save_listings(day, sid, res.seen)
    print(f"[listings] saved every listing read today: "
          f"{sum(len(r.seen) for r in results.values())} rows in data/listings/{day.replace('-', '/')}/", flush=True)
    listed = [
        {"id": k, "name": v["name"], "category": v["category"], "rank": v.get("rank", 0),
         "last_seen": v.get("last_seen"), "first_seen": v.get("first_seen")}
        for k, v in catalog.items() if v.get("last_seen", "") >= active_cut
    ]
    listed.sort(key=lambda p: (p["category"], -p["rank"], p["name"]))
    store.write_meta(all_shops, listed, stamp)
    try:
        rated = tiers.rate_all(config.ROOT / "data")
        tiers.write(config.ROOT / "data", rated)
        print(f"[tiers] {sum(1 for v in rated['models'].values() if v.get('tier'))} of {len(rated['models'])} "
              f"power supplies and motherboards have a tier", flush=True)
    except Exception as exc:   # tiers are extra information; never lose a price run over them
        print(f"[tiers] not updated: {exc}", file=sys.stderr)

    failed = [sid for sid, st in status_shops.items() if sid in results and not st["ok"]]
    if failed:
        print(f"\nNo prices from: {', '.join(failed)} (see data/status.json)")
    print(f"Saved {written} models for {day}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
