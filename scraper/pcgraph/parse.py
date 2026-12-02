"""Read prices out of shop web pages.

Instead of hard-coding each shop's HTML classes (which break whenever a shop
redesigns), the parser looks for things every shop page has:

* a price is a short piece of text like "65,000৳", "Tk 31,500", "₹56,500"
  or "$519.99";
* an old price is crossed out (<del>, <s>, line-through) or labelled
  "Regular price", "MRP", "Save", "EMI"...;
* on a listing page, each product "card" is the smallest block that holds one
  product link and a price;
* on a product page, the price sits just after the <h1> title, and many shops
  also publish it in structured data (JSON-LD).
"""

from __future__ import annotations

import json
import math
import re
import html as html_lib
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

# AED/SGD/MYR/THB/RM/฿ are the regional shops from issue #21 (UAE, Singapore,
# Malaysia, Thailand). "rm" is guarded with word boundaries so words ending
# in "rm" (firm, harm, form) followed by a number are not read as a price.
CURRENCY = r"(?:৳|tk\.?|bdt|₹|rs\.?|inr|us\$|\$|usd|aed|sgd|myr|thb|(?<![a-z])rm(?![a-z])|฿)"
PRICE_TEXT = re.compile(
    rf"(?P<label>[^\d৳₹$฿]{{0,30}}?)\s*"
    rf"(?P<c1>{CURRENCY})?\s*"
    rf"(?P<num>\d[\d,]*(?:\.\d{{1,2}})?)\s*"
    rf"(?P<c2>{CURRENCY})?\s*"
    rf"(?:/-|\.-)?\s*(?:[–-]\s*)?(?:\([^)]{{0,20}}\))?",
    re.IGNORECASE,
)

# A label containing one of these words marks a price that is NOT what you pay today.
OLD_LABEL_WORDS = {"regular", "old", "was", "mrp", "list", "original", "save",
                   "saving", "saved", "emi", "before", "official", "market", "installment"}
# CSS class pieces that mark old / struck-through prices.
OLD_CLASS_WORDS = {"old", "regular", "was", "mrp", "strike", "through", "compare",
                   "list", "save", "saving", "emi", "before", "original", "crossed",
                   "del", "strikethrough", "reg", "installment"}
STRUCK_TAGS = {"del", "s", "strike"}

UNAVAILABLE = ("out of stock", "out-of-stock", "stock out", "sold out", "upcoming",
               "up coming", "coming soon", "pre order", "pre-order", "preorder",
               "call for price", "discontinued", "not available", "notify me",
               "สินค้าหมด")  # Thai: "product out of stock" (GIST Store stock pill)

MIN_NAME_LEN = 15  # product links have long names; menu links are short


@dataclass
class Listing:
    name: str
    url: str
    price: float
    in_stock: bool


@dataclass
class ProductPage:
    name: str
    price: float | None
    in_stock: bool
    source: str  # which method found the price: "visible", "jsonld" or "meta"
    note: str | None = None  # regional readers only, e.g. Advice "online-only"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_price_text(text: str, currency_hint: str | None = None) -> tuple[float, bool] | None:
    """Return (value, is_old) if `text` is just a price, else None.

    A bare number with no currency marker is only a price when `currency_hint`
    (the shop's configured currency) is given AND the number has a thousands
    separator — "46,900.-" on JIB, not a year like 2026 or a rating like 5.
    """
    s = _clean(text)
    if not s or len(s) > 45:
        return None
    m = PRICE_TEXT.fullmatch(s)
    if not m:
        return None
    if not (m.group("c1") or m.group("c2")):
        if not currency_hint or "," not in m.group("num"):
            return None
    try:
        value = float(m.group("num").replace(",", ""))
    except ValueError:
        return None
    if value <= 0:
        return None
    label_words = set(re.findall(r"[a-z]+", (m.group("label") or "").lower()))
    return value, bool(label_words & OLD_LABEL_WORDS)


def _class_words(el: Tag) -> set[str]:
    words: set[str] = set()
    for cls in el.get("class") or []:
        words.update(re.split(r"[-_\s]+", cls.lower()))
    return words


