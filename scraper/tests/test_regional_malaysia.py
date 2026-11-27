"""Tests for the Malaysia regional shops from issue #21: ALL IT Hypermarket
(allit, listing + product-page details) and Ideal Tech (idealtech, sitemap).

All fixtures are synthetic excerpts modeled on the 2026-11-19 probe evidence
(re-verified 2026-11-20); see the header comment of each file under
tests/fixtures/regional/. No live network is used here — see the dry-run
notes in the coordinator report for the live check.
"""

from pathlib import Path

import pytest

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.models import recognize, slug_might_be_part
from pcgraph.match import slug_text
from pcgraph.parse import allit_offers, extract_listings, extract_product_page, parse_price_text, price_candidates
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIXTURES = Path(__file__).parent / "fixtures" / "regional"


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# The shop blocks as delivered in shops.yaml-snippet.yaml (same text).
ALLIT_YAML = """\
  allit:
    name: ALL IT Hypermarket
    region: my
    currency: MYR
    home: https://www.allithypermarket.com.my/
    runner: home
    method: listing
    page_param: page
    max_pages: 5
    categories:
      gpu: https://www.allithypermarket.com.my/collections/graphic-cards
      cpu: https://www.allithypermarket.com.my/collections/processor
      ram: https://www.allithypermarket.com.my/collections/ram
      ssd: https://www.allithypermarket.com.my/collections/internal-ssd
      mb: https://www.allithypermarket.com.my/collections/motherboard
      psu: https://www.allithypermarket.com.my/collections/power-supply
    detail_categories: [gpu, cpu, ram, ssd, mb, psu]
    max_detail_pages: 60
"""

IDEALTECH_YAML = """\
  idealtech:
    name: Ideal Tech
    region: my
    currency: MYR
    home: https://idealtech.com.my/
    runner: home
    method: sitemap
    sitemap: https://idealtech.com.my/product-sitemap.xml
    pages_per_day: 150
"""

ALLIT = {
    "method": "listing", "region": "my", "currency": "MYR",
    "home": "https://www.allithypermarket.com.my/",
    "runner": "home", "page_param": "page", "max_pages": 5,
    "categories": {
        "gpu": "https://www.allithypermarket.com.my/collections/graphic-cards",
        "cpu": "https://www.allithypermarket.com.my/collections/processor",
        "ram": "https://www.allithypermarket.com.my/collections/ram",
        "ssd": "https://www.allithypermarket.com.my/collections/internal-ssd",
        "mb": "https://www.allithypermarket.com.my/collections/motherboard",
        "psu": "https://www.allithypermarket.com.my/collections/power-supply",
    },
    "detail_categories": ["gpu", "cpu", "ram", "ssd", "mb", "psu"],
    "max_detail_pages": 60,
}

IDEALTECH = {
    "method": "sitemap", "region": "my", "currency": "MYR",
    "home": "https://idealtech.com.my/", "runner": "home",
    "sitemap": "https://idealtech.com.my/product-sitemap.xml",
    "pages_per_day": 150,
}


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
        for key, html in self.pages.items():
            if url.startswith(key):
                return html
        raise FetchError(f"HTTP 404 for {url}", 404)


# ------------------------------------------------------------------ configs

