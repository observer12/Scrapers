"""Read every GPU, CPU, RAM, SSD, motherboard and power supply a shop sells, using the shop's method from config/shops.yaml.

  listing  read each category's pages (Star Tech, Skyland, MDComputers)
  sitemap  find product pages in the shop's sitemap, then read the pages (Ryans, TechLand).
           A few thousand pages, so they are spread over days: parts that were in stock
           are re-checked every day, the rest in rotation.
  search   search the shop for each model the site tracks (Amazon)
  shopify  read a Shopify shop's public products.json feed, one collection per category (Vii PC)
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .http import Blocked, FetchError, Fetcher
from .match import slug_text
from .models import (CATEGORIES, TRACKED_SITEMAP_CATEGORIES, Model, guess_category, mac_warranty,
                     recognize, slug_is_tracked_product, slug_might_be_part, used_evidence)
from .parse import (allit_offers, extract_amazon, extract_listings, extract_product_page, extract_variants, page_text,
                    sitemap_locations)
from .store import Store

SITEMAP_REFRESH_DAYS = 7
PAGE_KEEP_DAYS = 7           # a sitemap page's last price counts for this long
DHAKA = ZoneInfo("Asia/Dhaka")
RECHECK_UNRECOGNIZED_DAYS = 45
# How often a part page is read again (sitemap shops). Pages are the slow part of a run, so pages
# that rarely change are read less often:
STABLE_PRICE_DAYS = 7        # in stock at the same price for this long ...
STABLE_RECHECK_DAYS = 2      # ... is read every other day (its last price still counts meanwhile)
OUT_OF_STOCK_RECHECK = ((14, 3), (60, 10), (1e9, 30))   # out of stock < 14 days: every 3 days, etc.
UNKNOWN_OUT_OF_STOCK_RECHECK = 10   # pages from before "o" was recorded
PART_FILTER_VERSION = 6      # raise when the slug part filters change, so sitemaps are filtered again


@dataclass
class Item:
    """One thing a shop sells, as seen on a page."""
    title: str
    url: str
    price: float
    in_stock: bool
    model: Model | None = None
    used: bool = False         # second-hand (shops that sell both; see run_woocommerce / run_saleecom)
    note: str | None = None    # Macs: "official" (Apple warranty in Bangladesh) or "unofficial"
    observed_at: str | None = None    # site-local ISO timestamp for sitemap quotes (Asia/Dhaka)


@dataclass
class ShopResult:
    shop_id: str
    items: list[Item] = field(default_factory=list)
    complete: set[str] = field(default_factory=set)   # categories read in full today
    searched: set[str] = field(default_factory=set)   # model keys searched today (search shops)
    pages_read: int = 0
    errors: list[str] = field(default_factory=list)
    requests: int = 0
    seen: list[dict] = field(default_factory=list)    # every listing read today, matched or not
    notes: list[str] = field(default_factory=list)    # human-readable run notes (pricelist editions)
    ok: bool | None = None                            # None = ok when at least one model was priced


def _seen(result: ShopResult, category: str | None, title: str, url: str, price, in_stock: bool,
          model: Model | None) -> None:
    result.seen.append({"c": category or (model.category if model else None), "t": (title or "")[:200],
                        "u": url, "p": price, "s": bool(in_stock), "m": model.key if model else None})


def with_params(url: str, params: dict) -> str:
    parts = urlparse(url)
    query = dict(parse_qsl(parts.query))
    query.update({k: str(v) for k, v in params.items()})
    return urlunparse(parts._replace(query=urlencode(query)))


def log(shop_id: str, message: str) -> None:
    print(f"[{shop_id}] {message}", flush=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age_days(stamp: str | None) -> float:
    if not stamp:
        return 1e9
    try:
        return (_now() - datetime.fromisoformat(stamp)).total_seconds() / 86400
    except ValueError:
        return 1e9


# ------------------------------------------------------------------- listing

def read_details(shop: dict, fetcher: Fetcher, result: ShopResult, listings: list, category: str) -> int:
    """For categories whose listings don't name the configuration (Macs: "MacBook Air M5 13-inch"), read
    each product's page: its key features, or its list of configurations with their own prices."""
    count = 0
    for l in listings[: int(shop.get("max_detail_pages", 60))]:
        try:
            html = fetcher.get(l.url)
        except Exception as exc:
            result.errors.append(f"{l.url}: {exc}")
            continue
        result.pages_read += 1
        if shop.get("product_parser") == "allit":
            for title, price, ok in allit_offers(html):
                model = recognize(title, category)
                result.items.append(Item(title, l.url, price, ok, model))
                _seen(result, category, title, l.url, price, ok, model)
                count += 1
            continue
        page = extract_product_page(html, currency_hint=shop.get("currency"))
        name = page.name or l.name
        snippet = page_text(html, name, 900)
        rows = [(f"{name} {words}", price, ok) for words, price, ok in extract_variants(html)]
        variants = bool(rows)
        if not rows:
            rows = [(name, page.price or l.price, bool(page.in_stock and (page.price or l.price)))]
        for title, price, ok in rows:
            model = recognize(title, category) or recognize(f"{title} {snippet}", category)
            if model and model.category == "mac" and model.name.split()[-1] not in title:
                title = f"{title} ({model.name.split()[-1]})"      # show the configuration it was read as
            # a page listing configurations names every option ("CN", "Regular"): judge each by its own words
            note = mac_warranty(title if variants else f"{title} {snippet}") or shop.get("warranty")
            result.items.append(Item(title, l.url, float(price or 0), ok and bool(price), model, note=note))
            _seen(result, category, title, l.url, price, ok, model)
            count += 1
    return count