def _looks_struck(el: Tag) -> bool:
    if el.name in STRUCK_TAGS:
        return True
    if _class_words(el) & OLD_CLASS_WORDS:
        return True
    return "line-through" in (el.get("style") or "").replace(" ", "").lower()


def _is_old(el: Tag, container: Tag) -> bool:
    """Is this price crossed out, by itself, a parent, or a child element?"""
    node: Tag | None = el
    while node is not None and node is not container:
        if _looks_struck(node):
            return True
        node = node.parent
    return any(_looks_struck(child) for child in el.find_all(True))


def price_candidates(container: Tag, currency_hint: str | None = None) -> list[tuple[float, bool, Tag]]:
    """Every price-looking element inside `container`: (value, is_old, element)."""
    found = []
    for el in container.find_all(True):
        if el.name in ("script", "style", "noscript", "svg", "option", "select"):
            continue
        parsed = parse_price_text(el.get_text(""), currency_hint)
        if parsed is None:
            continue
        value, old_by_label = parsed
        found.append((value, old_by_label or _is_old(el, container), el))
    return found


def is_unavailable(text: str) -> bool:
    t = _clean(text).lower()
    return any(phrase in t for phrase in UNAVAILABLE)


def _explicit_stock(availability: str) -> bool:
    token = re.sub(r"[^a-z]", "", availability.lower().rstrip("/").rsplit("/", 1)[-1])
    return token in {"instock", "limitedavailability"}


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _same_site(a: str, b: str) -> bool:
    return urlparse(a).netloc.removeprefix("www.") == urlparse(b).netloc.removeprefix("www.")


# ---------------------------------------------------------------- listing pages

def extract_listings(html: str, page_url: str, currency_hint: str | None = None, *, require_stock: bool = False) -> list[Listing]:
    """All products (name, link, current price, stock) on a category or search page."""
    soup = _soup(html)
    for junk in soup(["script", "style", "noscript", "svg"]):
        junk.decompose()

    names: dict[str, str] = {}
    anchors: dict[str, Tag] = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(page_url, a["href"]).split("#", 1)[0]
        if not href.startswith("http") or not _same_site(href, page_url):
            continue
        name = _clean(a.get_text(" ")) or _clean(a.get("title", ""))
        if not name:
            img = a.find("img", alt=True)
            name = _clean(img["alt"]) if img else ""
        if len(name) > len(names.get(href, "")):
            names[href] = name
            anchors[href] = a

    product_hrefs = {h for h, n in names.items() if len(n) >= MIN_NAME_LEN}

    def hrefs_inside(node: Tag) -> set[str]:
        out = set()
        for a in node.find_all("a", href=True):
            h = urljoin(page_url, a["href"]).split("#", 1)[0]
            if h in product_hrefs:
                out.add(h)
        return out

    listings: list[Listing] = []
    for href in product_hrefs:
        node: Tag | None = anchors[href]
        # The anchor itself may be the card: Banana IT wraps the whole
        # product card in the product link, so its parent is already the
        # grid. Check the anchor first, then climb up to 8 parents.
        for _ in range(9):
            if node is None or node.name in ("body", "html", "[document]"):
                break
            if len(hrefs_inside(node)) > 1:
                break  # grew past the card into the grid
            current = [v for v, old, _ in price_candidates(node, currency_hint) if not old]
            if not current:
                node = node.parent
                continue  # nothing yet, or only a "Save ৳..." badge / old price: keep climbing
            card_text = _clean(node.get_text(" "))
            in_stock = not is_unavailable(card_text)
            if in_stock and require_stock:
                in_stock = (
                    not re.search(r"\bnot (?:currently )?in stock\b", card_text, re.I)
                    and bool(re.search(r"\b(?:in stock|limited availability)\b", card_text, re.I))
                )
            listings.append(Listing(
                name=names[href],
                url=href,
                price=min(current),
                in_stock=in_stock,
            ))
            break
    if not listings:
        # no product cards in the HTML: the page may carry its products as script data instead
        listings = extract_embedded(html, page_url, require_stock=require_stock) or extract_flight_products(html, page_url, require_stock=require_stock)
    return listings


# ---------------------------------------------------------------- product pages

