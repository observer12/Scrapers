"""Tests for Vedant Computers (India, INR) from issue #21.

Method: sitemap — robots.txt disallows ?page=/?sort=/?limit= crawling, so product
pages are discovered from the OpenCart google_sitemap feed and read with the
generic product-page extractor (JSON-LD Product.offers is primary). Fixtures are
synthetic excerpts modeled on the 2026-11-19 probe (see the header comment in
each file under tests/fixtures/regional/vedant_*).
"""

from pathlib import Path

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
