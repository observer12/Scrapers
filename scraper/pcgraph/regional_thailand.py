"""Thailand product-page readers for JIB and Advice (issue #21).

Why this module exists: the generic product-page reader
(:func:`pcgraph.parse.extract_product_page`) cannot do the job for either
Thai shop, as demonstrated by the synthetic fixtures in
``scraper/tests/fixtures/regional/`` (modeled on the 2026-11-19 probe,
re-verified 2026-11-20):

* Advice prints several ฿ figures next to the title — regular price,
  online-only price, the amount saved (``ประหยัด ฿30``) and a monthly
  installment (``เริ่มต้น ฿1,005 / เดือน``). The generic reader takes the
  smallest visible price near the title, so it reads the *saving* (฿30)
  as the price. Advice also publishes the real price in Open Graph
  metadata (``product:price:amount`` = the online-only price, plus
  ``product:availability``), which the generic reader only uses when no
  visible price and no JSON-LD exist. :func:`extract_advice_product_page`
  therefore prefers the Open Graph price whenever it is present.
* JIB shows a visible price of ``N/A`` (``ราคาล่าสุดเมื่อ 2026-11-14`` =
  last price 14 Nov 2026) while its JSON-LD still carries a stale price
  (13,900 THB). The generic reader trusts the JSON-LD price, so a page
  with no price today would still yield an item carrying that stale
  figure. :func:`extract_jib_product_page` returns ``None`` for an
  N/A-price page, so no item is produced at all. Pages whose JSON-LD
  says OutOfStock but whose visible price is present still yield an
  (out-of-stock) item — the stock signal is kept, only the no-price
  case is dropped.

Wiring (coordinator-owned, in ``scraper/pcgraph/sources.py``).
``sources._product_page`` calls :func:`extract_product_page_for_shop`
when a shop sets ``product_parser: jib`` or ``product_parser: advice`` in
shops.yaml, and the normal ``run_products`` / ``run_sitemap`` loops apply:
a ``None`` page (JIB, visible price N/A) is recorded in ``seen`` and yields
no item, and an Advice item carries ``note="online-only"`` (set on the
:class:`pcgraph.parse.ProductPage` by the extractor below). Until that
wiring, merging the ``shops.yaml`` snippet alone would run both shops
through the generic reader: Advice would record ฿30-style prices and JIB
would record stale JSON-LD prices for N/A pages.

Advice offers are online-only: the site labels them ``ราคาเฉพาะออนไลน์``
(``*ราคานี้เฉพาะออนไลน์เท่านั้น`` = this price is online-only). Items
read from Advice are therefore tagged ``note="online-only"`` by
:func:`extract_advice_product_page`. Branch-specific offers are excluded by
robots.txt (``/branch-a999`` and ``/branch-u999`` are disallowed) and
must never be configured as URLs; the Fetcher would refuse them anyway.

JIB stock uncertainty (probe 2026-11-19, re-verified 2026-11-20): every
GPU checked had JSON-LD ``OutOfStock`` and no Thai stock wording was
observed anywhere on the site, so the JSON-LD availability stream may
be stale or broken. Out-of-stock items are recorded as seen but never
reach a price history (``run.py`` only saves in-stock offers), so a
wrong OutOfStock costs coverage, not a wrong price. True stock state
still needs a live-browser check; see the Thailand report.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace

from bs4 import BeautifulSoup

from .parse import ProductPage, _jsonld_product, _soup, extract_product_page

__all__ = [
    "EXTRACTORS",
    "advice_online_only",
    "extract_advice_product_page",
    "extract_gist_product_page",
    "extract_itcity_product_page",
    "extract_jib_product_page",
    "extract_product_page_for_shop",
    "jib_visible_price_is_na",
]

# ------------------------------------------------------------------- Advice

_ONLINE_ONLY = ("ราคาเฉพาะออนไลน์", "ราคานี้เฉพาะออนไลน์เท่านั้น")
_OG_AVAILABILITY = ("product:availability", "og:availability")


def advice_online_only(html: str) -> bool:
    """True when the page labels its price online-only (``ราคาเฉพาะออนไลน์``)."""
    text = BeautifulSoup(html, "lxml").get_text(" ")
    return any(phrase in text for phrase in _ONLINE_ONLY)


def _og_price_and_stock(html: str) -> tuple[float | None, bool | None]:
    """(Open Graph price, in-stock?) from ``product:price:amount`` / availability.

    Returns (None, None) when the page carries no Open Graph price.
    """
    soup = BeautifulSoup(html, "lxml")
    amount = None
    for attrs in ({"property": "product:price:amount"}, {"property": "og:price:amount"}):
        tag = soup.find("meta", attrs=attrs)
        if tag is not None:
            try:
                amount = float(str(tag.get("content") or "").replace(",", "").strip())
                break
            except ValueError:
                pass
    currency = soup.find("meta", attrs={"property": "product:price:currency"})
    if currency and str(currency.get("content", "")).strip().upper() != "THB":
        return None, None
    if amount is None or not math.isfinite(amount) or amount <= 0:
        return None, None
    in_stock = None
    for prop in _OG_AVAILABILITY:
        tag = soup.find("meta", attrs={"property": prop})
        if tag is not None:
            availability = str(tag.get("content") or "").rsplit("/", 1)[-1].lower()
            in_stock = re.sub(r"[\s_-]+", "", availability) == "instock"
            break
    return amount, in_stock


def extract_advice_product_page(html: str, currency_hint: str | None = "THB") -> ProductPage:
    """Advice product page: the Open Graph price is the online-only price.

    Publish only an explicit in-stock THB offer. Keep the online-only label when present.
    """
    page = extract_product_page(html, currency_hint=currency_hint)
    og_price, og_stock = _og_price_and_stock(html)
    # The visible minimum can be a saving or a monthly payment.
    page = ProductPage(name=page.name, price=og_price, in_stock=og_stock is True,
                       source="meta")
    if advice_online_only(html):
        page = replace(page, note="online-only")
    return page


# ------------------------------------------------------------------- JIB

# "last price on <date>" next to an N/A visible price: the JSON-LD price
# beside it is the last known price, not today's price.
_NA_PRICE = re.compile(r"N/A.{0,80}ราคาล่าสุดเมื่อ|ราคาล่าสุดเมื่อ.{0,80}N/A", re.S)


def jib_visible_price_is_na(html: str) -> bool:
    """True when JIB's visible price block says N/A with a last-price date."""
    soup = BeautifulSoup(html, "lxml")
    for junk in soup(["script", "style", "noscript", "svg"]):
        junk.decompose()
    return bool(_NA_PRICE.search(soup.get_text(" ")))