def run_listing(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult) -> None:
    detail = set(shop.get("detail_categories", []))
    for category in CATEGORIES:
        bases = shop.get("categories", {}).get(category)
        if not bases:
            continue
        complete = [_read_category(shop_id, shop, fetcher, result, category, base, category in detail)
                    for base in (bases if isinstance(bases, list) else [bases])]
        if all(complete):
            result.complete.add(category)


def _read_category(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult, category: str, base: str,
                   detail: bool) -> bool:
    seen: set[str] = set()
    pending = []
    count = 0
    finished = False
    for page in range(1, int(shop.get("max_pages", 15)) + 1):
        params = dict(shop.get("extra_params") or {})
        if page > 1:
            params[shop.get("page_param", "page")] = page
        url = with_params(base, params) if params else base
        try:
            found = extract_listings(fetcher.get(url), url, currency_hint=shop.get("currency"),
                                     require_stock=bool(shop.get("require_stock")))
        except Blocked:
            break
        except FetchError as exc:
            # A single-page category (PC House / PCB Store Macs) answers
            # page 2 with 404: that is the end of the category, not a failure.
            if page > 1 and seen and exc.status in (404, 410):
                finished = True
                break
            result.errors.append(f"{category} page {page}: {exc}")
            break
        except Exception as exc:
            result.errors.append(f"{category} page {page}: {exc}")
            break
        result.pages_read += 1
        new = [l for l in found if l.url not in seen]
        if not new:
            if page == 1:
                result.errors.append(f"no products found on {url} (page layout may have changed)")
            finished = page > 1
            break
        seen.update(l.url for l in new)
        if detail:
            pending += new
            continue
        for l in new:
            model = recognize(l.name, category)
            if model is None and "..." in l.name:       # shortened names (Ryans): the address has the rest
                model = recognize(f"{l.name.replace('...', ' ')} {slug_text(l.url).replace('-', ' ')}", category)
            note = (mac_warranty(l.name) or shop.get("warranty")) if category == "mac" else None
            result.items.append(Item(l.name, l.url, l.price, l.in_stock, model, note=note))
            _seen(result, category, l.name, l.url, l.price, l.in_stock, model)
            count += 1
    if pending:
        errors = len(result.errors)
        count += read_details(shop, fetcher, result, pending, category)
        finished = finished and len(pending) <= int(shop.get("max_detail_pages", 60)) and len(result.errors) == errors
    log(shop_id, f"{category}: {count} listings" + (f" (from {len(pending)} product pages)" if detail else ""))
    return finished and count > 0


# ------------------------------------------------------------------- shop feeds (new and second-hand shops)
#
# Some shops sell new and second-hand parts side by side. Their feed is read once; each listing is
# marked used unless nothing about it suggests an owner (title, category, tags, description, a short
# shop warranty). In shops.yaml the shop's new stock counts as a Bangladeshi price, and a second
# entry ("method: shared", "feed_of: <shop>") holds its used stock as the second-hand market.

# Mac first: a whole-feed Mac (PC Palace / Tech Monster) sits in a laptop or
# Apple category whose name may also carry a component word, and its title
# names RAM/storage words the component rules would claim. Accessories for a
# Mac are not Macs (recognize() refuses them, and guess_category() below
# keeps a "RAM for MacBook" row a RAM row).
_CATEGORY_WORDS = (("mac", ("macbook", "imac", "mac mini", "mac studio")),
                   ("gpu", ("gpu", "graphics")), ("cpu", ("cpu", "processor")), ("mb", ("motherboard",)),
                   ("psu", ("power supply", "psu")), ("ram", ("ram", "memory")), ("ssd", ("ssd",)))


def _feed_category(names: list[str], title: str) -> str | None:
    guessed = guess_category(title)
    if guessed == "mac":
        return "mac"
    for cat, words in _CATEGORY_WORDS:
        if any(w in n.lower() for n in names for w in words):
            return cat
    return guessed


def _feed_item(result: ShopResult, title: str, url: str, price: float, in_stock: bool,
               category: str | None, why_used: str | None) -> None:
    used = why_used is not None
    model = recognize(title, category, allow_used=used) if category else None
    note = mac_warranty(title) if model and model.category == "mac" else None
    result.items.append(Item(title, url, price, in_stock, model, used, note=note))
    _seen(result, category, title, url, price, in_stock, model)
    result.seen[-1]["used"] = why_used


def _text(html_text: str) -> str:
    import html
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html_text or ""))).strip()


