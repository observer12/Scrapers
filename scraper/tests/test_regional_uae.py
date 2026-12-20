"""UAE shops for issue #21: Microless UAE (listing) and Arab Gamers (shopify).

Fixtures in tests/fixtures/regional/ are small synthetic excerpts modeled on
the 2026-11-19 probe evidence, re-verified 2026-11-20 — not full real pages.

Arab Gamers replaced Gear-up.me on 2026-11-27: Gear-up was never validated
live (both Fetcher engines are refused at connection level from the
validation VM) and its config was 8 GPU-only seed URLs. The old Gear-up
reader tests are gone with it; the gearup_product*.html fixtures stay in
test_regional_infra.py, where they pin the generic products method, not
the shop.

Two behaviours are pinned here as KNOWN GAPS in the shared generic parser
(the coordinator owns parse.py / sources.py; this agent may not edit them):
1. Microless marketplace offers: a card that says "Sold by: TechZone Store"
   (no "Fulfilled by Microless" badge) is returned as an ordinary listing —
   the parser cannot attribute a seller, so marketplace and Microless
   prices cannot be told apart yet. No such card was seen live (every card
   on every fetched category page said "Fulfilled by Microless"), but the
   "Fulfilled by Microless" filter exists, so they exist somewhere.
2. Microless OG-only out-of-stock: a product page whose only price signal
   is Open Graph `product:price:amount` = 0 with `product:availability` =
   OutOfStock comes back as price 0.0 with in_stock True — the parser never
   reads OG availability. Only run.py's `price > 0` filter keeps it off the
   charts, so the test asserts that filter rejects it.
"""

import json
from pathlib import Path

import pytest
import yaml

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.models import recognize
from pcgraph.parse import extract_product_page, parse_price_text
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "regional"