def extract_jib_product_page(html: str,
                             currency_hint: str | None = "THB",
                             require_stock: bool = False) -> ProductPage | None:
    """JIB product page, or None when the visible price is N/A.

    A page with no price today yields no item even though its JSON-LD
    still carries a (stale) price. Otherwise the generic reader applies,
    including its JSON-LD OutOfStock handling. When require_stock is set,
    the generic reader only counts a page in stock on an affirmative
    in-stock signal (JSON-LD / Open Graph availability).
    """
    if jib_visible_price_is_na(html):
        return None
    return extract_product_page(html, currency_hint=currency_hint, require_stock=require_stock)


# ------------------------------------------------------------------- GIST

# GIST product pages for unconfirmed stock say the distributor has not yet
# confirmed price/stock and ask the buyer to enquire. The generic reader
# then picks the ฿5,000 free-shipping threshold as a visible price (seen
# live 2026-12-15 on the RTX 5080 pages), so those pages yield no item.
_GIST_UNCONFIRMED = ("รอยืนยันสต็อก", "ยังไม่มีราคา", "สอบถามราคา",
                     "awaiting stock confirmation",
                     "has not yet confirmed the latest price")


def extract_gist_product_page(html: str,
                              currency_hint: str | None = "THB",
                              require_stock: bool = False) -> ProductPage | None:
    """GIST product page, or None while price/stock are unconfirmed."""
    text = BeautifulSoup(html, "lxml").get_text(" ").lower()
    if any(phrase in text for phrase in _GIST_UNCONFIRMED):
        return None
    page = extract_product_page(html, currency_hint=currency_hint,
                                require_stock=require_stock)
    if page.source == "visible":
        # The visible pick can be the 5,000 THB free-shipping threshold
        # printed near the title (live: B760 board, JSON-LD 5,390 read as
        # 5,000). Structured data is the real price when it exists; a
        # visible-only 5,000 is the threshold, not a price.
        ld_price = (_jsonld_product(_soup(html)) or {}).get("price")
        if ld_price:
            page = replace(page, price=float(ld_price), source="jsonld")
        elif page.price == 5000:
            return None
    return page