def _jsonld_product(soup: BeautifulSoup) -> dict | None:
    def walk(obj):
        if isinstance(obj, list):
            for item in obj:
                yield from walk(item)
        elif isinstance(obj, dict):
            kind = obj.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "Product" in kinds:
                yield obj
            for key in ("@graph", "mainEntity", "itemListElement"):
                if key in obj:
                    yield from walk(obj[key])

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "", strict=False)
        except (ValueError, TypeError):
            continue
        for product in walk(data):
            offers = product.get("offers") or {}
            offer_list = offers if isinstance(offers, list) else [offers]
            prices, availability = [], ""
            for offer in offer_list:
                if not isinstance(offer, dict):
                    continue
                for key in ("price", "lowPrice"):
                    raw = offer.get(key)
                    if raw not in (None, ""):
                        try:
                            prices.append(float(str(raw).replace(",", "")))
                        except ValueError:
                            pass
                        break
                availability = availability or str(offer.get("availability") or "")
            return {
                "name": _clean(str(product.get("name") or "")),
                "price": min(p for p in prices if p > 0) if any(p > 0 for p in prices) else None,
                "availability": availability.lower(),
            }
    return None



def allit_offers(html: str) -> list[tuple[str, float, bool]]:
    """Require the SKU, payable MYR price and stock to describe the same variant."""
    soup = _soup(html)
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.get_text())
        except ValueError:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "Product":
                continue
            offers = node.get("offers", [])
            offers = offers if isinstance(offers, list) else [offers]
            rows = []
            for offer in offers:
                if not isinstance(offer, dict) or offer.get("priceCurrency") != "MYR":
                    continue
                title = offer.get("name") or (node.get("name") if len(offers) == 1 else None)
                if not isinstance(title, str) or not title.strip():
                    continue
                try:
                    price = float(str(offer["price"]).replace(",", ""))
                except (KeyError, TypeError, ValueError):
                    continue
                if not math.isfinite(price) or price <= 0:
                    continue
                stock = str(offer.get("availability", "")).rsplit("/", 1)[-1]
                rows.append((title, price, stock == "InStock"))
            if rows:
                return rows
    return []


def extract_product_page(html: str, currency_hint: str | None = None, *, require_stock: bool = False) -> ProductPage:
    """Name, current price and stock from a single product's page."""
    soup = _soup(html)
    ld = _jsonld_product(soup)

    meta_price = None
    for attrs in ({"property": "product:price:amount"}, {"itemprop": "price"}):
        tag = soup.find(attrs=attrs)
        if tag is not None:
            raw = tag.get("content") or tag.get_text("")
            try:
                meta_price = float(str(raw).replace(",", "").strip())
                break
            except ValueError:
                pass
    # An Open Graph price of 0 means "out of stock, no price" on some shops
    # (Microless); it is not a price.
    if meta_price is not None and meta_price <= 0:
        meta_price = None

    # Open Graph availability is the stock signal when JSON-LD has none
    # (Microless and Advice publish price + availability only as OG meta).
    meta_availability = ""
    for prop in ("product:availability", "og:availability"):
        tag = soup.find("meta", attrs={"property": prop})
        if tag is not None:
            meta_availability = str(tag.get("content") or "").lower()
            break

    for junk in soup(["script", "style", "noscript", "svg"]):
        junk.decompose()

    h1 = soup.find("h1")
    name = (ld or {}).get("name") or (_clean(h1.get_text(" ")) if h1 else "")
    if not name and soup.title:
        name = _clean(soup.title.get_text(" "))

    visible, region_text = None, ""
    if h1 is not None:
        order = {id(el): i for i, el in enumerate(soup.find_all(True))}
        h1_pos = order.get(id(h1), 0)
        node: Tag | None = h1
        for _ in range(8):
            node = node.parent if node is not None else None
            if node is None or node.name in ("html", "[document]"):
                break
            current = [(order.get(id(el), 0), v) for v, old, el in price_candidates(node, currency_hint) if not old]
            if not current:
                continue
            after = sorted(p for p in current if p[0] > h1_pos)
            # the first few prices after the title; the smallest of them is today's price
            # (handles shops that print the old price first without crossing it out)
            nearby = [v for _, v in after][:3] or [v for _, v in current]
            visible = min(nearby)
            region_text = node.get_text(" ")
            break

    ld_price = (ld or {}).get("price")
    if visible and ld_price and abs(visible - ld_price) / ld_price > 0.4:
        price, source = ld_price, "jsonld"  # visible pick looks wrong; trust structured data
    elif visible:
        price, source = visible, "visible"
    elif ld_price:
        price, source = ld_price, "jsonld"
    else:
        price, source = meta_price, "meta"

    availability = (ld or {}).get("availability", "") or meta_availability
    if require_stock:
        in_stock = _explicit_stock(availability)
    elif availability:
        # Values arrive as schema.org URLs (".../OutOfStock"), plain words
        # ("out of stock") or hyphenated ("out-of-stock"): flatten
        # before matching so all three forms are recognised.
        flat = availability.lower().replace(" ", "").replace("-", "")
        in_stock = not any(w in flat for w in ("outofstock", "soldout", "discontinued", "preorder"))
    else:
        in_stock = not is_unavailable(region_text) if region_text else True

    return ProductPage(name=name, price=price, in_stock=in_stock, source=source)


