"""Tests for the Thailand shops: JIB and Advice (issue #21) plus Banana IT
and GIST Store (added 2026-11-27).

Fixtures are synthetic excerpts modeled on the 2026-11-19 probe (re-verified
2026-11-20) in ``fixtures/regional/`` — see each file's header comment.
The generic reader's behaviour on these fixtures is pinned in two tests
(``test_generic_*``) precisely because it is wrong for Thailand; those
tests document why ``pcgraph.regional_thailand`` exists and should be
updated or removed if ``parse.py`` is fixed generically instead.
"""

from pathlib import Path

import pytest
import yaml

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.models import slug_is_tracked_product
from pcgraph.parse import extract_product_page, parse_price_text, sitemap_locations
from pcgraph.regional_thailand import (
    advice_online_only,
    extract_advice_product_page,
    extract_gist_product_page,
    extract_jib_product_page,
    extract_product_page_for_shop,
    jib_visible_price_is_na,
)
from pcgraph.run import to_bdt
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIX = Path(__file__).parent / "fixtures" / "regional"
ROOT = Path(__file__).parents[2]  # the work-copy root, holding shops.yaml-snippet.yaml

JIB_VALID = "https://www.jib.co.th/web/product/readProduct/79902/51/VGA--RTX-5050"
JIB_NA = "https://www.jib.co.th/web/product/readProduct/79903/52/VGA--RTX-5050-NA"
JIB_OOS = "https://www.jib.co.th/web/product/readProduct/47661/760/VGA--T1000"
ADVICE_VALID = ("https://www.advice.co.th/product/graphic-card-vga-/nvidia-5000-series/"
                "vga-palit-geforce-rtx-5060-ti-dual-8gb-gddr7")
