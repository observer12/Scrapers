"""Tests for Vedant Computers, EliteHubs and PrimeABGB (India, INR) from
issue #21.

Vedant: sitemap — robots.txt disallows ?page=/?sort=/?limit= crawling, so
product pages are discovered from the OpenCart google_sitemap feed and read
with the generic product-page extractor (JSON-LD Product.offers is primary).
EliteHubs: also sitemap — its Shopify collections are faceted, so no single
collection per component category; product pages are read the same way.
PrimeABGB: WooCommerce Store API (re-activated Dec 2026). Fixtures are
synthetic excerpts modeled on the 2026-11-19 probe (Vedant) and the
2026-12-08 probes (EliteHubs, PrimeABGB) — see the header comment in each
file under tests/fixtures/regional/.
"""

from pathlib import Path

import json
import pytest

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.models import recognize
from pcgraph.parse import extract_product_page
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIXTURES = Path(__file__).parent / "fixtures" / "regional"

SITEMAP_URL = "https://www.vedantcomputers.com/index.php?route=extension/feed/google_sitemap"
VALID_URL = "https://www.vedantcomputers.com/pc-components/gpu/asrock-radeon-rx-7600-challenger-8gb-rx7600-cl-8go"
DUPLICATE_URL = "https://www.vedantcomputers.com/asrock-radeon-rx-7600-challenger-8gb-rx7600-cl-8go"
SALE_URL = "https://www.vedantcomputers.com/pc-components/gpu/asus-tuf-rtx5090-o32g-gaming"
OOS_URL = "https://www.vedantcomputers.com/pc-components/gpu/gigabyte-rtx-3050-gv-n3050wf2ocv2-6gd"
MRP_ONLY_URL = "https://www.vedantcomputers.com/pc-components/gpu/gigabyte-rtx-3050-gv-n3050wf2ocv2-6gd-mrp-only"
BUNDLE_URL = "https://www.vedantcomputers.com/amd-ryzen-5-5600x-processor-asus-prime-b450m-a-ii-motherboard-combo"
COOLER_URL = "https://www.vedantcomputers.com/noctua-nh-p1-cpu-cooler"

# The shops.yaml block for vedant, kept identical to shops.yaml-snippet.yaml
# (the coordinator merges that file into config/shops.yaml).
VEDANT_SHOP_YAML = f"""shops:
  vedant:
    name: Vedant Computers
    region: in
    currency: INR
    home: https://www.vedantcomputers.com
    runner: home
    method: sitemap
    sitemap: {SITEMAP_URL}
    pages_per_day: 200
    max_minutes: 30
"""

VEDANT_SHOP = {
    "method": "sitemap", "region": "in", "currency": "INR",
    "home": "https://www.vedantcomputers.com", "runner": "home",
    "sitemap": SITEMAP_URL, "pages_per_day": 200, "max_minutes": 30,
}

ELITEHUBS_SITEMAP = "https://elitehubs.com/sitemap.xml"
ELITEHUBS_GPU_URL = "https://elitehubs.com/products/inno3d-geforce-rtx-2060-twin-x2-graphic-card"
ELITEHUBS_CPU_URL = "https://elitehubs.com/products/amd-ryzen-7-7800x3d-processor"
ELITEHUBS_MOUSE_URL = "https://elitehubs.com/products/logitech-g502-hero-gaming-mouse"

# The shops.yaml block for elitehubs, kept identical to config/shops.yaml.
ELITEHUBS_SHOP_YAML = f"""shops:
  elitehubs:
    require_stock: true
    name: EliteHubs
    region: in
    currency: INR
    home: https://elitehubs.com
    runner: home
    method: sitemap
    sitemap: {ELITEHUBS_SITEMAP}
    pages_per_day: 1200
"""

ELITEHUBS_SHOP = {
    "method": "sitemap", "region": "in", "currency": "INR",
    "home": "https://elitehubs.com", "runner": "home",
    "sitemap": ELITEHUBS_SITEMAP, "pages_per_day": 1200,
}

PRIMEABGB_API = "https://www.primeabgb.com/wp-json/wc/store/v1/products?per_page=100&page=1"

