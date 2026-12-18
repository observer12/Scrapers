"""GCC Gaming PC (UAE) + PrimeABGB reactivation (India), 2026-12-16.

Both shops are strict-scope: only GPU, CPU, RAM, SSD, motherboard and PSU
are ever requested (neither sells Macs -- GCC's sitemap has none, and
PrimeABGB's only Apple-category product is AirPods).

GCC Gaming PC: sitemap method with ``sitemap_suffixes`` -- every product
slug ends with its category, so cases/cooling/pre-builts are refused from
the sitemap alone. Probe evidence (2026-12-16, validation VM): robots 200
(``/api/`` disallowed), en-products sitemap 913 URLs / 232 tracked, one
product page per category 200 with JSON-LD AED price + InStock. Titles
drop the brand on boards/PSUs ("MAG B860 TOMAHAWK WIFI"); the slug keeps
it. Prices print with the Arabic AED symbol (د.إ), including under 1,000.

PrimeABGB: WooCommerce Store API queried per tracked category only
(``woocommerce_categories``), never the whole feed. Probe evidence:
robots 200, category counts gpu 634 / cpu 165 / ram 540 / ssd 321 /
mb 555 / psu 258, sample rows carry INR prices + ``is_in_stock``.
"""

import json

from pcgraph import config
from pcgraph.http import FetchError
from pcgraph.parse import parse_price_text
from pcgraph.sources import _recognize_sitemap, run_shop
from pcgraph.store import Store


class FakeFetcher:
    """Serves saved pages by URL substring; longest key wins."""

    def __init__(self, pages=None):
        self.pages = pages or {}
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        self.requests_made += 1
        for key in sorted(self.pages, key=len, reverse=True):
            if key in url:
                return self.pages[key]
        raise FetchError(f"HTTP 404 for {url}", 404)


# --------------------------------------------------------------------- GCC

GCC_SHOP = {
    "method": "sitemap", "region": "ae", "currency": "AED",
    "home": "https://gccgamingpc.com/", "runner": "github",
    "require_stock": True,
    "sitemap": "https://gccgamingpc.com/sitemap/en-products.xml",
    "sitemap_suffixes": ["-graphics-cards", "-processors", "-memory",
                         "-storage", "-motherboards", "-power-supplies"],
    "pages_per_day": 200, "max_minutes": 25,
}

GCC_SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://gccgamingpc.com/en/product/msi-geforce-rtx-5070-ti-16g-shadow-3x-oc-graphics-cards</loc></url>
  <url><loc>https://gccgamingpc.com/en/product/msi-mag-b860-tomahawk-wifi-motherboards</loc></url>
  <url><loc>https://gccgamingpc.com/en/product/xigmatek-fury-gd-850w-80-plus-gold-modular-power-supplies</loc></url>
  <url><loc>https://gccgamingpc.com/en/product/msi-mag-forge-m100a-rgb-micro-atx-cases</loc></url>
  <url><loc>https://gccgamingpc.com/en/product/deepcool-ak620-digital-pro-cooling</loc></url>
  <url><loc>https://gccgamingpc.com/en/gaming-pcs/gcc-haven-ryzen-7-9800x3d-rtx-5080-pre-built-pcs</loc></url>
  <url><loc>https://gccgamingpc.com/en/product/havit-ms966-gaming-mouse-black-mice</loc></url>
</urlset>
"""


def _gcc_product(name, price, availability="InStock"):
    return f"""<html><head>