def run_woocommerce(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult) -> None:
    """WooCommerce shops publish products in their Store API, 100 per page.

    With "woocommerce_categories" ({category: category_id}, e.g. PrimeABGB)
    only those categories are ever requested -- the tracked six (+ Macs where
    sold) and nothing else; max_pages then caps each category. Without it
    the whole feed is read (the Bangladeshi new+used shops, which split
    second-hand stock into a shared entry). Category mode is a new-stock
    shop: used-evidence rows are dropped, the feed currency must match the
    configured currency, and only the categories actually read in full are
    marked complete.
    """
    base = shop["home"].rstrip("/") + "/wp-json/wc/store/v1/products"
    skip = [w.lower() for w in shop.get("skip_categories", [])]
    wanted = shop.get("woocommerce_categories") or {}
    # (category hint or None, extra query params) per pass over the feed
    passes = [(cat, {"category": cid}) for cat, cid in wanted.items()] or [(None, {})]
    count = 0
    seen_urls: set[str] = set()
    for category, extra in passes:
        finished = False
        for page in range(1, int(shop.get("max_pages", 20)) + 1):
            url = with_params(base, {"per_page": 100, "page": page, **extra})
            try:
                rows = json.loads(fetcher.get(url))
            except FetchError as exc:
                if exc.status == 400 and page > 1:     # past the last page
                    finished = True
                    break
                result.errors.append(f"{category or 'feed'} page {page}: {exc}")
                break
            except Exception as exc:
                result.errors.append(f"{category or 'feed'} page {page}: {exc}")
                break
            result.pages_read += 1
            for p in rows:
                cats = [c.get("name", "") for c in p.get("categories", [])]
                if any(w in c.lower() for c in cats for w in skip):
                    continue
                prices = p.get("prices") or {}
                if wanted and prices.get("currency_code") not in (None, shop.get("currency")):
                    continue            # wrong store view/currency: never record it
                try:
                    price = int(prices.get("price") or 0) / 10 ** int(prices.get("currency_minor_unit", 0))
                except ValueError:
                    continue
                title = re_html(p.get("name", ""))
                details = " ".join([*cats, *(t.get("name", "") for t in p.get("tags") or []),
                                    _text(p.get("short_description", "")), _text(p.get("description", ""))])
                why = used_evidence(title, details)
                if wanted and why:
                    continue            # new-stock shop: a used row is not a new price
                if category == "mac" and recognize(title, "mac") is None:
                    continue            # mixed laptop category: Macs only, no other laptops
                permalink = p.get("permalink", "")
                if wanted and permalink in seen_urls:
                    continue            # one product in two tracked categories counts once
                seen_urls.add(permalink)
                _feed_item(result, title, permalink, price, bool(p.get("is_in_stock")) and price > 0,
                           category or _feed_category(cats, title), why)
                count += 1
            if len(rows) < 100:
                finished = True
                break
        else:
            result.errors.append(f"{category or 'feed'}: stopped at max_pages "
                                 f"{shop.get('max_pages', 20)} before the last page")
        if finished:
            if category:
                result.complete.add(category)
            else:
                result.complete.update(CATEGORIES)
    log(shop_id, f"{count} products in the feed, {sum(1 for i in result.items if i.used)} second-hand")


SALEECOM = "https://api-client.saleecom.com/api/product/"
DETAIL_DAYS = 7     # product descriptions (warranty, condition) are read again after a week


def run_saleecom(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult, store: Store) -> None:
    """Shops built on the Saleecom platform: every product from its public product API. The list has no
    description, so each in-stock product's page data is read too (kept for a week) to check its condition."""
    base = SALEECOM + "get-all-data"
    cache = store.discovered(shop_id)
    details: dict = cache.get("details", {})
    count, total = 0, None
    for page in range(1, int(shop.get("max_pages", 20)) + 1):
        url = with_params(base, {"shop": shop["saleecom_shop"], "status": "publish", "page": page, "limit": 100})
        try:
            data = json.loads(fetcher.get(url))
        except Exception as exc:
            result.errors.append(f"page {page}: {exc}")
            return
        result.pages_read += 1
        rows = data.get("data") or []
        total = data.get("count", total)
        for p in rows:
            if p.get("isPreOrder"):
                continue
            title = p.get("name", "")
            slug = p.get("slug", "")
            price = float(p.get("salePrice") or p.get("regularPrice") or 0)
            in_stock = (p.get("quantity") or 0) > 0 and price > 0
            url_p = shop["product_url"].format(slug=slug)
            d = details.get(slug)
            if in_stock and (not d or d.get("name") != title or _age_days(d.get("checked")) > DETAIL_DAYS):
                try:
                    full = json.loads(fetcher.get(with_params(SALEECOM + "get-by-slug/" + slug,
                                                              {"shop": shop["saleecom_shop"]}))).get("data") or {}
                    cat = full.get("category") or {}
                    d = {"name": title, "checked": _now().isoformat(timespec="seconds"),
                         "category": cat.get("name", "") if isinstance(cat, dict) else "",
                         "text": " ".join([str(full.get("productCondition") or ""), str(full.get("warranty") or ""),
                                           _text(full.get("shortDescription", "")), _text(full.get("description", ""))])[:1500]}
                    details[slug] = d
                except Exception as exc:
                    result.errors.append(f"{slug}: {exc}")
            d = d or {}
            tags = " ".join(t.get("name", "") for t in p.get("tags") or [] if isinstance(t, dict))
            why = used_evidence(title, f"{d.get('category', '')} {tags} {d.get('text', '')}")
            _feed_item(result, title, url_p, price, in_stock, _feed_category([d.get("category", "")], title), why)
            count += 1
        if not rows or (total is not None and count >= total):
            break
    cache["details"] = {k: v for k, v in details.items() if _age_days(v.get("checked")) < 60}
    store.save_discovered(shop_id, cache)
    result.complete.update(CATEGORIES)
    log(shop_id, f"{count} products in the feed, {sum(1 for i in result.items if i.used)} second-hand")


def re_html(text: str) -> str:
    import html
    return html.unescape(text).replace("\u2033", '"')


# ------------------------------------------------------------------- sitemap

def _crawl_sitemap(shop_id: str, shop: dict, fetcher: Fetcher) -> list[tuple[str, str]]:
    is_index, entries = sitemap_locations(fetcher.get(shop["sitemap"]))
    if not is_index:
        return entries
    children = [u for u, _ in entries]
    product_maps = [u for u in children if "product" in u.lower()]
    urls: list[tuple[str, str]] = []
    for child in product_maps or children:
        try:
            _, child_entries = sitemap_locations(fetcher.get(child))
            urls += child_entries
        except Exception as exc:
            log(shop_id, f"sitemap {child}: {exc}")
    return urls