# ------------------------------------------------------------------- IT City

# IT City (itcity.in.th) prints the website price, then the amount saved
# (ประหยัด ฿1,090), then the normal price (ราคาปกติ ฿17,990) and a monthly
# installment. The generic reader takes the smallest figure near the
# title, so it records the saving as the price (live 2026-12-17: an
# RTX 5060 at ฿16,900 read as ฿1,090). The website price is the figure
# right after "ราคาหน้าเว็บไซต์เท่านั้น" ("website price only"); a page
# without that label yields no item rather than a guessed price.
_ITCITY_WEBSITE_PRICE = re.compile(
    r"ราคาหน้าเว็บไซต์เท่านั้น!?\s*฿\s*([\d,]+(?:\.\d+)?)")
_ITCITY_OUT_OF_STOCK = "สินค้าหมด"   # "product out of stock"


def extract_itcity_product_page(html: str,
                                currency_hint: str | None = "THB",
                                require_stock: bool = False) -> ProductPage | None:
    """IT City product page: the labelled website price, or None.

    In stock unless the page says สินค้าหมด (out of stock) — that phrase
    appears on out-of-stock pages and not on in-stock ones (verified
    live 2026-12-17). The price is website-only, so items carry
    note="online-only" like Advice.
    """
    soup = BeautifulSoup(html, "lxml")
    for junk in soup(["script", "style", "noscript", "svg"]):
        junk.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" "))
    match = _ITCITY_WEBSITE_PRICE.search(text)
    if not match:
        return None
    try:
        price = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    page = extract_product_page(html, currency_hint=currency_hint)
    return ProductPage(name=page.name, price=price,
                       in_stock=_ITCITY_OUT_OF_STOCK not in text,
                       source="visible", note="online-only")


# ------------------------------------------------------------------- dispatch

EXTRACTORS = {"jib": extract_jib_product_page, "advice": extract_advice_product_page,
              "gist": extract_gist_product_page, "itcity": extract_itcity_product_page}


def extract_product_page_for_shop(shop: dict, html: str, require_stock: bool = False) -> ProductPage | None:
    """The product-page reader for a shop: the Thai one when the shop sets
    ``product_parser: jib`` / ``advice`` in shops.yaml, else the generic one.

    This is the hook ``sources._product_page`` calls. Returns None only for
    a JIB N/A-price page. require_stock is honoured for JIB and the generic
    fallback (both take it); Advice keeps its explicit Open Graph in-stock
    check and never uses it. The shop's own ``require_stock`` setting in
    shops.yaml also applies, so a caller that does not pass it still gets
    the shop's setting.
    """
    parser = shop.get("product_parser")
    require_stock = require_stock or bool(shop.get("require_stock"))
    if parser == "jib":
        return extract_jib_product_page(html, currency_hint=shop.get("currency"),
                                        require_stock=require_stock)
    if parser == "gist":
        return extract_gist_product_page(html, currency_hint=shop.get("currency"),
                                         require_stock=require_stock)
    if parser == "itcity":
        return extract_itcity_product_page(html, currency_hint=shop.get("currency"),
                                           require_stock=require_stock)
    if parser in EXTRACTORS:
        return EXTRACTORS[parser](html, currency_hint=shop.get("currency"))
    return extract_product_page(html, currency_hint=shop.get("currency"), require_stock=require_stock)