ADVICE_SOLDOUT = ("https://www.advice.co.th/product/graphic-card/nvidia-1000-series/"
                  "3gb-gddr5-pcie-gtx1060-msi-gaming-x")


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages instead of the internet (same shape as the infra tests)."""

    def __init__(self, pages=None, blocked=(), error_urls=None):
        self.pages, self.blocked = pages or {}, blocked
        self.error_urls = error_urls or {}
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        if url in self.error_urls:
            raise FetchError(f"HTTP {self.error_urls[url]} for {url}", self.error_urls[url])
        self.requests_made += 1
        for key, html in self.pages.items():
            if url.startswith(key):
                return html
        raise FetchError(f"HTTP 404 for {url}", 404)


# ------------------------------------------------------------------ config

def _thailand_shops() -> tuple[dict, str]:
    """(Thailand shop blocks, raw config text carrying the branch-exclusion
    note): the merge snippet while it exists, else the merged
    config/shops.yaml (so this test still passes after the coordinator
    merges the snippet and deletes it)."""
    if (ROOT / "shops.yaml-snippet.yaml").exists():
        raw = (ROOT / "shops.yaml-snippet.yaml").read_text(encoding="utf-8")
        return yaml.safe_load(raw) or {}, raw
    raw = (ROOT / "config" / "shops.yaml").read_text(encoding="utf-8")
    all_shops = (yaml.safe_load(raw) or {}).get("shops", {})
    return {sid: s for sid, s in all_shops.items() if s.get("region") == "th"}, raw


def test_thailand_snippet_loads_as_both_shop_configs(tmp_path):
    """The delivered snippet is valid shops.yaml content for jib + advice +
    banana + gist."""
    snippet, raw = _thailand_shops()
    assert set(snippet) == {"jib", "advice", "banana", "gist", "ihavecpu"}  # ihavecpu backup, 2026-12-16
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "shops.yaml").write_text(
        yaml.safe_dump({"user_agent": "test", "shops": snippet}), encoding="utf-8")
    _, shops = config.load(tmp_path)
    for shop_id in ("jib", "advice", "banana", "gist", "ihavecpu"):
        shop = shops[shop_id]
        assert shop["region"] == "th" and shop["currency"] == "THB"
    assert shops["jib"]["runner"] == shops["gist"]["runner"] == "github"
    assert shops["advice"]["runner"] == shops["banana"]["runner"] == "home"
    assert shops["ihavecpu"]["runner"] == "home"  # Cloudflare 403 to the VM
    # JIB: the sitemap proved unreadable in the dry-run, so it is products
    # with the four verified seed URLs; Advice: sitemap discovery.
    assert shops["jib"]["method"] == "products"
    assert shops["jib"]["product_parser"] == "jib"
    assert shops["jib"]["engine"] == "browser"  # plain requests get 403
    assert len(shops["jib"]["product_urls"]) == 10  # +2 Mac seeds 2026-12-18
    assert all(u.startswith("https://www.jib.co.th/web/product/readProduct/")
               for u in shops["jib"]["product_urls"])
    assert shops["advice"]["method"] == "sitemap"
    assert shops["advice"]["sitemap"] == "https://www.advice.co.th/sitemap.xml"
    assert shops["advice"]["product_parser"] == "advice"
    assert shops["advice"]["engine"] == "browser"
    # Advice's sitemap misses its current /product/mac/ range, so the Mac
    # pages are seeded explicitly (Air + iMac; Pro/mini/Studio still needed).
    assert shops["advice"]["sitemap_extra_urls"] == [
        "https://www.advice.co.th/product/mac/macbook-air/13-6-inch-macbook-air-m5",
        "https://www.advice.co.th/product/mac/imac/24-inch-imac-m4"]
    # Banana IT (added 2026-11-27): listing pages, all six categories.
    assert shops["banana"]["method"] == "listing"
    assert shops["banana"]["require_stock"] is True
    assert shops["banana"]["page_param"] == "page"
    assert set(shops["banana"]["categories"]) == {
        "gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}  # mac added 2026-12-16
    assert shops["banana"]["categories"]["gpu"] == \
        "https://www.bnn.in.th/en/p/computer-hardware-diy/computer-hardware-diy-0/graphic-card-0"
    assert shops["banana"]["categories"]["psu"] == \
        "https://www.bnn.in.th/en/p/computer-hardware-diy/case-and-power-supply-0"
    assert shops["banana"]["max_pages"] == 8  # GPU pagination verified to page 8
    # GIST Store: Ryans method from 2026-12-15 - product pages from the
    # sitemap (listings cap at 48 links/category, ?page= robots-blocked),
    # but only what pc-graph tracks: 512 useful components (GPU 42,
    # CPU 51, RAM 90, SSD 65, motherboard 215, PSU 49, live 2026-12-16)
    # plus Macs (none listed at GIST today) of 6,291 sitemap URLs,
    # recognised by SKU shape. Unconfirmed-price pages dropped.
    assert shops["gist"]["method"] == "sitemap"
    assert shops["gist"]["sitemap"] == "https://store.gist.co.th/sitemap.xml"
    assert shops["gist"]["pages_per_day"] == 600
    assert shops["gist"]["sitemap_tracked_only"] is True
    assert "sitemap_all_products" not in shops["gist"]
    assert shops["gist"]["product_parser"] == "gist"
    assert shops["gist"]["require_stock"] is True
    for key in ("categories", "page_param", "max_pages"):
        assert key not in shops["gist"]
    # Branch offers are excluded by robots.txt: the exclusion is documented
    # in the snippet text, but no branch URL is ever configured as a fetch target.
    assert "branch-a999" in raw  # the exclusion note itself
    assert "advice.co.th/branch" not in yaml.safe_dump(snippet)


# ------------------------------------------------------------------ prices

@pytest.mark.parametrize("text, hint, value", [
    ("฿18,900", None, 18900.0), ("฿18,870", "THB", 18870.0),
    ("46,900.-", "THB", 46900.0), ("32,490.-", "THB", 32490.0),
    ("46,900.-", None, None),  # bare JIB price needs the THB hint
    ("฿1,005", "THB", 1005.0),  # the installment figure IS a price-shaped number:
])
def test_thai_price_formats(text, hint, value):
    parsed = parse_price_text(text, hint)
    assert (parsed[0] if parsed else None) == value


def test_installment_line_is_not_a_bare_price():
    # "เริ่มต้น ฿1,005 / เดือน" (from ฿1,005/month) does not parse as a price
    # on its own — the "/ เดือน" tail breaks the price pattern — but a lone
    # ฿1,005 element would, so the installment must be excluded by preferring
    # the Open Graph price (Advice reader), not by the parser.
    assert parse_price_text("฿1,005 / เดือน") is None
    assert parse_price_text("เริ่มต้น ฿1,005 / เดือน") is None


def test_to_bdt_keeps_native_thb_price_when_the_dated_rate_is_missing():
    assert to_bdt(18870.0, "THB", {"BDT": 124.48}) is None
    assert to_bdt(18870.0, "THB", {"BDT": 124.48, "THB": 3.86}) == pytest.approx(18870.0 / 3.86 * 124.48)


# ------------------------------------------------------------------ JIB

def test_jib_valid_page_reads_the_sale_price():
    page = extract_jib_product_page(fixture("jib_product_valid.html"))
    assert page is not None and page.price == 32490.0 and page.in_stock
    assert page.name.startswith("VGA GIGABYTE GEFORCE RTX 5050")


def test_jib_na_price_page_yields_no_item_even_with_jsonld_price():
    """Visible price N/A (last price 2026-11-14) + stale JSON-LD 13,900 THB."""
    assert jib_visible_price_is_na(fixture("jib_product_na_price.html"))
    assert extract_jib_product_page(fixture("jib_product_na_price.html")) is None
    # The generic reader would trust the stale JSON-LD price — pin that gap:
    generic = extract_product_page(fixture("jib_product_na_price.html"), currency_hint="THB")
    assert generic.price == 13900.0 and not generic.in_stock


def test_jib_outofstock_jsonld_page_is_an_outofstock_item_not_in_stock():
    """Visible price present, JSON-LD OutOfStock: keep the observation, don't trust it as stock."""
    page = extract_jib_product_page(fixture("jib_product_oos_jsonld.html"))
    assert page is not None and page.price == 11500.0 and not page.in_stock