def _part_urls(shop_id: str, shop: dict, fetcher: Fetcher, store: Store, result: ShopResult,
               force: bool) -> list[str]:
    """Product URLs in the sitemap that look like GPUs, CPUs, RAM or SSDs (cached for a week)."""
    cache = store.discovered(shop_id)
    suffixes = [str(x).lower() for x in shop.get("sitemap_suffixes") or []]
    # Explicit seed pages the sitemap misses (Advice's current Mac range):
    # always read, whatever the slug filter says -- and even when the
    # sitemap itself cannot be read, so a blocked sitemap (Advice answers
    # 403 from some networks) does not also lose the seeded Macs.
    extra = [str(u) for u in shop.get("sitemap_extra_urls") or []]
    fresh = (_age_days(cache.get("updated")) < SITEMAP_REFRESH_DAYS
             and cache.get("v") == PART_FILTER_VERSION
             and cache.get("suffixes", []) == suffixes
             and cache.get("extra", []) == extra)
    if cache.get("parts") and fresh and not force:
        return sorted(set(cache["parts"]) | set(extra))
    try:
        entries = _crawl_sitemap(shop_id, shop, fetcher)
    except Exception as exc:
        result.errors.append(f"sitemap: {exc}")
        return sorted(set(cache.get("parts", [])) | set(extra))
    if suffixes:
        # Strict scope (GCC Gaming PC): the shop ends every product slug
        # with its category ("-graphics-cards", "-power-supplies", ...),
        # so only the tracked categories' pages are ever downloaded --
        # cases, cooling, pre-built PCs and the rest are refused from the
        # sitemap alone, before any page is read.
        parts = sorted({u for u, _ in entries
                        if u.rstrip("/").lower().endswith(tuple(suffixes))
                        # Macs have no category suffix of their own yet: a
                        # MacBook/iMac/Mac mini/Mac Studio slug is kept too
                        # (accessories for them are not), so Macs are read
                        # the day the shop lists one.
                        or (re.search(r"macbook|imac|mac-mini|mac-studio",
                                      slug_text(u), re.I)
                            and not re.search(
                                r"case|cover|sleeve|charger|adapter|skin|"
                                r"protector|bag|dock|hub|stand|keyboard|cable",
                                slug_text(u), re.I))})
    elif shop.get("sitemap_tracked_only"):
        # SKU-only product URLs (GIST: /product/GV-N5080GAMING-OC-16GD,
        # /product/BX8071514400F) carry no part word for the slug filter,
        # but reading every product page would spend most reads on
        # notebooks, monitors, cases and printers. Keep only what
        # pc-graph tracks (GPU/CPU/RAM/SSD/motherboard/PSU + Macs),
        # recognised by manufacturer SKU shape; nothing else is read.
        parts = sorted({u for u, _ in entries
                        if "/product/" in u and slug_is_tracked_product(slug_text(u))})
    else:
        parts = sorted({u for u, _ in entries if slug_might_be_part(slug_text(u))})
    if extra:
        parts = sorted(set(parts) | set(extra))
    log(shop_id, f"sitemap: {len(entries)} URLs, {len(parts)} look like parts")
    if not parts:
        result.errors.append("sitemap had no part pages")
        return cache.get("parts", [])
    store.save_discovered(shop_id, {"updated": _now().isoformat(timespec="seconds"), "v": PART_FILTER_VERSION,
                                    "suffixes": suffixes, "extra": extra,
                                    "sitemap_urls": len(entries), "parts": parts})
    return parts


def _slug_hint(slug: str) -> str | None:
    """Category hint from a product URL slug, for bare titles that carry no
    hint word (Ideal Tech lists "MSI RTX5090 Vanguard SOC 32G" with no
    'GeForce'/'graphics card' word, so recognize() without a hint gives up).
    The hint only skips the category function's hint gate: NOT_A_PART and
    NOT_A_GPU still reject whole PCs, laptops and accessories, so a
    "gaming PC" slug that hints gpu is still refused."""
    s = slug.lower()
    # Category suffixes some shops append to every slug (GCC Gaming PC:
    # "-graphics-cards", "-processors", "-memory", "-storage",
    # "-motherboards", "-power-supplies") name the category outright.
    for suffix, category in (("-graphics-cards", "gpu"), ("-processors", "cpu"),
                             ("-memory", "ram"), ("-storage", "ssd"),
                             ("-motherboards", "mb"), ("-power-supplies", "psu")):
        if s.rstrip("/").endswith(suffix):
            return category
    if re.search(r"rtx|gtx|gt-?\d|rx-?\d|radeon|geforce|gv-|arc-?[ab]\d", s):
        return "gpu"
    if re.search(r"ryzen|core-?i\d|-i[3579]-|core-?ultra|pentium|celeron|athlon|processor", s):
        return "cpu"
    if re.search(r"ssd|nvme|m-?2-", s):
        return "ssd"
    if re.search(r"ddr[345]", s):
        return "ram"
    if re.search(r"motherboard|mainboard|(?:^|-)[abhxz]\d{3}e?m?(?:-|$)", s):
        return "mb"
    if re.search(r"power-supply|psu|smps|\d{3,4}w(?:-|$)", s):
        return "psu"
    return None


