"""Four-shops batch 2 (2026-12-16): Computech Store (India), Gear-up.me
(UAE) and iHAVECPU (Thailand backup). Scope is strictly the six component
categories plus Macs.

Probe outcomes pinned here:
- Computech answers the VM (200s): sitemap method, because robots.txt
  disallows every query-string URL. Product pages carry JSON-LD price +
  availability, so require_stock is on.
- Gear-up.me and iHAVECPU answer HTTP 403 to the VM (Cloudflare for
  iHAVECPU; Gear-up as in November). They are configured for the home
  runner only, with category/search URLs from the search index, and no
  live yield is claimed until a home run produces priced listings.
  Gear-up's root store view is UAE/AED - the /sar/, /bhd/, /kwd/ and
  /omr/ views are other countries and must never be configured.
"""

from pathlib import Path

from pcgraph import config
from pcgraph.models import recognize
from pcgraph.parse import extract_listings, extract_product_page

FIXTURES = Path(__file__).parent / "fixtures" / "regional"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _shops() -> dict:
    _, shops = config.load()
    return shops


# ------------------------------------------------------------------ config

def test_computech_config_is_sitemap_on_github():
    shop = _shops()["computech"]
    assert (shop["region"], shop["currency"], shop["runner"]) == ("in", "INR", "github")
    assert shop["method"] == "sitemap"
    assert shop["sitemap"] == "https://computechstore.in/sitemap.xml"
    assert shop["require_stock"] is True
    assert shop["pages_per_day"] == 300  # pilot rotation budget
    # robots.txt disallows /*?*: no query-string discovery may creep back in
    assert "?" not in shop["sitemap"]
    for key in ("categories", "page_param", "search_url"):
        assert key not in shop


def test_gearup_config_is_home_listing_uae_root_only():
    shop = _shops()["gearup"]
    assert (shop["region"], shop["currency"], shop["runner"]) == ("ae", "AED", "home")
    assert shop["method"] == "listing"
    assert shop["engine"] == "browser"
    assert shop["require_stock"] is True
    assert shop["page_param"] == "p"  # Magento pagination
    assert set(shop["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}
    urls = [u for v in shop["categories"].values()
            for u in (v if isinstance(v, list) else [v])]
    for url in urls:
        assert url.startswith("https://gear-up.me/")
        # other store views price in SAR/BHD/KWD/OMR - never configure them
        assert not any(f"/{view}/" in url for view in ("sar", "bhd", "kwd", "omr"))
    assert shop["categories"]["psu"] == \
        "https://gear-up.me/chassis-and-psu/power-supply-unit.html"
    assert shop["categories"]["mac"] == [
        "https://gear-up.me/laptops/macbook.html",
        "https://gear-up.me/computers/mini-pc/mac-mini.html",
    ]


def test_ihavecpu_config_is_home_search_html_only():
    shop = _shops()["ihavecpu"]
    assert (shop["region"], shop["currency"], shop["runner"]) == ("th", "THB", "home")
    assert shop["method"] == "search"
    assert shop["engine"] == "browser"  # Cloudflare 403 to plain requests
    assert shop["search_url"] == "https://ihavecpu.com/product/search/{query}"
    assert "/api" not in shop["search_url"]  # robots.txt disallows /api
    assert shop["searches_per_day"] == 120  # pilot budget
    assert shop["every_day"] == ["gpu", "cpu"]


# ------------------------------------------------------------------ parsers

def test_computech_product_page_price_and_stock():
    page = extract_product_page(fixture("computech_product.html"),
                                currency_hint="INR", require_stock=True)
    assert page.price == 63799.0  # selling price, not the struck-through list price
    assert page.in_stock is True
    assert recognize(page.name, "gpu").key == "rtx-5060-ti-8gb"


def test_computech_out_of_stock_is_not_in_stock():
    html = fixture("computech_product.html").replace("InStock", "OutOfStock")
    page = extract_product_page(html, currency_hint="INR", require_stock=True)
    assert page.in_stock is False


def test_gearup_listing_aed_prices_and_stock():
    listings = extract_listings(fixture("gearup_listing.html"),
                                "https://gear-up.me/graphics-card.html",
                                currency_hint="AED", require_stock=True)
    by_name = {l.name: l for l in listings}
    assert len(listings) == 2
    rtx = next(l for n, l in by_name.items() if "RTX 3050" in n)
    assert (rtx.price, rtx.in_stock) == (1916.0, True)  # special, not regular, price
    assert recognize(rtx.name, "gpu").key == "rtx-3050-8gb"
    rx = next(l for n, l in by_name.items() if "RX 9070 GRE" in n)
    assert (rx.price, rx.in_stock) == (3567.0, False)
    assert recognize(rx.name, "gpu").key == "rx-9070-gre-12gb"


def test_ihavecpu_search_baht_price_and_bundle_rejected():
    listings = extract_listings(fixture("ihavecpu_search.html"),
                                "https://ihavecpu.com/product/search/RTX+5060")
    gpu = next(l for l in listings if "INNO3D" in l.name)
    assert gpu.price == 16990.0
    assert recognize(gpu.name, "gpu").key == "rtx-5060-8gb"
    # the whole-PC bundle card may be read as a listing, but it must not
    # recognise as the searched GPU model (run_search only records exact
    # model matches), so bundle prices cannot leak onto the GPU chart
    bundle = next(l for l in listings if "DEC26" in l.name)
    model = recognize(bundle.name, "gpu")
    assert model is None or model.key != "rtx-5060-8gb"