def test_jib_products_run_drops_the_na_page_and_keeps_the_rest(tmp_path):
    shop = {"method": "products", "currency": "THB", "product_parser": "jib",
            "product_urls": [JIB_VALID, JIB_NA, JIB_OOS]}
    fetcher = FakeFetcher({JIB_VALID: fixture("jib_product_valid.html"),
                           JIB_NA: fixture("jib_product_na_price.html"),
                           JIB_OOS: fixture("jib_product_oos_jsonld.html")})
    res = run_shop("jib", shop, fetcher, Store(tmp_path))
    assert len(res.items) == 2  # valid + out-of-stock; the N/A page yields NO item
    assert len(res.seen) == 3   # ... but it was still read and recorded
    assert [it.price for it in res.items] == [32490.0, 11500.0]
    assert [it.in_stock for it in res.items] == [True, False]
    valid = res.items[0]
    assert valid.model is not None and valid.model.key == "rtx-5050-8gb"
    assert res.pages_read == 3 and res.errors == []


# ------------------------------------------------------------------ Advice

def test_advice_page_reads_the_og_online_price_not_the_saving_or_installment():
    page = extract_advice_product_page(fixture("advice_product_valid.html"))
    assert page.price == 18870.0 and page.in_stock and page.source == "meta"
    assert page.price not in (30.0, 1005.0, 18900.0)
    assert advice_online_only(fixture("advice_product_valid.html"))


def test_generic_parser_picks_the_saving_figure_on_the_advice_fixture():
    """Pin the gap the Advice reader exists for: the generic reader takes the
    smallest visible price near the title, which here is the ฿30 saving.
    Update/remove this test if parse.py is fixed to prefer Open Graph."""
    generic = extract_product_page(fixture("advice_product_valid.html"), currency_hint="THB")
    assert generic.price == 30.0 and generic.source == "visible"


