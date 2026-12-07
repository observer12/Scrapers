"""Tests for the Singapore regional shops from issue #21 (Vii PC + PC Themes
+ Dynacore).

Vii PC is a Shopify shop: its public products.json feed returns every
product with variant prices and stock, so the tracker reads real prices
(method: shopify). PC Themes is a second Singapore shop (Sim Lim Square)
read with the generic listing reader. Dynacore joined in Dec 2026, also
as a Shopify shop: its old Google Drive PDF price list is gone and its
products.json feed is live. The Drive-robots tests at the bottom stay as
documentation of why the PDF route was unusable. These tests pin the
viipc / pcthemes / dynacore config and reader behaviour.
"""

import json
from pathlib import Path

import pytest
import yaml

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.robots import Robots
from pcgraph.sources import run_shop
from pcgraph.store import Store

ROOT = Path(__file__).resolve().parents[2]
SNIPPET = ROOT / "shops.yaml-snippet.yaml"

DYNACORE_VIEW_URL = "https://drive.google.com/file/d/1uwu792AsjMnugs_VeCf12KzoCnOjpV_g/view"
DYNACORE_FILE_ID = "1uwu792AsjMnugs_VeCf12KzoCnOjpV_g"

VIIPC = "https://www.viipc.sg"
PCT_GPU = "https://www.pcthemes.com.sg/video-card-graphics-card"