def test_malaysia_shop_configs_load(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(
        "shops:\n" + ALLIT_YAML + IDEALTECH_YAML, encoding="utf-8")
    _, shops = config.load(root)
    allit, idealtech = shops["allit"], shops["idealtech"]
    assert (allit["method"], allit["region"], allit["currency"]) == ("listing", "my", "MYR")
    assert (idealtech["method"], idealtech["region"], idealtech["currency"]) == ("sitemap", "my", "MYR")
    assert allit["runner"] == "github"
    assert idealtech["runner"] == "home"
    assert set(allit["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert set(allit["detail_categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert idealtech["sitemap"] == "https://idealtech.com.my/product-sitemap.xml"
    assert allit["max_pages"] == 5 and idealtech["pages_per_day"] == 150


# ------------------------------------------------------------------ RM prices

@pytest.mark.parametrize("text, value", [
    ("RM1,329.00", 1329.0), ("RM8,399.00", 8399.0), ("RM 13190", 13190.0),
    ("RM 3359", 3359.0), ("RM 3129", 3129.0), ("RM489.00", 489.0),
])
def test_rm_price_formats(text, value):
    assert parse_price_text(text, "MYR")[0] == value


def test_rm_price_range_is_not_one_price():
    # "RM1,329.00 – RM3,049.00" must not parse as a single figure; the listing
    # reader takes the cheapest of the range's own price elements instead.
    assert parse_price_text("RM1,329.00 – RM3,049.00", "MYR") is None


# ------------------------------------------------------------------ ALL IT listings

def test_allit_listing_range_gives_cheapest_variant():
    found = extract_listings(read("allit_listing.html"),
                             "https://www.allithypermarket.com.my/collections/graphic-cards", "MYR")
    by_url = {l.url.split("/products/")[1]: l for l in found}
    assert len(found) == 3
    # multi-variant range: cheapest variant's price, model resolves to that variant
    rx9060 = by_url["asus-dual-amd-radeon-rx-9060-xt-8gb-gddr6-graphics-card-dual-rx9060xt-8g"]
    assert rx9060.price == 1329.0
    assert recognize(rx9060.name, "gpu").key == "rx-9060-xt-8gb"
    rtx5080 = by_url["asus-prime-geforce-rtx-5080-16gb-gddr7-oc-graphics-card-prime-rtx5080-o16g"]
    assert rtx5080.price == 8399.0
    assert recognize(rtx5080.name, "gpu").key == "rtx-5080-16gb"


def test_allit_listing_excludes_crossed_out_and_installment_figures():
    found = extract_listings(read("allit_listing.html"),
                             "https://www.allithypermarket.com.my/collections/graphic-cards", "MYR")
    rtx5080 = [l for l in found if "RTX 5080" in l.name][0]
    # the <del> RM9,499.00 old price and the "4 interest-free payments of
    # RM2,099.75" installment line must not become the price
    assert rtx5080.price == 8399.0
    rx9060 = [l for l in found if "RX 9060" in l.name][0]
    assert rx9060.price == 1329.0  # not the RM110.75/month EMI figure


def test_crossed_out_and_emi_prices_are_flagged_old():
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(
        '<div><del>RM9,499.00</del><span class="emi">RM110.75</span>'
        '<span class="price">RM8,399.00</span></div>', "lxml")
    flagged = {v: old for v, old, _ in price_candidates(soup.find("div"), "MYR")}
    assert flagged[9499.0] is True and flagged[110.75] is True and flagged[8399.0] is False


def test_bare_installment_class_figure_is_not_a_price():
    """Fixed in parse.py (issue #21 consolidation): 'installment' is in
    OLD_CLASS_WORDS, so a bare figure in class='installment-price' is
    flagged old and never becomes the price."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(
        '<div><span class="price">RM8,399.00</span>'
        '<span class="installment-price">RM699.92</span></div>', "lxml")
    flagged = {v: old for v, old, _ in price_candidates(soup.find("div"), "MYR")}
    assert flagged[699.92] is True


def test_allit_ram_listing_range_gives_smallest_kit():
    found = extract_listings(read("allit_ram_listing.html"),
                             "https://www.allithypermarket.com.my/collections/ram", "MYR")
    assert len(found) == 2
    fury = [l for l in found if "Fury Beast" in l.name][0]
    assert fury.price == 489.0
    assert recognize(fury.name, "ram").key == "ddr4-8gb-3200"


# ------------------------------------------------------------------ ALL IT details

def test_allit_product_pages_stock():
    assert extract_product_page(read("allit_product_instock.html"), "MYR").in_stock is True
    assert extract_product_page(read("allit_product_instock.html"), "MYR").price == 8399.0
    oos = extract_product_page(read("allit_product_oos.html"), "MYR")
    assert oos.in_stock is False and oos.price == 1749.0


def test_allit_variant_level_out_of_stock():
    # Cheapest (8GB) variant out of stock, 16GB in stock: the generic reader
    # records the 8GB variant as out of stock at its own price and misses the
    # in-stock 16GB variant — documented limitation, not a silent in-stock sale.
    page = extract_product_page(read("allit_product_variant_oos.html"), "MYR")
    assert page.price == 1329.0 and page.in_stock is False


def test_allit_listing_with_details_marks_sold_out(tmp_path):
    shop = dict(ALLIT, product_parser="allit", categories={"gpu": ALLIT["categories"]["gpu"]},
                detail_categories=["gpu"])
    fetcher = FakeFetcher({
        "https://www.allithypermarket.com.my/collections/graphic-cards": read("allit_listing.html"),
        "https://www.allithypermarket.com.my/products/asus-prime-geforce-rtx-5080": read("allit_product_instock.html"),
        "https://www.allithypermarket.com.my/products/asus-dual-amd-radeon-rx-9060": read("allit_product_variant_oos.html"),
        "https://www.allithypermarket.com.my/products/colorful-geforce-rtx-5050": read("allit_product_oos.html"),
    })
    res = run_shop("allit", shop, fetcher, Store(tmp_path))
    assert not res.errors
    by_key = {it.model.key: it for it in res.items if it.model}
    assert by_key["rtx-5080-16gb"].in_stock is True
    assert by_key["rtx-5080-16gb"].price == 8399.0
    # the RTX 5050 looks in stock on the category page (no stock wording there);
    # only the detail read marks it sold out
    assert by_key["rtx-5050-8gb"].in_stock is False
    assert "rx-9060-xt-8gb" not in by_key  # offers do not identify their variants
    # 2 listing reads (page 2 returns the same fixture, so pagination stops)
    # + 3 product pages
    assert res.pages_read == 2 + 3


# ------------------------------------------------------------------ Ideal Tech

def test_idealtech_category_all_sold_out():
    found = extract_listings(read("idealtech_category.html"),
                             "https://idealtech.com.my/graphic-card/", "MYR")
    assert len(found) == 3
    assert all(l.in_stock is False for l in found)
    assert {l.price for l in found} == {13190.0, 3359.0, 3129.0}
    assert {recognize(l.name, "gpu").key for l in found} == {
        "rtx-5090-32gb", "rtx-5070-12gb", "rx-9070-16gb"}


def _idealtech_oos_page(title: str, price: int) -> str:
    return (f'<html><head><meta property="product:price:amount" content="{price}">'
            f'<meta property="product:price:currency" content="MYR"></head><body>'
            f"<h1>{title}</h1><span class=\"price\">RM {price}</span>"
            '<span class="stock">Sold Out</span></body></html>')


def test_idealtech_sitemap_recognises_sold_out_gpus(tmp_path):
    fetcher = FakeFetcher({
        "https://idealtech.com.my/product-sitemap.xml": read("idealtech_product_sitemap.xml"),
        "https://idealtech.com.my/product/msi-rtx5090-vanguard-soc-32g/":
            _idealtech_oos_page("MSI RTX5090 Vanguard SOC 32G", 13190),
        "https://idealtech.com.my/product/msi-rtx5070-gaming-trio-oc-12g/":
            _idealtech_oos_page("MSI RTX5070 Gaming Trio OC 12G", 3359),
        "https://idealtech.com.my/product/gv-r9070gaming-oc-16gd/":
            _idealtech_oos_page("GIGABYTE Radeon RX 9070 GAMING OC 16G", 3129),
        "https://idealtech.com.my/product/amd-rtx5060-gamingpc/": read("idealtech_product_gamingpc.html"),
        "https://idealtech.com.my/product/rtx5070-gamingpc/": read("idealtech_product_gamingpc.html"),
    })
    res = run_shop("idealtech", IDEALTECH, fetcher, Store(tmp_path))
    assert not res.errors and res.pages_read == 5
    assert all("gamingpc" not in row["u"] or row["m"] is None for row in res.seen)
    assert {it.model.key for it in res.items if it.model} == {
        "rtx-5090-32gb", "rtx-5070-12gb", "rx-9070-16gb"}
    assert all(it.in_stock is False for it in res.items)


def test_idealtech_titles_recognise_with_a_gpu_hint():
    # The fix path: with the category hint the bare titles resolve fine, and
    # whole-PC titles are still rejected by NOT_A_PART.
    assert recognize("MSI RTX5090 Vanguard SOC 32G", "gpu").key == "rtx-5090-32gb"
    assert recognize("MSI RTX5070 Gaming Trio OC 12G", "gpu").key == "rtx-5070-12gb"
    assert recognize("AMD RTX5060 Gaming PC", "gpu") is None


def test_idealtech_rx9070_slug_passes_the_part_filter():
    assert slug_might_be_part(slug_text("https://idealtech.com.my/product/gv-r9070gaming-oc-16gd/"))


def test_gaming_pc_title_is_not_a_gpu():
    assert recognize("AMD RTX5060 Gaming PC", "gpu") is None
    assert recognize("AMD RTX5060 Gaming PC") is None


# ------------------------------------------------------------------ retailer failure

def test_allit_listing_404_does_not_crash_the_run(tmp_path):
    res = run_shop("allit", dict(ALLIT, categories={"gpu": ALLIT["categories"]["gpu"]}),
                   FakeFetcher({}), Store(tmp_path))
    assert res.items == [] and res.errors  # 404 recorded, run survives


def test_allit_robots_blocked_category_does_not_crash_the_run(tmp_path):
    res = run_shop("allit", dict(ALLIT, categories={"gpu": ALLIT["categories"]["gpu"]}),
                   FakeFetcher(blocked=("allithypermarket.com.my/collections",)), Store(tmp_path))
    assert res.items == []


def test_idealtech_sitemap_404_is_reported_not_fatal(tmp_path):
    res = run_shop("idealtech", IDEALTECH, FakeFetcher({}), Store(tmp_path))
    assert res.items == [] and any("sitemap" in e for e in res.errors)


def test_idealtech_sitemap_403_is_reported_not_fatal(tmp_path):
    # Live finding 2026-11-20: the home runner gets HTTP 403 for every Ideal
    # Tech page (sitemap, product and category alike; robots.txt is 200),
    # while the text-fetch crawler reads the site fine — the shop is
    # unreachable from the runner, not misconfigured. The run must record
    # the failure and move on, not crash.
    class ForbiddenFetcher(FakeFetcher):
        def get(self, url, check_robots=True):
            self.asked.append(url)
            raise FetchError(f"HTTP 403 for {url}", 403)

    res = run_shop("idealtech", IDEALTECH, ForbiddenFetcher({}), Store(tmp_path))
    assert res.items == [] and any("sitemap" in e and "403" in e for e in res.errors)


def test_allit_named_variants_keep_their_own_price_and_stock():
    html = read("allit_product_variant_oos.html")
    assert allit_offers(html) == []
    html = html.replace('{"price": "1329.00"', '{"name": "ASUS RX 9060 XT 8GB", "price": "1329.00"')
    html = html.replace('{"price": "3049.00"', '{"name": "ASUS RX 9060 XT 16GB", "price": "3049.00"')
    assert allit_offers(html) == [
        ("ASUS RX 9060 XT 8GB", 1329.0, False),
        ("ASUS RX 9060 XT 16GB", 3049.0, True),
    ]