def sitemap_locations(xml: str) -> tuple[bool, list[tuple[str, str]]]:
    """Return (is_index, [(url, lastmod)]) from a sitemap XML document."""
    is_index = "<sitemapindex" in xml[:2000].lower()
    entries = []
    for block in re.findall(r"<(?:url|sitemap)\b[^>]*>(.*?)</(?:url|sitemap)>", xml, re.S | re.I):
        loc = re.search(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", block, re.S | re.I)
        if not loc:
            continue
        mod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S | re.I)
        entries.append((loc.group(1).strip().replace("&amp;", "&"), mod.group(1) if mod else ""))
    return is_index, entries


# ---------------------------------------------------------------- data embedded in scripts
# Modern shop sites (e.g. Best Buy) ship their product list as JSON inside <script> tags
# and draw the page with JavaScript. This reads that JSON directly, no browser needed.

_PRICE_KEYS = ("customerPrice", "currentPrice", "salePrice", "finalPrice", "price")
_IN_STOCK_BUTTONS = {"ADD_TO_CART", "ADD_TO_CART_V2", "BUY_NOW"}


def _script_json(soup: BeautifulSoup):
    decoder = json.JSONDecoder()
    for script in soup.find_all("script"):
        text = script.string or script.get_text() or ""
        if not text or len(text) < 50:
            continue
        if script.get("type") in ("application/json", "application/ld+json"):
            try:
                yield json.loads(text)
            except ValueError:
                pass
            continue
        if "self.__next_f.push" in text:  # Next.js streaming payload
            for m in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)", text, re.S):
                try:
                    arr = json.loads(m.group(1))
                except ValueError:
                    continue
                if len(arr) > 1 and isinstance(arr[1], str):
                    for line in arr[1].split("\n"):
                        body = line.split(":", 1)[-1]
                        if body[:1] in "[{":
                            try:
                                yield json.loads(body)
                            except ValueError:
                                pass
            continue
        # JavaScript allows a bare `undefined`, JSON does not
        text = re.sub(r"(?<=[:\[,])\s*undefined(?=\s*[,}\]])", "null", text)
        for m in re.finditer(r"(?:\.push\(|=\s*)(?=[\[{])", text):
            try:
                obj, _ = decoder.raw_decode(text, m.end())
                yield obj
            except ValueError:
                pass


def _is_product(d: dict) -> bool:
    kind = d.get("__typename") or d.get("@type")
    return kind == "Product" or (isinstance(kind, list) and "Product" in kind)


def _find(obj, keys: tuple, depth: int = 0):
    """First non-empty value for any of `keys`, without wandering into other products."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if v not in (None, "", 0, 0.0, [], {}):
                return v
        for v in obj.values():
            if isinstance(v, dict) and _is_product(v):
                continue
            found = _find(v, keys, depth + 1)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj[:20]:
            if isinstance(v, dict) and _is_product(v):
                continue
            found = _find(v, keys, depth + 1)
            if found is not None:
                return found
    return None


def _number(obj, keys: tuple, depth: int = 0) -> float | None:
    """First positive number stored under any of `keys` (looking inside nested price objects)."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v)
            if isinstance(v, str):
                try:
                    num = float(v.replace(",", ""))
                    if num > 0:
                        return num
                except ValueError:
                    pass
        for v in obj.values():
            if isinstance(v, dict) and _is_product(v):
                continue
            if isinstance(v, (dict, list)):
                found = _number(v, keys, depth + 1)
                if found is not None:
                    return found
    elif isinstance(obj, list):
        for v in obj[:20]:
            if isinstance(v, dict) and _is_product(v):
                continue
            found = _number(v, keys, depth + 1)
            if found is not None:
                return found
    return None