def test_advice_soldout_thin_page_yields_no_item(tmp_path):
    shop = {"method": "products", "currency": "THB", "product_parser": "advice",
            "product_urls": [ADVICE_SOLDOUT]}
    fetcher = FakeFetcher({ADVICE_SOLDOUT: fixture("advice_product_soldout.html")})
    res = run_shop("advice", shop, fetcher, Store(tmp_path))
    assert res.items == [] and res.pages_read == 1


def test_advice_products_run_tags_online_only_and_recognises_the_gpu(tmp_path):
    shop = {"method": "products", "currency": "THB", "product_parser": "advice",
            "product_urls": [ADVICE_VALID, ADVICE_SOLDOUT]}
    fetcher = FakeFetcher({ADVICE_VALID: fixture("advice_product_valid.html"),
                           ADVICE_SOLDOUT: fixture("advice_product_soldout.html")})
    res = run_shop("advice", shop, fetcher, Store(tmp_path))
    assert len(res.items) == 1
    item = res.items[0]
    assert item.price == 18870.0 and item.in_stock
    assert item.note == "online-only"  # Advice price is online-only; branch offers excluded
    assert item.model is not None and item.model.key == "rtx-5060-ti-8gb"


def test_advice_og_outofstock_with_a_price_is_kept_as_outofstock():
    html = fixture("advice_product_valid.html").replace(
        'content="instock"', 'content="https://schema.org/OutOfStock"')
    page = extract_advice_product_page(html)
    assert page.price == 18870.0 and not page.in_stock


# ------------------------------------------------------------------ Banana IT

BANANA_GPU = ("https://www.bnn.in.th/en/p/computer-hardware-diy/"
              "computer-hardware-diy-0/graphic-card-0")
GIST_GPU = "https://store.gist.co.th/category/pc-gpu"