def _recognize_sitemap(title: str, slug: str):
    """Model for a sitemap product page. Some shops' page titles drop the
    brand ("MAG B860 TOMAHAWK WIFI", "FURY GD 850W ...") while the slug
    keeps it ("msi-mag-b860-...-motherboards"); appending the slug to the
    title duplicates the chipset/model words and confuses the board
    reader, so the slug alone (with its category hint) is the last try."""
    hint = _slug_hint(slug)
    words = slug.replace("-", " ")
    # The slug alone must not turn a whole PC into its named part:
    # "amd-rtx5060-gamingpc" reads as a bare RTX 5060 once the title
    # (which says gaming PC) is dropped.
    whole_system = re.search(
        r"gaming-?pc|pre-?built|desktop|laptop|notebook|bundle|combo", slug.lower())
    return (recognize(title) or recognize(f"{title} {words}")
            or (recognize(title, hint) if hint else None)
            or (recognize(words, hint) if hint and not whole_system else None))


def run_sitemap(shop_id: str, shop: dict, fetcher: Fetcher, store: Store, result: ShopResult,
                force: bool) -> None:
    urls = _part_urls(shop_id, shop, fetcher, store, result, force)
    pages = store.pages(shop_id)          # url -> {t, p, s, k, c}
    pages = {u: v for u, v in pages.items() if u in set(urls)}

    extra_urls = {str(u) for u in shop.get("sitemap_extra_urls") or []}

    def priority(u: str) -> tuple:
        if u in extra_urls:
            return (-1, 0)   # seeded pages (Advice Macs) are read first, every run
        v = pages.get(u)
        if v is None:
            return (1, 0)                                         # never read
        age = _age_days(v.get("c"))
        if v.get("k") and v.get("s"):                             # in stock: daily, or every other day
            stable = bool(v.get("pc")) and _age_days(v["pc"]) >= STABLE_PRICE_DAYS  # price unchanged for a week
            return (0, -age) if not stable or age >= STABLE_RECHECK_DAYS - 0.25 else (9, 0)
        if v.get("k"):                                            # out of stock: less often the longer it lasts
            if v.get("o"):
                gone = _age_days(v["o"])
                every = next(d for limit, d in OUT_OF_STOCK_RECHECK if gone < limit)
            else:
                every = UNKNOWN_OUT_OF_STOCK_RECHECK
            return (2, -age) if age >= every - 0.25 else (9, 0)
        return (3, -age) if age >= RECHECK_UNRECOGNIZED_DAYS else (9, 0)

    budget = int(shop.get("pages_per_day", 1200))
    queue = [u for u in sorted(urls, key=priority) if priority(u)[0] < 9][:budget]
    log(shop_id, f"reading {len(queue)} of {len(urls)} part pages today")
    failures = 0
    deadline = time.monotonic() + 60 * float(shop.get("max_minutes", 75))
    for u in queue:
        if time.monotonic() > deadline:
            log(shop_id, f"time limit reached after {result.pages_read} pages; the rest wait for tomorrow")
            break
        try:
            html = fetcher.get(u)
            page = _product_page(shop, html)
            failures = 0
        except Blocked:
            pages[u] = {"c": _now().isoformat(timespec="seconds")}
            continue
        except FetchError as exc:
            if exc.status in (404, 410):
                pages.pop(u, None)
                continue
            failures += 1
            result.errors.append(f"{u}: {exc}")
            if failures >= 15:
                result.errors.append("stopped early: too many errors in a row")
                break
            continue
        except Exception as exc:
            failures += 1
            result.errors.append(f"{u}: {exc}")
            continue
        result.pages_read += 1
        if page is None:
            # A reader that returns None (JIB: visible price N/A) means the
            # page has no price today: record the read, yield no offer.
            title = slug_text(u).replace("-", " ")
            pages[u] = {"t": title[:200], "p": None, "s": False, "k": None,
                        "c": _now().isoformat(timespec="seconds")}
            _seen(result, None, title, u, None, False, None)
            continue
        title = page.name or slug_text(u).replace("-", " ")
        slug = slug_text(u)
        model = _recognize_sitemap(title, slug)
        if shop.get("sitemap_tracked_only") and model is not None \
                and model.category not in TRACKED_SITEMAP_CATEGORIES:
            model = None        # tracked categories only
        extra = ""
        if model is None and re.search(r"\b(?:macbook|imac|mac mini|mac studio)\b", title, re.I):
            extra = page_text(html, title, 700)         # Macs: the configuration is in the key features
            model = recognize(f"{title} {extra}")
        before = pages.get(u) or {}
        now_stamp = _now().isoformat(timespec="seconds")
        in_stock = bool(page.in_stock and page.price)
        pages[u] = {"t": title[:200], "p": page.price, "s": in_stock,
                    "k": model.key if model else None, "c": now_stamp}
        if page.note:
            pages[u]["note"] = page.note
        # when the price last changed, and since when it has been out of stock (for how often to re-read)
        pages[u]["pc"] = before.get("pc") if before.get("p") == page.price and before.get("pc") else now_stamp
        if not in_stock:
            pages[u]["o"] = before.get("o") if not before.get("s") and before.get("o") else (
                now_stamp if before.get("s") else before.get("o"))
            if not pages[u]["o"]:
                del pages[u]["o"]
        if extra:
            pages[u]["x"] = extra[:700]
        _seen(result, None, title, u, page.price, bool(page.in_stock and page.price), model)
    store.save_pages(shop_id, pages)

    # today's offers: every page read within the last week
    for u, v in pages.items():
        if v.get("k") and v.get("p") and _age_days(v.get("c")) <= PAGE_KEEP_DAYS:
            slug = slug_text(u)
            model = (_recognize_sitemap(v["t"], slug)
                     or (recognize(f"{v['t']} {v['x']}") if v.get("x") else None))
            if shop.get("sitemap_tracked_only") and model is not None \
                    and model.category not in TRACKED_SITEMAP_CATEGORIES:
                model = None
            if model:
                note = mac_warranty(f"{v['t']} {v.get('x', '')}") if model.category == "mac" else None
                observed_at = datetime.fromisoformat(v["c"]).astimezone(DHAKA).isoformat(timespec="seconds")
                result.items.append(Item(v["t"], u, float(v["p"]), bool(v.get("s")), model,
                                         note=v.get("note") or note, observed_at=observed_at))
    result.complete.update(TRACKED_SITEMAP_CATEGORIES
                           if shop.get("sitemap_tracked_only") else CATEGORIES)
    log(shop_id, f"{len(result.items)} part pages with a price")