def _merge(into: dict, more: dict) -> None:
    """Fill gaps in `into` from `more` (shops often split one product into several pieces)."""
    for k, v in more.items():
        if k not in into or into[k] in (None, "", [], {}):
            into[k] = v
        elif isinstance(into[k], dict) and isinstance(v, dict) and not _is_product(v):
            _merge(into[k], v)


def _product_id(d: dict):
    for key in ("skuId", "sku", "productId", "productID", "itemId", "@id"):
        if d.get(key):
            return f"{key}:{d[key]}"
    return None


def _walk_products(obj, out: list, depth: int = 0):
    if depth > 40:
        return
    if isinstance(obj, dict):
        if _is_product(obj):
            out.append(obj)
        for v in obj.values():
            _walk_products(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _walk_products(v, out, depth + 1)


def extract_embedded(html: str, page_url: str, *, require_stock: bool = False) -> list[Listing]:
    """Products described in the page's script data (name, link, price, stock)."""
    soup = _soup(html)
    pieces: list[dict] = []
    for blob in _script_json(soup):
        _walk_products(blob, pieces)
    merged: dict = {}
    found: list[dict] = []
    for piece in pieces:
        pid = _product_id(piece)
        if pid is None:
            found.append(piece)
        elif pid in merged:
            _merge(merged[pid], piece)
        else:
            merged[pid] = dict(piece)
            found.append(merged[pid])

    best: dict[str, Listing] = {}
    for p in found:
        name = p.get("name")
        if isinstance(name, dict):
            name = name.get("short") or name.get("title") or name.get("value")
        url = p.get("url")
        if isinstance(url, dict):
            url = url.get("pdp") or url.get("url") or url.get("href")
        if not isinstance(name, str) or not isinstance(url, str) or len(name) < MIN_NAME_LEN:
            continue
        price = _number(p, _PRICE_KEYS)
        if price is None:
            continue
        button = _find(p, ("buttonState",))
        availability = str(_find(p, ("availability",)) or "").lower()
        flat = availability.replace(" ", "").replace("-", "")
        explicit_out = any(w in flat for w in ("outofstock", "soldout", "discontinued", "preorder"))
        if require_stock and explicit_out:
            # strict shops: an explicit out-of-stock availability beats a buy button
            in_stock = False
        elif isinstance(button, str):
            in_stock = button.upper() in _IN_STOCK_BUTTONS
        elif require_stock:
            in_stock = _explicit_stock(availability)
        elif availability:
            in_stock = not any(w in availability for w in ("outofstock", "soldout", "discontinued", "preorder"))
        else:
            # no button and no availability evidence: only count it in stock
            # when the shop does not require affirmative stock evidence
            in_stock = not require_stock
        full = urljoin(page_url, url)
        listing = Listing(name=_clean(name), url=full, price=price, in_stock=in_stock)
        old = best.get(full)
        if old is None or (listing.in_stock, -listing.price) > (old.in_stock, -old.price):
            best[full] = listing
    return list(best.values())


# ---------------------------------------------------------------- Amazon search pages

def extract_amazon(html: str, page_url: str) -> list[Listing]:
    """Products on an Amazon search page: brand + title, new-item price, link to the product."""
    soup = _soup(html)
    out: list[Listing] = []
    for card in soup.select('div[data-component-type="s-search-result"]'):
        asin = card.get("data-asin")
        if not asin:
            continue
        recipe = card.select_one('[data-cy="title-recipe"]') or card
        parts = []
        for h in recipe.select("h2"):
            text = _clean(h.get("aria-label") or h.get_text(" ", strip=True))
            if text and text not in parts:
                parts.append(text)
        name = " ".join(parts)
        if parts and len(parts) > 1 and parts[1].lower().startswith(parts[0].lower()):
            name = parts[1]
        price_el = card.select_one("span.a-price:not(.a-text-price) span.a-offscreen")
        if not name or not price_el:
            continue
        parsed = parse_price_text(price_el.get_text())
        if not parsed or parsed[1]:
            continue
        base = f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}"
        out.append(Listing(name=name, url=f"{base}/dp/{asin}", price=parsed[0], in_stock=True))
    return out