def test_banana_listing_anchor_wraps_the_card(tmp_path):
    """Banana IT wraps the whole product card in the product link, so the
    link's parent is already the grid. The generic reader used to climb
    straight past the card and find nothing; it now checks the link itself
    first (parse.py, 2026-11-27). Both fixture cards carry real live prices."""
    shop = {"method": "listing", "currency": "THB", "require_stock": True,
            "page_param": "page", "max_pages": 8,
            "categories": {"gpu": BANANA_GPU}}
    pages = {BANANA_GPU + "?page=2": "", BANANA_GPU: fixture("banana_listing.html")}
    res = run_shop("banana", shop, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert "gpu" in res.complete  # page 2 came back empty: category read in full
    assert len(res.items) == 2
    by_price = {it.price: it for it in res.items}
    in_stock = by_price[19990.0]
    assert in_stock.in_stock
    assert in_stock.model is not None and in_stock.model.key == "rtx-5060-ti-8gb"
    oos = by_price[9279.0]
    assert not oos.in_stock  # "Out of stock" label inside the link
    assert oos.model is not None and oos.model.key == "rtx-3050-6gb"


# ------------------------------------------------------------------ GIST Store

def test_gist_listing_thai_out_of_stock_pill_and_price_on_request(tmp_path):
    """The out-of-stock signal is the Thai สินค้าหมด pill, which the generic
    reader used to miss (every GIST card read in-stock); the phrase is now
    in the shared UNAVAILABLE list (parse.py, 2026-11-27). A "Price on
    request" card (สอบถามราคา, no number) yields no item at all. Page 2 is
    robots-disallowed, so the category is never marked complete — expected,
    not an error."""
    shop = {"method": "listing", "currency": "THB", "require_stock": True,
            "page_param": "page", "max_pages": 2,
            "categories": {"gpu": GIST_GPU}}
    res = run_shop("gist", shop, FakeFetcher({GIST_GPU: fixture("gist_listing.html")},
                                             blocked=("page=",)), Store(tmp_path))
    assert res.errors == []
    assert res.pages_read == 1
    assert "gpu" not in res.complete  # page 2 robots-blocked: expected, not an error
    assert len(res.items) == 2  # the price-on-request card yields nothing
    by_price = {it.price: it for it in res.items}
    in_stock = by_price[11900.0]
    assert in_stock.in_stock
    assert in_stock.model is not None and in_stock.model.key == "rtx-5060-8gb"
    oos = by_price[22900.0]
    assert not oos.in_stock  # สินค้าหมด pill on the card
    assert oos.model is not None and oos.model.key == "rtx-5070-12gb"
    assert not any("5090" in it.title for it in res.items)  # price on request: no item


@pytest.mark.parametrize("sku", [
    # GPU / CPU / RAM / SSD / motherboard / PSU SKUs seen live on the six
    # GIST category pages, 2026-12-16 (SKU-only product URLs).
    "GV-N5080GAMING-OC-16GD", "RX9070XT-CL-16G", "5080-16G-VENTUS-3X-OC",
    "ROG-STRIX-RTX5070TI-O16G-GM", "GV-N710D3-2GL", "GT1030-SL-2G-BRK",
    "N30502-06D6-1880VA60", "BX8071514400F", "CM8071504820817",
    "YD7-7800X3D910", "YD5-5600GT1488BOX", "AT8076806415",
    "KF560C36BBE2K2-32", "CMK64GX5M2D6000Z40", "KVR56S46BS8-16",
    "WDS200T2X0E", "SKC3000S_1024G", "SNV3S_1000G", "SDSSDA-250G-G28",
    "PRO-B850M-P-WIFI", "GA_B550M_K_WF6E_1.2", "H610M-COMBO",
    "PRIME-B760-PLUS-D4", "MAG-X870E-GAMING-PLUS-MAX-WIFI", "GA_TRX50_AI_TOP_1.1_2B",
    "GP-P550SS", "RM750E_7Y-2025", "PS-TRS-0650NNSAWE-H", "CX650-GOLD-WH",
    "HX1500I_2025", "SF1000_7Y",
    # Macs (Jolly, 2026-12-16): bare Apple part numbers and descriptive
    # slugs. GIST lists no Mac computers today, so these guard the day
    # one appears.
    "MGN63TH-A", "MC6T4TH%2FA", "macbook-air-m5-13-inch",
    "mac-mini-m4-16gb-256gb", "imac-24-inch-m4",
])
def test_gist_tracked_skus_are_read(sku):
    assert slug_is_tracked_product(sku)


@pytest.mark.parametrize("sku", [
    # Everything else in the 6,291-URL sitemap: never downloaded.
    "3500X-TG-BK", "5000D-AIRFLOW-BK", "4000D-AIRFLOW-TG-WH",   # cases
    "27E1N1100D%2F67", "241V8LB%2F67",                          # monitors
    "3YM76AA", "20N3XC0", "4X40T84059",                         # notebooks
    "0693C002PH-BH-7",                                          # printer
    "WD10EZEX", "ST1000DM010",                                  # HDDs (not tracked)
    "IPA7-MC9X4TH%2FA", "IPM7-MXN63TH%2FA",                     # iPad
    "IP-15-128GB_BL_-MTP43ZP%2FA", "IPP11M5-ME2T4TH%2FA",       # iPhone / iPad Pro
    "KEY-MXK73TH%2FA", "CAB-MW2R3ZA%2FA", "CASE-MW983FE%2FA",   # Apple accessories
    "macbook-air-case-13-inch", "sleeve-mbp14-stm",             # Mac accessories
    "1VV22A", "0B36039",                                        # accessories
])
def test_gist_untracked_skus_are_never_read(sku):
    assert not slug_is_tracked_product(sku)


def test_gist_unconfirmed_price_page_yields_no_item():
    """Live 2026-12-15: GIST RTX 5080 pages say stock/price are awaiting
    distributor confirmation, and the generic reader reads the 5,000 THB
    free-shipping threshold as the price. The GIST parser drops them."""
    html = ("<html><head><title>GIGABYTE GeForce RTX 5080 GAMING OC 16GB</title>"
            "</head><body><h1>GIGABYTE GeForce RTX 5080 GAMING OC 16GB</h1>"
            "<p>รอยืนยันสต็อกและราคาล่าสุดจากผู้จัดจำหน่าย สอบถามราคา</p>"
            "<p>ส่งฟรีเมื่อครบ ฿5,000</p></body></html>")
    assert extract_gist_product_page(html) is None
    shop = {"currency": "THB", "product_parser": "gist", "require_stock": True}
    assert extract_product_page_for_shop(shop, html) is None


# ------------------------------------------------------------------ dispatch / failure

def test_product_page_dispatch_falls_back_to_generic_without_a_parser():
    shop = {"currency": "THB"}
    page = extract_product_page_for_shop(shop, fixture("jib_product_valid.html"))
    assert page is not None and page.price == 32490.0
    shop = {"currency": "THB", "product_parser": "advice"}
    page = extract_product_page_for_shop(shop, fixture("advice_product_valid.html"))
    assert page is not None and page.price == 18870.0


def test_thailand_products_run_survives_404_robots_and_server_errors(tmp_path):
    shop = {"method": "products", "currency": "THB", "product_parser": "advice",
            "product_urls": [ADVICE_VALID, "https://www.advice.co.th/product/gone",
                             "https://www.advice.co.th/branch-a999/some-branch-offer",
                             "https://www.advice.co.th/product/broken"]}
    fetcher = FakeFetcher({ADVICE_VALID: fixture("advice_product_valid.html")},
                          blocked=("branch-a999",),
                          error_urls={"https://www.advice.co.th/product/broken": 500})
    res = run_shop("advice", shop, fetcher, Store(tmp_path))
    assert len(res.items) == 1 and res.items[0].price == 18870.0
    assert res.pages_read == 1  # 404 + robots-blocked pages are skipped silently
    assert len(res.errors) == 1 and "500" in res.errors[0]  # ... the 500 is recorded
    # ... and the run still works when the generic entry point is used with no URLs:
    empty = run_shop("advice", {"method": "products", "currency": "THB", "product_urls": []},
                     FakeFetcher(), Store(tmp_path))
    assert empty.items == [] and empty.errors == []


# ------------------------------------------------------------------ sitemaps

def test_advice_sitemap_excerpt_lists_product_urls():
    is_index, entries = sitemap_locations(fixture("advice_sitemap_excerpt.xml"))
    assert not is_index
    urls = [u for u, _ in entries]
    assert ADVICE_VALID in urls
    assert ("https://www.advice.co.th/product/cpu/intel-1700/"
            "cpu-intel-core-i5-12400f-lga-1700") in urls
    # The category URL itself is not a product page:
    assert "https://www.advice.co.th/product/graphic-card-vga-" in urls


def test_jib_sitemap_as_probed_has_no_entries():
    """What the probe could read of JIB's sitemap: nothing. The dry-run, not
    this fixture, decides whether the repo's Fetcher + parser can read it."""
    is_index, entries = sitemap_locations(fixture("jib_sitemap_empty.xml"))
    assert not is_index and entries == []


@pytest.mark.parametrize("availability", ["out of stock", "OutOfStock", "pre-order", "backorder", "unknown", ""])
def test_advice_requires_positive_stock_evidence(availability):
    html = fixture("advice_product_valid.html").replace('content="instock"', f'content="{availability}"')
    assert not extract_advice_product_page(html).in_stock


@pytest.mark.parametrize("bad_price", ["NaN", "Infinity", "", "0"])
def test_advice_never_substitutes_a_saving_for_the_payable_price(bad_price):
    html = fixture("advice_product_valid.html").replace('content="18870.00"', f'content="{bad_price}"')
    page = extract_advice_product_page(html)
    assert page.price is None and not page.in_stock