# The shops.yaml block for primeabgb, kept identical to config/shops.yaml.
PRIMEABGB_SHOP_YAML = """shops:
  primeabgb:
    name: PrimeABGB
    region: in
    currency: INR
    home: https://www.primeabgb.com
    runner: home
    method: woocommerce
    max_pages: 60
    skip_categories: [gaming desktop, pre-built, mini pc, laptop, tablet, nuc, ai supercomputer, monitor, mouse, keyboard, headset, nas, server]
"""

PRIMEABGB_SHOP = {
    "method": "woocommerce", "region": "in", "currency": "INR",
    "home": "https://www.primeabgb.com", "runner": "home", "max_pages": 2,
    "skip_categories": ["gaming desktop", "pre-built", "mini pc", "laptop", "tablet",
                        "nuc", "ai supercomputer", "monitor", "mouse", "keyboard",
                        "headset", "nas", "server"],
}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages instead of the internet."""

    def __init__(self, pages=None, blocked=()):
        self.pages, self.blocked = pages or {}, blocked
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        # exact match: one product URL is a prefix of another
        # (...-rtx-3050-...-6gd vs ...-6gd-mrp-only), so startswith would serve the wrong page
        if url in self.pages:
            return self.pages[url]
        raise FetchError(f"HTTP 404 for {url}", 404)


def vedant_pages() -> dict:
    return {
        SITEMAP_URL: fixture("vedant_sitemap.xml"),
        VALID_URL: fixture("vedant_product_valid.html"),
        DUPLICATE_URL: fixture("vedant_product_duplicate.html"),
        SALE_URL: fixture("vedant_product_sale.html"),
        OOS_URL: fixture("vedant_product_oos.html"),
        MRP_ONLY_URL: fixture("vedant_product_mrp_only.html"),
        BUNDLE_URL: fixture("vedant_product_bundle.html"),
    }


# ------------------------------------------------------------------ config

def test_vedant_shop_config_is_accepted(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(VEDANT_SHOP_YAML, encoding="utf-8")
    _, shops = config.load(root)
    shop = shops["vedant"]
    assert shop["method"] == "sitemap"
    assert shop["region"] == "in"
    assert shop["currency"] == "INR"
    assert shop["runner"] == "home"
    assert shop["sitemap"] == SITEMAP_URL


def test_elitehubs_shop_config_is_accepted(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(ELITEHUBS_SHOP_YAML, encoding="utf-8")
    _, shops = config.load(root)
    shop = shops["elitehubs"]
    assert shop["method"] == "sitemap"
    assert shop["region"] == "in"
    assert shop["currency"] == "INR"
    assert shop["runner"] == "home"
    assert shop["sitemap"] == ELITEHUBS_SITEMAP
    assert shop["pages_per_day"] == 1200


def test_primeabgb_shop_config_is_accepted(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(PRIMEABGB_SHOP_YAML, encoding="utf-8")
    _, shops = config.load(root)
    shop = shops["primeabgb"]
    assert shop["method"] == "woocommerce"
    assert shop["region"] == "in"
    assert shop["currency"] == "INR"
    assert shop["runner"] == "home"
    assert shop["max_pages"] == 60
    assert "gaming desktop" in shop["skip_categories"]
    assert "laptop" in shop["skip_categories"]


# ------------------------------------------------------------------ product pages

def test_vedant_jsonld_price_and_stock():
    page = extract_product_page(fixture("vedant_product_valid.html"), currency_hint="INR")
    assert page.name.startswith("ASRock AMD Radeon RX 7600")
    assert page.price == 42000.0
    assert page.in_stock is True

    page = extract_product_page(fixture("vedant_product_oos.html"), currency_hint="INR")
    assert page.price == 28600.0
    assert page.in_stock is False  # no visible price block; only JSON-LD OutOfStock says so


def test_vedant_sale_price_is_the_payable_price_not_the_list_price():
    page = extract_product_page(fixture("vedant_product_sale.html"), currency_hint="INR")
    assert page.price == 845000.0  # selling price first; the ₹975,000.00 list price must not win
    assert page.in_stock is True


def test_vedant_mrp_only_page_has_no_payable_price():
    page = extract_product_page(fixture("vedant_product_mrp_only.html"), currency_hint="INR")
    assert page.price is None  # only a crossed-out list price: nothing to pay today


def test_vedant_bundle_is_not_recognised_as_its_named_part():
    page = extract_product_page(fixture("vedant_product_bundle.html"), currency_hint="INR")
    assert page.price == 24500.0 and page.in_stock is True
    assert recognize(page.name) is None  # CPU + board combo: not the bare processor


def test_elitehubs_sale_price_is_the_payable_price():
    """Shopify: the visible sale price (Rs. 22,201) beats the JSON-LD
    compare-at price (23,399); the offer is OutOfStock either way."""
    page = extract_product_page(fixture("elitehubs_product.html"), currency_hint="INR")
    assert page.name.startswith("INNO3D GeForce RTX 2060")
    assert page.price == 22201.0
    assert page.in_stock is False

    page = extract_product_page(fixture("elitehubs_product_cpu.html"), currency_hint="INR")
    assert page.price == 36999.0
    assert page.in_stock is True


# ------------------------------------------------------------------ sitemap run

def test_vedant_sitemap_run(tmp_path):
    fetcher = FakeFetcher(vedant_pages())
    res = run_shop("vedant", VEDANT_SHOP, fetcher, Store(tmp_path))

    assert res.errors == []
    # sitemap + 6 part pages; the cooler, category and about-us URLs are filtered
    # out by the part check, and the twice-listed product URL is read once.
    assert res.pages_read == 6
    assert res.requests == 7
    assert COOLER_URL not in fetcher.asked

    by_url = {it.url: it for it in res.items}
    assert set(by_url) == {VALID_URL, DUPLICATE_URL, SALE_URL, OOS_URL}
    assert by_url[VALID_URL].model.key == "rx-7600-8gb"
    assert by_url[VALID_URL].price == 42000.0 and by_url[VALID_URL].in_stock is True
    assert by_url[SALE_URL].model.key == "rtx-5090-32gb"
    assert by_url[SALE_URL].price == 845000.0

    # sold out: kept as an out-of-stock item, never as a price
    oos = by_url[OOS_URL]
    assert oos.model.key == "rtx-3050-6gb" and oos.price == 28600.0
    assert oos.in_stock is False
    assert all(it.in_stock for it in res.items if it.url != OOS_URL)

    # MRP-only and bundle pages were read but produce no offer
    assert MRP_ONLY_URL not in by_url and BUNDLE_URL not in by_url


def test_vedant_duplicate_urls_collapse_to_the_cheapest_price(tmp_path):
    res = run_shop("vedant", VEDANT_SHOP, FakeFetcher(vedant_pages()), Store(tmp_path))
    same_model = [it for it in res.items if it.model and it.model.key == "rx-7600-8gb"]
    assert {it.price for it in same_model} == {42000.0, 41500.0}
    # run.py keeps the cheapest offer per shop, so the model-day price is 41,500
    assert min(it.price for it in same_model) == 41500.0


def test_elitehubs_sitemap_run(tmp_path):
    """The sitemap index is followed to sitemap_products_1.xml; the two
    part URLs are read, the mouse URL is filtered out by the part check."""
    pages = {
        ELITEHUBS_SITEMAP: fixture("elitehubs_sitemap.xml"),
        "https://elitehubs.com/sitemap_products_1.xml": fixture("elitehubs_sitemap_products.xml"),
        ELITEHUBS_GPU_URL: fixture("elitehubs_product.html"),
        ELITEHUBS_CPU_URL: fixture("elitehubs_product_cpu.html"),
    }
    res = run_shop("elitehubs", ELITEHUBS_SHOP, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.pages_read == 2
    assert res.requests == 4  # index + products sitemap + 2 product pages
    assert ELITEHUBS_MOUSE_URL not in {it.url for it in res.items}

    by_url = {it.url: it for it in res.items}
    assert set(by_url) == {ELITEHUBS_GPU_URL, ELITEHUBS_CPU_URL}
    gpu = by_url[ELITEHUBS_GPU_URL]
    assert gpu.model.key == "rtx-2060-6gb" and gpu.price == 22201.0
    assert gpu.in_stock is False  # kept as an out-of-stock item, never as a price
    cpu = by_url[ELITEHUBS_CPU_URL]
    assert cpu.model.key == "ryzen-7-7800x3d" and cpu.price == 36999.0
    assert cpu.in_stock is True


# ------------------------------------------------------------------ retailer failure

def test_vedant_sitemap_404_does_not_crash_the_run(tmp_path):
    res = run_shop("vedant", VEDANT_SHOP, FakeFetcher(), Store(tmp_path))
    assert res.items == []
    assert res.errors  # the dead sitemap is reported, the run still finishes


def test_vedant_robots_blocked_sitemap_does_not_crash_the_run(tmp_path):
    fetcher = FakeFetcher(vedant_pages(), blocked=(SITEMAP_URL,))
    res = run_shop("vedant", VEDANT_SHOP, fetcher, Store(tmp_path))
    assert res.items == []
    assert any("robots" in e for e in res.errors)


def test_vedant_dead_product_page_is_skipped(tmp_path):
    pages = vedant_pages()
    del pages[VALID_URL]  # that product vanished (404); the rest still reads
    res = run_shop("vedant", VEDANT_SHOP, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert {it.url for it in res.items} == {DUPLICATE_URL, SALE_URL, OOS_URL}


# ------------------------------------------------------------------ primeabgb woocommerce feed

def _primeabgb_row(name, slug, price_minor, categories, in_stock=True):
    """One Store API row, in the shape the live /wp-json/wc/store/v1/products
    endpoint returned on 2026-12-08 (price in minor units, INR = 2 decimals)."""
    return {"name": name, "slug": slug,
            "permalink": f"https://www.primeabgb.com/product/{slug}/",
            "prices": {"price": str(price_minor), "regular_price": str(price_minor),
                       "currency_code": "INR", "currency_minor_unit": 2},
            "is_in_stock": in_stock,
            "categories": [{"name": c} for c in categories]}


def test_primeabgb_feed_skips_whole_systems(tmp_path):
    """Three real-shape rows from the live feed: a GPU and a RAM stick are
    read; an Alienware gaming desktop is skipped by skip_categories — the
    live probe showed its title would otherwise mis-recognise as a GPU
    (rtx-5070-32gb, taking the 32GB RAM for VRAM)."""
    rows = [
        _primeabgb_row("Zotac Gaming GeForce RTX 5060 Twin Edge OC 8GB GDDR7 Graphics Card",
                       "zotac-gaming-geforce-rtx-5060-twin-edge-oc-8gb-gddr7-graphics-card",
                       4399900, ["Graphic Cards (GPU)"]),
        _primeabgb_row("Corsair Vengeance LPX 16GB (1x16GB) DDR4 3200MHz Desktop RAM",
                       "corsair-vengeance-lpx-16gb-1x16gb-ddr4-3200mhz-desktop-ram",
                       459900, ["RAM (Memory)"]),
        _primeabgb_row("Alienware Aurora R16 Gaming Desktop - Intel Core i7-14700F, 32GB RAM, RTX 5070, 1TB SSD",
                       "alienware-aurora-r16-gaming-desktop-intel-core-i7-14700f-32gb-ram-rtx-5070-1tb-ssd",
                       18999900, ["Gaming Desktop"]),
    ]
    fetcher = FakeFetcher({PRIMEABGB_API: json.dumps(rows)})
    res = run_shop("primeabgb", PRIMEABGB_SHOP, fetcher, Store(tmp_path))
    assert res.errors == []
    assert res.pages_read == 1  # 3 rows < 100, so the feed stops after page 1

    by_url = {it.url: it for it in res.items}
    assert len(by_url) == 2  # the desktop never reaches an item
    gpu = by_url["https://www.primeabgb.com/product/zotac-gaming-geforce-rtx-5060-twin-edge-oc-8gb-gddr7-graphics-card/"]
    assert gpu.model.key == "rtx-5060-8gb" and gpu.price == 43999.0
    assert gpu.in_stock is True
    ram = by_url["https://www.primeabgb.com/product/corsair-vengeance-lpx-16gb-1x16gb-ddr4-3200mhz-desktop-ram/"]
    assert ram.model.key == "ddr4-16gb-3200" and ram.price == 4599.0
    assert not any("alienware" in it.title.lower() for it in res.items)