# ---------------------------------------------------------------- Next.js shops (flight data) and Mac pages

def next_flight(html: str) -> str:
    """The data a Next.js (app router) page carries in self.__next_f.push([1, "..."]) scripts, joined."""
    out = []
    for chunk in re.findall(r'self\.__next_f\.push\(\[1,\s*"(.*?)"\]\)', html, re.S):
        try:
            out.append(json.loads(f'"{chunk}"'))
        except ValueError:
            continue
    return "".join(out)


def extract_flight_products(html: str, page_url: str, *, require_stock: bool = False) -> list[Listing]:
    """Category pages that ship their product list as data: "products":[{"name", "slug", "price",
    "discounted_price", "stockStatus"}, ...] (Gadget & Gear)."""
    flight = next_flight(html)
    out: list[Listing] = []
    dec = json.JSONDecoder()
    for m in re.finditer(r'"products":\[', flight):
        try:
            arr, _ = dec.raw_decode(flight[m.end() - 1:])
        except ValueError:
            continue
        for p in arr if isinstance(arr, list) else []:
            if not isinstance(p, dict) or not p.get("name") or not p.get("slug"):
                continue
            price = p.get("discounted_price") or p.get("price") or 0
            try:
                price = float(price)
            except (TypeError, ValueError):
                continue
            stock = str(p.get("stockStatus", "")).lower()
            available = _explicit_stock(stock) if require_stock else "out" not in stock and "coming" not in stock
            out.append(Listing(name=_clean(html_lib.unescape(p["name"])),
                               url=urljoin(page_url, f"/product/{p['slug']}"), price=price,
                               in_stock=price > 0 and available))
    seen, unique = set(), []
    for l in out:
        if l.url not in seen:
            seen.add(l.url)
            unique.append(l)
    return unique


def page_text(html: str, start: str = "", length: int = 1800) -> str:
    """Visible text of a page; from the first mention of `start` (the product's name) when given."""
    soup = _soup(html)
    for junk in soup(["script", "style", "noscript", "svg", "header", "nav", "footer"]):
        junk.decompose()
    text = _clean(soup.get_text(" "))
    if start:
        i = text.find(start[:40])
        if i >= 0:
            return text[i:i + length]
    return text[:length]


def extract_variants(html: str) -> list[tuple[str, float, bool]]:
    """Product pages listing each configuration with its own price, as data:
    {"status": "in-stock", ..., "values": [{"name": {"en": "16/512GB"}, ..., "option": {"name": {"en": "Storage"}}}],
     "prices": [{"price": {"value": 167499}}]} (Apple Gadgets). -> [(variant words, price, in stock)]"""
    flight = next_flight(html) or html.replace('\\"', '"')
    out = []
    pat = re.compile(r'"status":"([a-z-]+)","purchasable":"[a-z]+".{0,600}?"values":\[(.*?)\],"prices":\[\{.{0,400}?"price":\{"value":(\d+(?:\.\d+)?)', re.S)
    for status, values, price in pat.findall(flight):
        words = re.findall(r'"name":\{"en":"([^"]+)"[^}]*\},"created_at":"[^"]*","updated_at":"[^"]*","option":\{"id":\d+,"name":\{"en":"([^"]+)"', values)
        parts = [v for v, opt in words if opt.lower() != "color"]
        if parts:
            out.append((" ".join(parts), float(price), status in ("in-stock", "online-order", "pre-order") and status != "pre-order"))
    # one row per configuration (colours repeat it): keep the cheapest in-stock price
    best: dict[str, tuple[str, float, bool]] = {}
    for words, price, ok in out:
        cur = best.get(words)
        if cur is None or (ok, -price) > (cur[2], -cur[1]):
            best[words] = (words, price, ok)
    return list(best.values())