# ------------------------------------------------------------------- search

SEARCH_WORDS = {"gpu": "graphics card", "cpu": "processor", "ram": "memory", "ssd": "SSD",
                "mb": "motherboard", "psu": "power supply", "mac": ""}


def _daily_share(models: list[Model], last: dict[str, str], budget: int,
                 every_day: set[str] | frozenset[str] = frozenset(), others_days: int | None = None) -> list[Model]:
    """Today's searches, at most `budget`: every model in the every_day categories (shops.yaml "every_day",
    e.g. graphics cards, processors and Macs), then for each other category either enough models to get
    through all of them in `others_days` days (shops.yaml "others_every"), or without that, the rest of the
    budget shared in proportion to their number of models (at least one each). Within each category the
    longest-unchecked models go first, then the most popular (the order they arrive in)."""
    if len(models) <= budget:
        return sorted(models, key=lambda m: last.get(m.key, ""))
    by_cat: dict[str, list[Model]] = {}
    # longest-unchecked first; among equals keep the caller's order (most-sold in Bangladesh first),
    # so popular models get a US price before obscure ones
    for m in sorted(models, key=lambda m: last.get(m.key, "")):
        by_cat.setdefault(m.category, []).append(m)
    share = {c: len(ms) for c, ms in by_cat.items() if c in every_day}
    rotating = {c: len(ms) for c, ms in by_cat.items() if c not in every_day}
    left = budget - sum(share.values())
    if others_days:
        share.update({c: -(-n // others_days) for c, n in rotating.items()})    # rounded up
    elif rotating and left > 0:
        total = sum(rotating.values())
        exact = {c: left * n / total for c, n in rotating.items()}
        part = {c: max(1, int(v)) for c, v in exact.items()}
        for c in sorted(exact, key=lambda c: exact[c] - int(exact[c]), reverse=True):
            if sum(part.values()) >= left:
                break
            part[c] += 1
        share.update(part)
    # alternate between categories, so a run cut short still has some of each
    queues = [by_cat[c][:share[c]] for c in by_cat if share.get(c)]
    order = [q[i] for i in range(max(map(len, queues))) for q in queues if i < len(q)]
    return order[:budget]


def run_search(shop_id: str, shop: dict, fetcher: Fetcher, store: Store, result: ShopResult,
               models: list[Model]) -> None:
    """Search the shop for each model, oldest-searched first, up to a daily limit."""
    state = store.discovered(shop_id)
    last = state.get("searched", {})
    budget = int(shop.get("searches_per_day", 150))
    order = _daily_share(models, last, budget, frozenset(shop.get("every_day") or ()), shop.get("others_every"))
    reader = extract_amazon if shop.get("parser") == "amazon" else extract_listings
    log(shop_id, f"searching {len(order)} of {len(models)} models today")
    warm_up = getattr(fetcher, "warm_up", None)
    if shop.get("warm_up", True) and order and warm_up and shop.get("home"):
        warm_up(shop["home"])
    failures = 0
    deadline = time.monotonic() + 60 * float(shop.get("max_minutes", 45))
    for m in order:
        if time.monotonic() > deadline:
            log(shop_id, f"time limit reached after {len(result.searched)} searches; the rest wait for tomorrow")
            break
        query = f"{m.name} {SEARCH_WORDS[m.category]}"
        if m.category == "ram":
            query = query.replace(" Laptop", "") + (" laptop" if m.key.endswith("laptop") else " desktop")
        url = shop["search_url"].format(query=quote_plus(query))
        refused = None
        try:
            html = fetcher.get(url)
            found = reader(html, url)
            low = html.lower()
            if not found and ("captcha" in low or "robot check" in low):
                refused = "asked for a captcha"
            elif not found and ("bm-verify" in low or "/_sec/verify" in low or "interstitialchallenge" in low):
                refused = "showed a bot-check page instead of results"
        except Exception as exc:
            refused = str(exc)
        if refused:
            failures += 1
            result.errors.append(f"search '{query}': {refused}")
            if failures >= 3:
                # turned away a few times in a row: pause, then come back as a different browser
                if not getattr(fetcher, "new_identity", lambda: False)():
                    result.errors.append("stopped early: the shop is refusing searches right now")
                    break
                log(shop_id, "refused; pausing, then trying again as a different browser")
                time.sleep(45)
                if warm_up and shop.get("home"):
                    warm_up(shop["home"])
                failures = 0
            continue
        failures = 0
        result.pages_read += 1
        result.searched.add(m.key)
        last[m.key] = _now().isoformat(timespec="seconds")
        for l in found:
            got = recognize(l.name, m.category)
            _seen(result, m.category, l.name, l.url, l.price, l.in_stock, got)
            if got and got.key == m.key:
                result.items.append(Item(l.name, l.url, l.price, l.in_stock, got))
    store.save_discovered(shop_id, {"searched": last})


# ------------------------------------------------------------------- entry point

def _product_page(shop: dict, html: str):
    """The product-page reader for a shop.

    Shops that set ``product_parser`` in shops.yaml get their regional
    reader (see regional_thailand.py); everyone else gets the generic one.
    The import is lazy so the generic code does not depend on the regional
    module at load time (and the regional module does not import this one).
    Returns None only for a JIB N/A-price page.
    """
    if shop.get("product_parser"):
        from .regional_thailand import extract_product_page_for_shop
        return extract_product_page_for_shop(shop, html)
    return extract_product_page(html, currency_hint=shop.get("currency"), require_stock=bool(shop.get("require_stock")))


def run_products(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult) -> None:
    """Read a fixed list of product URLs (config: product_urls).

    Used when a shop has no usable category page or sitemap — e.g. JIB,
    whose sitemap is a self-referential stub that points to itself. Each
    page is parsed with the generic product-page extractor
    (JSON-LD / Open Graph / visible price), so no per-shop HTML is needed.
    """
    for url in shop.get("product_urls", []):
        try:
            page = _product_page(shop, fetcher.get(url))
        except Blocked:
            continue
        except FetchError as exc:
            if exc.status in (404, 410):
                continue
            result.errors.append(f"{url}: {exc}")
            continue
        result.pages_read += 1
        # A reader that returns None (JIB: visible price N/A) means the page
        # has no price today: record the read, yield no item.
        model = recognize(page.name) if page and page.name else None
        _seen(result, model.category if model else None, page.name if page else "",
              url, page.price if page else None, page.in_stock if page else False, model)
        if page is None or page.price is None:
            continue
        result.items.append(Item(page.name, url, page.price, page.in_stock, model, note=page.note))


_SHOPIFY_CAPACITY_LIST = re.compile(
    r"\[[^\]]*/[^\]]*\]|(?:\b\d+(?:\.\d+)?\s*(?:GB|TB|W)\b\s*/\s*)+\d+(?:\.\d+)?\s*(?:GB|TB|W)\b",
    re.I)


def _shopify_variant_model(title: str, variant_title: str, category: str) -> Model | None:
    """The model one variant is, when the variant name carries the capacity.

    Some shops put the size only in the variant ("Apacer DDR4 3200Mhz Desktop
    Memory", variants 8GB/16GB/32GB) or list every size in the title
    ("Samsung 990 Pro 1TB / 2TB / 4TB", variant "2TB"). Reading the title
    alone would price the 2TB variant as the 1TB model, so the size list is
    dropped and the variant's own words decide. Colour-only variants
    ("Black", "OC Edition") fall back to the title's model.
    """
    variant_title = (variant_title or "").strip()
    if variant_title and variant_title.lower() not in ("default", "default title"):
        cleaned = _SHOPIFY_CAPACITY_LIST.sub(" ", title)
        model = recognize(f"{cleaned} {variant_title}", category)
        if model:
            return model
    return recognize(title, category)


def run_shopify(shop_id: str, shop: dict, fetcher: Fetcher, result: ShopResult) -> None:
    """Shopify shops: every product in each category's public products.json feed.

    One request per page of 250 products; each product's variants carry the
    price and stock, so no product page is read. Variants that are different
    models (capacity in the variant name) become separate items, each priced
    by its own cheapest in-stock variant, else its cheapest variant; an item
    is in stock when any of its variants is available. Stock is explicit per
    variant, so nothing is ever assumed in stock without evidence.

    A category is normally a collection handle. A shop with no per-category
    collections (Brightstar: one mixed "pc-components" collection) maps
    several categories to the same handle with a product_types filter, e.g.
    gpu: {handle: pc-components, product_types: [Graphic Card]} — only the
    tracked types are read, everything else in the collection is ignored,
    and the shared feed is fetched once however many categories use it.

    A category may also be a list of handles/dicts when it spans several
    collections: Macs sit in the laptop, desktop and mini-PC collections of
    Dynacore/Anigma/Brightstar (none has an Apple collection), so mac reads
    those feeds and keeps only products recognised as a Mac (MacBook, iMac,
    Mac mini, Mac Studio) — other laptops/desktops and Mac accessories in
    the same feeds are never recorded.
    """
    base = shop["home"].rstrip("/")
    feed_cache: dict[str, tuple[list | None, str | None]] = {}
    for category in CATEGORIES:
        entry = shop.get("categories", {}).get(category)
        if not entry:
            continue
        entries = entry if isinstance(entry, list) else [entry]
        count = 0
        read_ok = True
        seen_handles: set[str] = set()
        for one in entries:
            if isinstance(one, dict):
                handle = one.get("handle") or ""
                product_types = {str(x).strip().lower()
                                 for x in one.get("product_types") or []}
            else:
                handle, product_types = str(one), set()
            if not handle:
                read_ok = False
                continue
            for page in range(1, int(shop.get("max_pages", 10)) + 1):
                url = f"{base}/collections/{handle}/products.json?limit=250&page={page}"
                if url not in feed_cache:
                    try:
                        data = json.loads(fetcher.get(url))
                        feed_cache[url] = (data.get("products") or [], None)
                        result.pages_read += 1
                    except Exception as exc:
                        feed_cache[url] = (None, str(exc))
                products, error = feed_cache[url]
                if error is not None or products is None:
                    result.errors.append(f"{category} page {page}: {error}")
                    read_ok = False
                    break
                for p in products:
                    if product_types and str(p.get("product_type") or "").strip().lower() not in product_types:
                        continue
                    title = (p.get("title") or "").strip()
                    if not title:
                        continue
                    product_handle = str(p.get("handle") or "")
                    if product_handle and product_handle in seen_handles:
                        continue    # same product in two of the category's collections
                    # Group the variants by the model each one is, so a capacity
                    # variant is never priced as a different model.
                    groups: dict[str, dict] = {}
                    for v in p.get("variants") or []:
                        try:
                            price = float(str(v.get("price")).replace(",", ""))
                        except (TypeError, ValueError):
                            continue
                        if price <= 0:
                            continue
                        variant_title = str(v.get("title") or "").strip()
                        model = _shopify_variant_model(title, variant_title, category)
                        key = model.key if model else ""
                        group = groups.setdefault(key, {"model": model, "pairs": []})
                        group["pairs"].append((price, bool(v.get("available")), variant_title))
                    if not groups:
                        continue
                    if category == "mac" and not any(
                            g["model"] and g["model"].category == "mac"
                            for g in groups.values()):
                        continue    # mixed laptop/desktop feed: Macs only
                    if product_handle:
                        seen_handles.add(product_handle)
                    # Handles can hold non-ASCII (Vii PC has a ™ in one); quote it.
                    url_p = base + "/products/" + quote(product_handle, safe="-")
                    title_model = recognize(title, category)
                    for group in groups.values():
                        pairs = group["pairs"]
                        live = [(price, vt) for price, ok, vt in pairs if ok]
                        price, variant_title = min(live) if live else min(
                            (price, vt) for price, _ok, vt in pairs)
                        model = group["model"]
                        shown = title
                        if (model and variant_title
                                and variant_title.lower() not in ("default", "default title")
                                and (len(groups) > 1 or title_model is None
                                     or model.key != title_model.key)):
                            shown = f"{title} ({variant_title})"
                        result.items.append(Item(shown, url_p, price, bool(live), model))
                        _seen(result, category, shown, url_p, price, bool(live), model)
                        count += 1
                if len(products) < 250:
                    break
        log(shop_id, f"{category}: {count} products")
        if read_ok:
            result.complete.add(category)


def run_pricelist(shop_id: str, shop: dict, fetcher: Fetcher, store: Store, result: ShopResult) -> None:
    """Record a merchant price-list edition without publishing product offers."""
    url = shop.get("pricelist_url", "")
    found = store.discovered(shop_id)
    try:
        index = shop.get("pricelist_index")
        if index:
            page = BeautifulSoup(fetcher.get(index), "html.parser")
            editions = set()
            for link in page.select("a[href]"):
                target = urljoin(index, link["href"]).split("#", 1)[0]
                if target.split("?", 1)[0] == url:
                    editions.add(target)
            if len(editions) != 1:
                raise FetchError("Expected one component price-list edition on the merchant index")
            url = editions.pop()
        body, last_modified = fetcher.get_bytes(url)
        if index and not body.startswith(b"%PDF-"):
            raise FetchError("Component price-list download is not a PDF")
    except Blocked as exc:
        result.errors.append(f"pricelist {url}: {exc}")
        result.ok = False
        return
    except FetchError as exc:
        result.errors.append(f"pricelist {url}: {exc}")
        result.ok = False
        return
    digest = hashlib.sha256(body).hexdigest()
    previous = found.get("pricelist", {})
    found["pricelist"] = {
        "url": url, "sha256": digest, "bytes": len(body),
        "last_modified": last_modified, "seen": _now().isoformat(timespec="seconds"),
    }
    store.save_discovered(shop_id, found)
    result.ok = True
    if previous.get("sha256") is None:
        result.notes.append(f"pricelist first seen: edition {digest[:12]} ({len(body)} bytes)")
    elif previous["sha256"] != digest:
        result.notes.append(f"pricelist changed: new edition {digest[:12]} ({len(body)} bytes)")
    else:
        result.notes.append(f"pricelist unchanged: edition {digest[:12]} ({len(body)} bytes)")


def run_shop(shop_id: str, shop: dict, fetcher: Fetcher, store: Store, refresh_sitemaps: bool = False,
             models: list[Model] | None = None) -> ShopResult:
    result = ShopResult(shop_id)
    try:
        method = shop["method"]
        if method == "listing":
            run_listing(shop_id, shop, fetcher, result)
        elif method == "sitemap":
            run_sitemap(shop_id, shop, fetcher, store, result, refresh_sitemaps)
        elif method == "search":
            run_search(shop_id, shop, fetcher, store, result, models or [])
        elif method == "woocommerce":
            run_woocommerce(shop_id, shop, fetcher, result)
        elif method == "saleecom":
            run_saleecom(shop_id, shop, fetcher, result, store)
        elif method == "products":
            run_products(shop_id, shop, fetcher, result)
        elif method == "shopify":
            run_shopify(shop_id, shop, fetcher, result)
        elif method == "pricelist":
            run_pricelist(shop_id, shop, fetcher, store, result)
    except Exception as exc:  # never let one shop stop the others
        result.errors.append(f"stopped: {exc}")
    result.requests = fetcher.requests_made
    recognized = sum(1 for it in result.items if it.model)
    log(shop_id, f"done: {len(result.items)} listings, {recognized} recognised, "
                 f"{result.requests} requests, {len(result.errors)} problems")
    return result