def _singapore_shops() -> dict:
    """Shop blocks for Singapore: the merge snippet while it exists, else the
    merged config/shops.yaml (so these tests still pass after the coordinator
    merges the snippet and deletes it). Only the Singapore region is returned
    either way, so the dynacore assertions hold after the merge."""
    if SNIPPET.exists():
        return yaml.safe_load(SNIPPET.read_text(encoding="utf-8")) or {}
    all_shops = (yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8")) or {}).get("shops", {})
    return {sid: s for sid, s in all_shops.items() if s.get("region") == "sg"}


class FakeFetcher:
    """Serves saved bytes instead of the internet (same pattern as
    test_regional_infra.py)."""

    def __init__(self, files=None, blocked=()):
        self.files, self.blocked = files or {}, blocked
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        raise FetchError(f"HTTP 404 for {url}", 404)

    def get_bytes(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        for key, (body, modified) in self.files.items():
            if url.startswith(key):
                return body, modified
        raise FetchError(f"HTTP 404 for {url}", 404)


class DictFetcher:
    """Serves saved text per exact URL (for the shopify/listing readers,
    which only use get())."""

    def __init__(self, pages):
        self.pages = pages
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        self.requests_made += 1
        if url in self.pages:
            return self.pages[url]
        raise FetchError(f"HTTP 404 for {url}", 404)


# ------------------------------------------------------------------ config

VIIPC_CATEGORIES = {"gpu": "graphics-cards", "cpu": "processors", "ram": "ram-memory",
                    "ssd": "ssd-storage", "mb": "motherboards", "psu": "power-supplies"}

PCT_CATEGORIES = {"gpu": "https://www.pcthemes.com.sg/video-card-graphics-card",
                  "cpu": "https://www.pcthemes.com.sg/Processor",
                  "ram": "https://www.pcthemes.com.sg/memory-ram",
                  "ssd": "https://www.pcthemes.com.sg/M2-Solid-State-Drives-SSD",
                  "mb": "https://www.pcthemes.com.sg/motherboard",
                  "psu": "https://www.pcthemes.com.sg/power-supply"}


DYNACORE_CATEGORIES = {"gpu": "gpu", "cpu": "cpu", "ram": "ram",
                       "ssd": "ssd", "mb": "motherboard", "psu": "psu"}


def test_singapore_configs_load(tmp_path):
    shops = _singapore_shops()
    assert set(shops) == {"viipc", "pcthemes", "dynacore"}, f"expected viipc + pcthemes + dynacore, got {sorted(shops)}"
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(
        yaml.safe_dump({"shops": shops}), encoding="utf-8")
    _, loaded = config.load(root)

    viipc = loaded["viipc"]
    assert viipc["method"] == "shopify"
    assert viipc["region"] == "sg"
    assert viipc["currency"] == "SGD"
    assert viipc["runner"] == "github"
    assert viipc["home"] == VIIPC
    assert viipc["categories"] == VIIPC_CATEGORIES
    assert "pricelist_url" not in viipc and "pricelist_index" not in viipc  # PDF tracking retired

    pct = loaded["pcthemes"]
    assert pct["method"] == "listing"
    assert pct["region"] == "sg"
    assert pct["currency"] == "SGD"
    assert pct["runner"] == "github"
    assert pct["home"] == "https://www.pcthemes.com.sg"
    assert pct["categories"] == PCT_CATEGORIES

    dyn = loaded["dynacore"]
    assert dyn["method"] == "shopify"
    assert dyn["region"] == "sg"
    assert dyn["currency"] == "SGD"
    assert dyn["runner"] == "home"
    assert dyn["home"] == "https://dynacoretech.com"
    assert dyn["categories"] == DYNACORE_CATEGORIES
    assert "pricelist_url" not in dyn and "pricelist_index" not in dyn  # the PDF is gone


def test_dynacore_is_configured_as_shopify():
    """The Dec 2026 change: Dynacore's price list moved off Google Drive
    onto its own Shopify storefront, so the exclusion is gone and the shop
    is read from its products.json feed like Vii PC."""
    shops = _singapore_shops()
    assert "dynacore" in shops
    assert shops["dynacore"]["method"] == "shopify"
    text = (SNIPPET.read_text(encoding="utf-8") if SNIPPET.exists()
            else (ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))
    assert "Dynacore is deliberately NOT configured" not in text


# ------------------------------------------------------------------ viipc shopify feed

def _viipc_product(title, handle, variants):
    return {"title": title, "handle": handle,
            "variants": [{"title": t, "price": p, "available": ok} for t, p, ok in variants]}


def _viipc_feed(products):
    return json.dumps({"products": products})


def test_viipc_shopify_feed_parses_price_and_stock(tmp_path):
    """Lowest in-stock variant wins; all-out-of-stock falls back to the
    lowest variant price (flagged out of stock); a 250-product page is
    followed by page 2, and the run stops when a page comes back short."""
    shop = _singapore_shops()["viipc"]
    prime = _viipc_product(
        "ASUS PRIME GeForce RTX 5070 Ti 16GB GDDR7 OC Edition / Non OC Graphics Card",
        "asus-prime-geforce-rtx™-5070-ti-16gb-gddr7-oc-edition-graphics-card",
        [("OC Edition", "2199.00", False), ("Non OC", "2099.00", True)])
    fillers = [_viipc_product(f"Filler Product {n}", f"filler-product-{n}",
                              [("Default", "100.00", True)]) for n in range(249)]
    samsung = _viipc_product("Samsung 990 Pro Gen4 NVMe 1TB / 2TB / 4TB",
                             "samsung-990-pro-gen4-nvme-1tb-2tb-4tb",
                             [("1TB", "349.00", False), ("2TB", "749.00", True),
                              ("4TB", "1339.00", False)])
    no_variants = {"title": "Mystery Part With No Variants", "handle": "mystery-part", "variants": []}
    pages = {
        f"{VIIPC}/collections/graphics-cards/products.json?limit=250&page=1":
            _viipc_feed([prime, *fillers]),
        f"{VIIPC}/collections/graphics-cards/products.json?limit=250&page=2":
            _viipc_feed([_viipc_product("Filler Product 249", "filler-product-249",
                                        [("Default", "100.00", True)])]),
        # the SSD collection holds the multi-capacity product (its own category)
        f"{VIIPC}/collections/ssd-storage/products.json?limit=250&page=1":
            _viipc_feed([samsung, no_variants]),
    }
    # the other four collections are empty today
    for handle in ("processors", "ram-memory", "motherboards", "power-supplies"):
        pages[f"{VIIPC}/collections/{handle}/products.json?limit=250&page=1"] = _viipc_feed([])
    fetcher = DictFetcher(pages)
    res = run_shop("viipc", shop, fetcher, Store(tmp_path))
    assert res.errors == []
    assert not any("page=3" in u for u in fetcher.asked)  # stopped after the short page 2
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}

    by_title = {it.title: it for it in res.items}
    assert len(res.items) == 252  # gpu: 250 from page 1 + 1 from page 2; ssd: samsung; no-variant skipped
    prime_item = by_title["ASUS PRIME GeForce RTX 5070 Ti 16GB GDDR7 OC Edition / Non OC Graphics Card"]
    assert prime_item.price == 2099.00 and prime_item.in_stock is True  # cheapest IN-STOCK variant
    assert prime_item.model is not None and prime_item.model.key == "rtx-5070-ti-16gb"
    # the ™ in the handle is percent-encoded in the product URL
    assert prime_item.url == (f"{VIIPC}/products/asus-prime-geforce-rtx%E2%84%A2-5070-ti-16gb-"
                              "gddr7-oc-edition-graphics-card")
    samsung_item = by_title["Samsung 990 Pro Gen4 NVMe 1TB / 2TB / 4TB"]
    assert samsung_item.price == 749.00 and samsung_item.in_stock is True  # 1TB is out, 2TB is in
    assert samsung_item.model is not None and samsung_item.model.key == "samsung-990-pro-1tb"
    assert "Mystery Part With No Variants" not in by_title


def test_viipc_shopify_all_variants_out_of_stock_keeps_lowest_price(tmp_path):
    shop = _singapore_shops()["viipc"]
    product = _viipc_product("ASUS Dual GeForce RTX 5060 8GB GDDR7 Edition Graphics Card",
                             "asus-dual-geforce-rtx-5060-8gb-gddr7-edition-graphics-card",
                             [("Default", "699.00", False)])
    pages = {f"{VIIPC}/collections/{h}/products.json?limit=250&page=1": _viipc_feed(
        [product] if h == "graphics-cards" else []) for h in VIIPC_CATEGORIES.values()}
    res = run_shop("viipc", shop, DictFetcher(pages), Store(tmp_path))
    assert len(res.items) == 1
    item = res.items[0]
    assert item.price == 699.00 and item.in_stock is False  # never defaulted to in stock
    assert item.model is not None and item.model.key == "rtx-5060-8gb"


# ------------------------------------------------------------------ dynacore shopify feed

def test_dynacore_shopify_feed(tmp_path):
    """The five GPU products from Dynacore's live gpu feed, fetched
    2026-12-08 (titles carry a trailing product code, as the shop writes
    them). The O8G/O32G cards prove the VRAM reader handles ASUS's OC
    suffix; the graphics-card holder and a motherboard+CPU bundle title
    must not be recognised as any part, so their prices never land on a
    bare part."""
    shop = _singapore_shops()["dynacore"]
    gpu = [
        _viipc_product("ASUS GEFORCE DUAL RTX5060Ti O8G TWIN FAN OC GDDR7  - 4711387994290",
                       "asus-geforce-dual-rtx5060ti-o8g-twin-fan-oc-gddr7",
                       [("Default Title", "959.00", True)]),
        _viipc_product("ASUS Dual Radeon RX9060XT 8G GDDR6 GRAPHICS CARD - DUAL-RX9060XT-8G - 197105994263",
                       "asus-dual-radeon-rx9060xt-8g-gddr6-graphics-card",
                       [("Default Title", "799.00", True)]),
        _viipc_product("ASUS Prime Radeon RX9070XT OC Edition 16GB GDDR6 Graphics card - 4711387829585",
                       "asus-prime-radeon-rx9070xt-oc-edition-16gb-gddr6-graphics-card",
                       [("Default Title", "1599.00", True)]),
        _viipc_product("ASUS GEFORCE TUF GAMING RTX5090 O32G TRIPLE FAN OC GDDR7 - 4711387890325",
                       "asus-geforce-tuf-gaming-rtx5090-o32g-triple-fan-oc-gddr7",
                       [("Default Title", "12549.00", True)]),
        _viipc_product("ASUS ROG Herculx Graphics Card Holder - 195553206389",
                       "asus-rog-herculx-graphics-card-holder",
                       [("Default Title", "89.00", True)]),
    ]
    bundle = _viipc_product("ASUS ROG Strix B650E-F Gaming WiFi AMD Ryzen 7 7800X3D Processor Bundle",
                            "asus-rog-strix-b650e-f-gaming-wifi-amd-ryzen-7-7800x3d-processor-bundle",
                            [("Default Title", "1249.00", True)])
    pages = {}
    for handle in DYNACORE_CATEGORIES.values():
        pages[f"https://dynacoretech.com/collections/{handle}/products.json?limit=250&page=1"] = (
            _viipc_feed(gpu if handle == "gpu" else [bundle] if handle == "motherboard" else []))
    res = run_shop("dynacore", shop, DictFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    by_title = {it.title: it for it in res.items}
    assert len(res.items) == 6  # 5 gpu + the bundle (recorded, but model None)
    assert by_title["ASUS GEFORCE DUAL RTX5060Ti O8G TWIN FAN OC GDDR7  - 4711387994290"].model.key == "rtx-5060-ti-8gb"
    assert by_title["ASUS Dual Radeon RX9060XT 8G GDDR6 GRAPHICS CARD - DUAL-RX9060XT-8G - 197105994263"].model.key == "rx-9060-xt-8gb"
    assert by_title["ASUS Prime Radeon RX9070XT OC Edition 16GB GDDR6 Graphics card - 4711387829585"].model.key == "rx-9070-xt-16gb"
    assert by_title["ASUS GEFORCE TUF GAMING RTX5090 O32G TRIPLE FAN OC GDDR7 - 4711387890325"].model.key == "rtx-5090-32gb"
    assert by_title["ASUS ROG Herculx Graphics Card Holder - 195553206389"].model is None
    assert by_title["ASUS ROG Strix B650E-F Gaming WiFi AMD Ryzen 7 7800X3D Processor Bundle"].model is None
    assert all(it.price > 0 and it.in_stock for it in res.items)


def test_viipc_shopify_feed_failure_is_reported_not_fatal(tmp_path):
    shop = _singapore_shops()["viipc"]
    res = run_shop("viipc", shop, DictFetcher({}), Store(tmp_path))
    assert res.items == [] and res.errors  # every collection 404s, none of them stops the run


# ------------------------------------------------------------------ pc themes listing

# OpenCart category page, modelled on the live PC Themes graphics-card page
# (title link + image alt, price-new/price-old sale pair, "Sold Out" and
# "Pre-Order" markers), as the search crawler renders it.
PCT_GPU_PAGE_1 = """
<html><body><div class="row">
<div class="product-thumb"><div class="image"><a href="https://www.pcthemes.com.sg/video-card-graphics-card/asus-dual-geforce-rtx-5060-8gb-gddr7-edition-graphics-card"><img src="x.png" alt="ASUS Dual GeForce RTX 5060 8GB GDDR7 Edition Graphics Card"></a></div>
<div class="caption"><h4><a href="https://www.pcthemes.com.sg/video-card-graphics-card/asus-dual-geforce-rtx-5060-8gb-gddr7-edition-graphics-card">ASUS Dual GeForce RTX 5060 8GB GDDR7 Edition Graphics Card</a></h4>
<p class="price"><span class="price-new">$753.62</span> <span class="price-old">$769.00</span></p></div></div>
<div class="product-thumb"><div class="image"><a href="https://www.pcthemes.com.sg/video-card-graphics-card/msi-geforce-rtx-5070-12g-gaming-trio-oc-graphics-card"><img src="y.png" alt="MSI GeForce RTX 5070 12G GAMING TRIO OC Graphics Card"></a></div>
<div class="caption"><h4><a href="https://www.pcthemes.com.sg/video-card-graphics-card/msi-geforce-rtx-5070-12g-gaming-trio-oc-graphics-card">MSI GeForce RTX 5070 12G GAMING TRIO OC Graphics Card</a></h4>
<p class="price">$1,499.00</p></div></div>
<div class="product-thumb"><div class="image"><a href="https://www.pcthemes.com.sg/video-card-graphics-card/gigabyte-aorus-geforce-rtx-5090-master-32gb-graphic-card"><img src="z.png" alt="GIGABYTE AORUS GeForce RTX 5090 MASTER 32GB Graphic Card"></a></div>
<div class="caption"><h4><a href="https://www.pcthemes.com.sg/video-card-graphics-card/gigabyte-aorus-geforce-rtx-5090-master-32gb-graphic-card">GIGABYTE AORUS GeForce RTX 5090 MASTER 32GB Graphic Card</a></h4>
<p class="price">$12,299.00</p><p class="stock">Sold Out</p></div></div>
<div class="product-thumb"><div class="image"><a href="https://www.pcthemes.com.sg/video-card-graphics-card/asus-prime-geforce-rtx-5070-ti-16gb-gddr7-oc-edition-graphics-card"><img src="w.png" alt="ASUS PRIME GeForce RTX 5070 Ti 16GB GDDR7 OC Edition Graphics Card"></a></div>
<div class="caption"><h4><a href="https://www.pcthemes.com.sg/video-card-graphics-card/asus-prime-geforce-rtx-5070-ti-16gb-gddr7-oc-edition-graphics-card">ASUS PRIME GeForce RTX 5070 Ti 16GB GDDR7 OC Edition Graphics Card</a></h4>
<p class="price">$2,199.00</p><p class="stock">Pre-Order</p></div></div>
</div></body></html>
"""
PCT_EMPTY_PAGE = "<html><body><p>Showing 0 products</p></body></html>"


def test_pcthemes_listing_parses_price_and_stock(tmp_path):
    shop = dict(_singapore_shops()["pcthemes"])
    shop["categories"] = {"gpu": PCT_GPU}  # one category keeps this test focused
    shop["max_pages"] = 3
    pages = {PCT_GPU: PCT_GPU_PAGE_1, f"{PCT_GPU}?page=2": PCT_EMPTY_PAGE}
    res = run_shop("pcthemes", shop, DictFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu"}
    by_title = {it.title: it for it in res.items}
    assert len(res.items) == 4

    sale = by_title["ASUS Dual GeForce RTX 5060 8GB GDDR7 Edition Graphics Card"]
    assert sale.price == 753.62 and sale.in_stock is True  # sale price, not the old $769
    assert sale.model is not None and sale.model.key == "rtx-5060-8gb"
    regular = by_title["MSI GeForce RTX 5070 12G GAMING TRIO OC Graphics Card"]
    assert regular.price == 1499.00 and regular.in_stock is True
    sold_out = by_title["GIGABYTE AORUS GeForce RTX 5090 MASTER 32GB Graphic Card"]
    assert sold_out.price == 12299.00 and sold_out.in_stock is False
    pre_order = by_title["ASUS PRIME GeForce RTX 5070 Ti 16GB GDDR7 OC Edition Graphics Card"]
    assert pre_order.price == 2199.00 and pre_order.in_stock is False  # pre-order is not stock


# ------------------------------------------------------------------ dynacore: the PDF route that stayed out
# (kept as documentation: the tests below pin why a Drive PDF could never
# be tracked. The shop itself is now read from its Shopify feed — see
# test_dynacore_shopify_feed below.)

# drive.google.com robots.txt as fetched 2026-11-19 (only the rules that
# decide the Dynacore URLs; the file also allows /support/, /Doc, /viewer,
# /spreadsheet and friends, and ends in a catch-all "Disallow: /").
DRIVE_ROBOTS = """User-agent: *
Allow: /$
Allow: /file
Allow: /viewer
Disallow: /open
Disallow: /
"""


def test_drive_view_url_is_allowed_but_direct_download_is_not():
    """Longest match wins: /file/d/.../view matches "Allow: /file" (len 5),
    which beats the catch-all "Disallow: /" (len 1) — so the tracker is NOT
    robots-blocked on the Drive viewer URL, while /uc?export=download is."""
    robots = Robots(DRIVE_ROBOTS)
    assert robots.allowed(f"/file/d/{DYNACORE_FILE_ID}/view") is True
    assert robots.allowed(f"/file/d/{DYNACORE_FILE_ID}/view?usp=drive_link") is True
    assert robots.allowed(f"/uc?export=download&id={DYNACORE_FILE_ID}") is False
    assert robots.allowed(f"/open?id={DYNACORE_FILE_ID}") is False


def test_dynacore_viewer_html_hashes_as_a_spurious_edition_change(tmp_path):
    """The /view URL serves the Drive viewer HTML page (session-tokenised
    drive-viewer image URLs), not the PDF bytes. The tracker hashes whatever
    bytes it gets, so two fetches of the same PDF edition look like an
    edition change. That is why the PDF route was unusable; the shop is now
    read from its Shopify feed instead (see test_dynacore_shopify_feed)."""
    shop = {"method": "pricelist", "currency": "SGD", "pricelist_url": DYNACORE_VIEW_URL}
    first = FakeFetcher({DYNACORE_VIEW_URL: (b"<html>viewer AKGpihZ-token-one</html>", None)})
    res = run_shop("dynacore", shop, first, Store(tmp_path))
    assert res.ok is True and "first seen" in res.notes[0]
    second = FakeFetcher({DYNACORE_VIEW_URL: (b"<html>viewer AKGpihZ-token-two</html>", None)})
    res = run_shop("dynacore", shop, second, Store(tmp_path))
    assert "changed" in res.notes[0]  # same PDF edition, different viewer HTML


def test_dynacore_direct_download_reports_robots_blocked(tmp_path):
    shop = {"method": "pricelist", "currency": "SGD",
            "pricelist_url": f"https://drive.google.com/uc?export=download&id={DYNACORE_FILE_ID}"}
    res = run_shop("dynacore", shop,
                   FakeFetcher(blocked=(f"/uc?export=download&id={DYNACORE_FILE_ID}",)),
                   Store(tmp_path))
    assert res.ok is False and any("robots.txt" in e for e in res.errors)