ARAB = "https://arabgamers.ae"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages by URL; longest key wins so ?page=2 beats the base."""

    def __init__(self, pages=None, blocked=()):
        self.pages = pages or {}
        self.blocked = blocked
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        for key in sorted(self.pages, key=len, reverse=True):
            if url.startswith(key):
                return self.pages[key]
        raise FetchError(f"HTTP 404 for {url}", 404)

    def get_bytes(self, url, check_robots=True):
        raise FetchError(f"HTTP 404 for {url}", 404)


MICROLESS_SHOP = {
    "method": "listing", "region": "ae", "currency": "AED",
    "home": "https://uae.microless.com/", "runner": "home",
    "page_param": "page", "max_pages": 2,
    "categories": {"gpu": "https://uae.microless.com/graphic_cards/"},
}


# ------------------------------------------------------------------ config

def _uae_shops() -> dict:
    """UAE shop blocks: the merge snippet while it exists, else the merged
    config/shops.yaml (so these tests still run after the coordinator merges
    the snippet and deletes it)."""
    root = Path(__file__).resolve().parents[2]
    snippet = root / "shops.yaml-snippet.yaml"
    if snippet.exists():
        parsed = yaml.safe_load(snippet.read_text(encoding="utf-8")) or {}
        return parsed.get("shops", parsed)
    all_shops = (yaml.safe_load((root / "config" / "shops.yaml").read_text(encoding="utf-8")) or {}).get("shops", {})
    return {sid: s for sid, s in all_shops.items() if s.get("region") == "ae"}


def test_uae_snippet_loads_as_valid_shop_config():
    """Verify UAE shop settings and each configured runner."""
    shops = _uae_shops()
    assert set(shops) == {"microless", "arabgamers", "anigma", "gearup",
                          "gccgamingpc"}  # anigma/gearup/gcc added 2026-12-16
    assert set(shops["microless"]["categories"]) == {
        "gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}  # mac added 2026-12-16
    assert shops["microless"]["categories"]["gpu"] == \
        "https://uae.microless.com/graphic_cards/"
    assert shops["microless"]["categories"]["ssd"] == \
        "https://uae.microless.com/ssd/"  # the Internal SSD page, not /hard_drives/
    # Arab Gamers (Dubai Shopify shop, verified live 2026-11-27): the six
    # collection handles from /collections.json.
    assert set(shops["arabgamers"]["categories"]) == {
        "gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}  # mac added 2026-12-16
    assert shops["arabgamers"]["categories"] == {
        "gpu": "graphics-cards",
        "cpu": "processor-cpu",
        "ram": "ram-random-access-memory",
        "ssd": "ssd-solid-state-drive",
        "mb": "motherboard",
        "psu": "psu-power-supply",
        "mac": ["macbook-imac", "macbook", "apple-products"],
    }
    # GCC Gaming PC (added 2026-12-16): sitemap, strict category suffixes.
    gcc = shops["gccgamingpc"]
    assert (gcc["method"], gcc["region"], gcc["currency"], gcc["runner"]) == \
        ("sitemap", "ae", "AED", "github")
    assert gcc["sitemap"] == "https://gccgamingpc.com/sitemap/en-products.xml"
    assert set(gcc["sitemap_suffixes"]) == {
        "-graphics-cards", "-processors", "-memory",
        "-storage", "-motherboards", "-power-supplies"}


def test_uae_snippet_passes_config_validation(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "shops.yaml").write_text(
        yaml.safe_dump({"shops": _uae_shops()}), encoding="utf-8")
    _, shops = config.load(tmp_path)
    micro, arab, anigma, gear = (shops["microless"], shops["arabgamers"],
                                 shops["anigma"], shops["gearup"])
    assert (micro["method"], micro["region"], micro["currency"], micro["runner"]) == \
        ("listing", "ae", "AED", "home")
    assert (arab["method"], arab["region"], arab["currency"], arab["runner"]) == \
        ("shopify", "ae", "AED", "github")
    assert (gear["method"], gear["region"], gear["currency"], gear["runner"]) == \
        ("listing", "ae", "AED", "home")  # VM gets 403; home run settles it
    # Anigma joined 2026-12-16 (Shopify feed, verified live that day).
    assert (anigma["method"], anigma["region"], anigma["currency"], anigma["runner"]) == \
        ("shopify", "ae", "AED", "github")
    assert anigma["home"] == "https://www.anigma.com"
    assert anigma["categories"] == {"gpu": "gpu", "cpu": "cpus", "ram": "rams",
                                    "ssd": "solid-state-drive", "mb": "motherboards",
                                    "psu": "power-supply",
                                    "mac": ["laptops", "mini-pcs-in-uae"]}
    assert anigma["require_stock"] is True
    assert micro["page_param"] == "page"  # live pages use ?page=2, ?page=3, ...


# ------------------------------------------------------------------ AED prices

@pytest.mark.parametrize("text, value", [
    ("AED 3,554.98", 3554.98),
    ("7,701 AED (VAT inclusive)", 7701.0),
    ("2047.5 AED", 2047.5),
    ("1,590 AED", 1590.0),
])
def test_aed_price_formats(text, value):
    parsed = parse_price_text(text, "AED")
    assert parsed is not None and parsed[0] == value and not parsed[1]


# ------------------------------------------------------------------ Microless listing

def test_microless_listing_sale_regular_and_sold_out(tmp_path):
    pages = {"https://uae.microless.com/graphic_cards/?page=2": "",
             "https://uae.microless.com/graphic_cards/": _read("microless_listing.html")}
    res = run_shop("microless", MICROLESS_SHOP, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert "gpu" in res.complete  # page 2 came back empty: category read in full
    by_model = {it.model.key: it for it in res.items if it.model}
    sale = by_model["rx-9070-xt-16gb"]
    assert sale.price == 3554.98 and sale.in_stock  # sale price, not the 3,737.00 old price
    regular = [it for it in res.items if it.model and it.model.key == "rtx-5060-8gb"
               and it.in_stock and it.price == 2269.0]
    assert len(regular) == 1
    oos = [it for it in res.items if not it.in_stock]
    assert len(oos) == 1 and oos[0].price == 2047.5  # ZOTAC card, "Out Of Stock" on the card
    assert res.pages_read == 2
    assert sum(1 for it in res.items if it.model) == 4  # 5 cards, 1 is a whole PC


def test_microless_listing_rejects_the_whole_pc_bundle(tmp_path):
    pages = {"https://uae.microless.com/graphic_cards/?page=2": "",
             "https://uae.microless.com/graphic_cards/": _read("microless_listing.html")}
    res = run_shop("microless", MICROLESS_SHOP, FakeFetcher(pages), Store(tmp_path))
    bundle = [it for it in res.items if "Battleborn Gaming PC" in it.title]
    assert len(bundle) == 1 and bundle[0].model is None  # a PC, not a part
    assert not any("Deals" in it.title for it in res.items)  # promo banner, not a product


def test_microless_marketplace_card_is_indistinguishable_gap(tmp_path):
    """KNOWN GAP (see module docstring): the third-party-seller card is
    returned as an ordinary in-stock listing — the generic parser records
    no seller, so this test pins the current behaviour, not the desired one."""
    pages = {"https://uae.microless.com/graphic_cards/?page=2": "",
             "https://uae.microless.com/graphic_cards/": _read("microless_listing.html")}
    res = run_shop("microless", MICROLESS_SHOP, FakeFetcher(pages), Store(tmp_path))
    third_party = [it for it in res.items if "EAGLE OC" in it.title]
    assert len(third_party) == 1
    assert third_party[0].price == 1999.0 and third_party[0].in_stock
    assert third_party[0].model is not None and third_party[0].model.key == "rtx-5060-8gb"


# ------------------------------------------------------------------ Microless OG product pages

def test_microless_og_only_price_is_read_from_meta():
    page = extract_product_page(_read("microless_product_og.html"), currency_hint="AED")
    assert page.price == 2047.5 and page.source == "meta"  # no visible price on the page
    assert page.in_stock
    model = recognize(page.name)
    assert model is not None and model.key == "rtx-5060-8gb"


def test_microless_og_zero_price_is_rejected_by_the_price_filter():
    """Fixed in parse.py (issue #21 consolidation): an OG price of 0 is no
    price at all, and the OG OutOfStock availability is now read, so the
    page comes back with no price and out of stock — nothing downstream
    needs the `price > 0` filter for it."""
    page = extract_product_page(_read("microless_product_oos.html"), currency_hint="AED")
    assert page.price is None and page.source == "meta"
    assert not page.in_stock
    model = recognize(page.name)
    accepted = bool(model and page.in_stock and page.price and page.price > 0)
    assert not accepted


def test_microless_og_zero_price_is_recorded_not_silently_dropped(tmp_path):
    shop = {"method": "products", "currency": "AED", "product_urls": [
        "https://uae.microless.com/product/asus-rog-strix-gtx-1070-ti/"]}
    fetcher = FakeFetcher({"https://uae.microless.com/product/asus-rog-strix-gtx-1070-ti/":
                           _read("microless_product_oos.html")})
    res = run_shop("microless", shop, fetcher, Store(tmp_path))
    # No item (no price), but the read is recorded in seen as out of stock.
    assert res.items == [] and len(res.seen) == 1
    assert res.seen[0]["p"] is None and res.seen[0]["s"] is False
    assert not any(it.in_stock and it.price > 0 for it in res.items)


# ------------------------------------------------------------------ Arab Gamers (shopify feed)

def _ag_product(title, handle, variants):
    return {"title": title, "handle": handle,
            "variants": [{"title": t, "price": p, "available": ok} for t, p, ok in variants]}


def _ag_feed(products):
    return json.dumps({"products": products})


def test_arabgamers_shopify_feed_parses_price_and_stock(tmp_path):
    """Lowest in-stock variant wins; all-out-of-stock falls back to the
    lowest variant price (flagged out of stock). The ZOTAC card is the
    live 2026-11-27 probe: RTX 5080 SOLID OC, 8,399.00 AED, available."""
    shop = _uae_shops()["arabgamers"]
    zotac = _ag_product("ZOTAC GAMING GeForce RTX 5080 SOLID OC 16GB GDDR7",
                        "zotac-gaming-geforce-rtx-5080-solid-oc-16gb-gddr7",
                        [("Default Title", "8399.00", True)])
    sold_out = _ag_product("ASUS ROG Strix GeForce RTX 5090 32GB GDDR7 OC Edition",
                           "asus-rog-strix-geforce-rtx-5090-32gb-gddr7-oc-edition",
                           [("OC Edition", "12999.00", False), ("Non OC", "11999.00", False)])
    pages = {
        f"{ARAB}/collections/graphics-cards/products.json?limit=250&page=1":
            _ag_feed([zotac, sold_out]),
    }
    # the other collections are empty today (mac added 2026-12-16)
    for handle in ("processor-cpu", "ram-random-access-memory",
                   "ssd-solid-state-drive", "motherboard", "psu-power-supply",
                   "macbook-imac", "macbook", "apple-products"):
        pages[f"{ARAB}/collections/{handle}/products.json?limit=250&page=1"] = _ag_feed([])
    res = run_shop("arabgamers", shop, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}
    by_title = {it.title: it for it in res.items}
    assert len(res.items) == 2
    zotac_item = by_title["ZOTAC GAMING GeForce RTX 5080 SOLID OC 16GB GDDR7"]
    assert zotac_item.price == 8399.0 and zotac_item.in_stock is True
    assert zotac_item.model is not None and zotac_item.model.key == "rtx-5080-16gb"
    assert zotac_item.url == f"{ARAB}/products/zotac-gaming-geforce-rtx-5080-solid-oc-16gb-gddr7"
    oos_item = by_title["ASUS ROG Strix GeForce RTX 5090 32GB GDDR7 OC Edition"]
    assert oos_item.price == 11999.0 and oos_item.in_stock is False  # cheapest variant, flagged out
    assert oos_item.model is not None and oos_item.model.key == "rtx-5090-32gb"


def test_arabgamers_shopify_feed_failure_is_reported_not_fatal(tmp_path):
    """One collection 404s: the run reports it and still reads the rest."""
    shop = _uae_shops()["arabgamers"]
    pages = {
        f"{ARAB}/collections/graphics-cards/products.json?limit=250&page=1":
            _ag_feed([_ag_product("ZOTAC GAMING GeForce RTX 5080 SOLID OC 16GB GDDR7",
                                   "zotac-gaming-geforce-rtx-5080-solid-oc-16gb-gddr7",
                                   [("Default Title", "8399.00", True)])]),
    }
    res = run_shop("arabgamers", shop, FakeFetcher(pages), Store(tmp_path))
    assert len(res.items) == 1 and res.items[0].price == 8399.0
    assert res.errors  # the other five collections 404d
    assert "gpu" in res.complete and "cpu" not in res.complete


# ------------------------------------------------------------------ retailer failure

def test_listing_404_does_not_crash_the_run(tmp_path):
    res = run_shop("microless", MICROLESS_SHOP, FakeFetcher(), Store(tmp_path))
    assert res.items == [] and res.errors  # page 1 404: reported, run continues


def test_listing_robots_block_does_not_crash_the_run(tmp_path):
    fetcher = FakeFetcher({"https://uae.microless.com/graphic_cards/":
                           _read("microless_listing.html")},
                          blocked=("graphic_cards",))
    res = run_shop("microless", MICROLESS_SHOP, fetcher, Store(tmp_path))
    assert res.items == []