<script type="application/ld+json">{{"@context":"https://schema.org","@type":"Product",
"name":{json.dumps(name)},"offers":{{"@type":"Offer","price":{price},
"priceCurrency":"AED","availability":"https://schema.org/{availability}"}}}}</script>
</head><body><h1>{name}</h1><p>د.إ {price:,}</p><p>In Stock</p></body></html>"""


def test_gcc_sitemap_reads_only_tracked_categories(tmp_path):
    fetcher = FakeFetcher({
        "en-products.xml": GCC_SITEMAP,
        "rtx-5070-ti": _gcc_product("MSI GeForce RTX 5070 Ti 16G SHADOW 3X OC", 6549),
        # Brand only in the slug; title alone does not recognise.
        "b860-tomahawk": _gcc_product("MAG B860 TOMAHAWK WIFI", 983),
        "fury-gd-850w": _gcc_product("FURY GD 850W 80 Plus GOLD MODULAR", 475),
    })
    res = run_shop("gccgamingpc", GCC_SHOP, fetcher, Store(tmp_path))

    assert res.errors == []
    # Strict scope: case, cooler, pre-built and mouse pages never requested.
    for url in fetcher.asked:
        assert "en-products.xml" in url or url.endswith(
            tuple(GCC_SHOP["sitemap_suffixes"])), url
    by_key = {i.model.key: i for i in res.items if i.model}
    assert set(by_key) == {"rtx-5070-ti-16gb", "msi-mag-b860-tomahawk-wifi",
                           "xigmatek-fury-gd-gold-850w"}
    assert by_key["msi-mag-b860-tomahawk-wifi"].price == 983.0
    assert by_key["xigmatek-fury-gd-gold-850w"].price == 475.0
    assert all(i.in_stock and i.price > 0 for i in by_key.values())


def test_arabic_aed_price_formats():
    # د.إ is AED; under-1,000 prices have no thousands separator, so the
    # symbol itself must be recognised or the visible price is missed and
    # a neighbouring related-product price can win instead.
    assert parse_price_text("د.إ 475", "AED") == (475.0, False)
    assert parse_price_text("د.إ 1,299", "AED") == (1299.0, False)
    assert parse_price_text("Save د.إ 31", "AED") == (31.0, True)


# ----------------------------------------------------------------- PrimeABGB

PRIME_SHOP = {
    "method": "woocommerce", "region": "in", "currency": "INR",
    "home": "https://www.primeabgb.com", "runner": "github",
    "require_stock": True,
    "woocommerce_categories": {"gpu": 151, "cpu": 33, "ram": 175,
                               "ssd": 217, "mb": 362, "psu": 427},
    "max_pages": 10,
}


def _woo_row(name, price, in_stock=True, currency="INR", slug=None):
    return {
        "name": name,
        "permalink": f"https://www.primeabgb.com/online-price-reviews-india/{slug or name.lower().replace(' ', '-')}/",
        "is_in_stock": in_stock,
        "prices": {"price": str(price), "currency_code": currency,
                   "currency_minor_unit": 0},
        "categories": [{"name": "Tracked"}],
        "tags": [], "short_description": "", "description": "",
    }


def test_primeabgb_reads_only_tracked_categories(tmp_path):
    gpu = _woo_row("Asus Dual RTX 5060 Ti 8GB GDDR7 OC Edition Graphic Card", 65100)
    pages = {
        "category=151": json.dumps([
            gpu,
            _woo_row("MSI RTX 5080 Ventus 3X OC 16GB Graphics Card", 254200,
                     in_stock=False),
            # Wrong-currency row (wrong store view) must never be recorded.
            _woo_row("Gigabyte RTX 5070 Gaming OC 12GB Graphics Card", 999,
                     currency="USD"),
            # Used row in a new-stock shop must not become a new price.
            _woo_row("Used RTX 4070 12GB Graphics Card", 30000),
        ]),
        "category=33": json.dumps([
            _woo_row("AMD Ryzen 9 9950X Processor", 47120)]),
        "category=175": json.dumps([
            _woo_row("G.Skill Aegis 8GB 3200MHz DDR4 Memory", 5890)]),
        "category=217": json.dumps([
            _woo_row("Crucial BX500 240GB SATA SSD", 5456),
            # Portable SSD sits in the SSD category; not a tracked part.
            _woo_row("SANDISK 1TB Extreme Portable SSD V3", 21746)]),
        "category=362": json.dumps([
            _woo_row("MSI MAG X870E Tomahawk WIFI ATX Motherboard", 38440),
            gpu,  # same product listed in two categories counts once
        ]),
        "category=427": json.dumps([
            _woo_row("Adata XPG Pylon 550W Bronze SMPS", 4030)]),
    }
    fetcher = FakeFetcher(pages)
    res = run_shop("primeabgb", PRIME_SHOP, fetcher, Store(tmp_path))

    assert res.errors == []
    # Strict scope: every request is one of the six tracked categories.
    assert len(fetcher.asked) == 6
    assert all("category=" in url for url in fetcher.asked)
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    recognised = [i for i in res.items if i.model]
    keys = [i.model.key for i in recognised]
    assert keys.count("rtx-5060-ti-8gb") == 1          # deduped
    assert "rtx-5070-12gb" not in keys                 # wrong currency dropped
    assert not any(i.used for i in res.items)          # used row dropped
    assert not any("Portable" in i.title and i.model for i in res.items)
    oos = [i for i in recognised if i.model.key == "rtx-5080-16gb"]
    assert oos and oos[0].in_stock is False            # stock signal kept
    assert {i.model.category for i in recognised} == {
        "gpu", "cpu", "ram", "ssd", "mb", "psu"}


def test_primeabgb_category_failure_is_reported_not_fatal(tmp_path):
    fetcher = FakeFetcher({"category=151": json.dumps([
        _woo_row("Asus Dual RTX 5060 Ti 8GB GDDR7 OC Edition Graphic Card", 65100)])})
    res = run_shop("primeabgb", PRIME_SHOP, fetcher, Store(tmp_path))
    # Other categories 404: errors recorded, gpu still lands, and only
    # the category read in full is marked complete.
    assert res.complete == {"gpu"}
    assert len(res.errors) == 5
    assert any(i.model and i.model.key == "rtx-5060-ti-8gb" for i in res.items)


# -------------------------------------------------------------------- config

def test_batch3_shop_config_is_pinned():
    _, shops = config.load()
    gcc = shops["gccgamingpc"]
    assert (gcc["method"], gcc["region"], gcc["currency"], gcc["runner"]) == \
        ("sitemap", "ae", "AED", "github")
    assert gcc["sitemap"] == "https://gccgamingpc.com/sitemap/en-products.xml"
    assert set(gcc["sitemap_suffixes"]) == {
        "-graphics-cards", "-processors", "-memory",
        "-storage", "-motherboards", "-power-supplies", "-macbooks"}
    assert "categories" not in gcc  # Macs come via the -macbooks sitemap suffix

    prime = shops["primeabgb"]
    assert (prime["method"], prime["region"], prime["currency"],
            prime["runner"]) == ("woocommerce", "in", "INR", "github")
    assert prime["woocommerce_categories"] == {
        "gpu": 151, "cpu": 33, "ram": 175, "ssd": 217, "mb": 362, "psu": 427,
        "mac": 1580}  # laptop category; recognise() keeps Macs only


def test_slug_fallback_never_turns_a_whole_pc_into_its_gpu():
    # Ideal Tech shape: title says gaming PC, slug alone reads as a GPU.
    assert _recognize_sitemap("AMD RTX5060 Gaming PC",
                              "amd-rtx5060-gamingpc") is None
    assert _recognize_sitemap("MAG B860 TOMAHAWK WIFI",
                              "msi-mag-b860-tomahawk-wifi-motherboards").key == \
        "msi-mag-b860-tomahawk-wifi"
