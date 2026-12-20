"""Run with:  cd scraper && python -m pytest -q"""

from pathlib import Path

import pytest

from pcgraph.http import Blocked
from pcgraph.match import is_match, slug_text, tokens
from pcgraph.models import recognize
from pcgraph.parse import extract_amazon, extract_listings, extract_product_page, parse_price_text, sitemap_locations
from pcgraph.robots import Robots
from pcgraph.models import Model
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIX = Path(__file__).parent / "fixtures"
FX = {"BDT": 122.0, "INR": 88.0}


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


RTX5060 = {"id": "rtx-5060", "name": "RTX 5060", "category": "gpu", "search": "rtx 5060",
           "include": ["rtx", "5060"], "exclude": ["ti"], "usd": [200, 900]}
RTX5060TI16 = {"id": "rtx-5060-ti-16gb", "name": "RTX 5060 Ti 16GB", "category": "gpu",
               "search": "rtx 5060 ti 16gb", "include": ["rtx", "5060", "ti", "16gb"], "exclude": [],
               "usd": [330, 1200]}


# ------------------------------------------------------------------ matching

@pytest.mark.parametrize("text,expected", [
    ("GeForce RTX5060 8G", ["geforce", "rtx", "5060", "8gb"]),
    ("RTX 5060Ti 16 GB", ["rtx", "5060", "ti", "16gb"]),
    ("Radeon RX9070XT", ["radeon", "rx", "9070", "xt"]),
    ("DDR5 6000MHz 32GB (2x16GB)", ["ddr5", "6000", "32gb", "2x16gb"]),
    ("DDR4 3200 MT/s", ["ddr4", "3200"]),
    ("Core i5-14400F", ["core", "i5", "14400f"]),
])
def test_tokens(text, expected):
    assert tokens(text) == expected


def test_match_rules():
    assert is_match(RTX5060, "MSI GeForce RTX 5060 Ventus 2X OC 8GB")
    assert not is_match(RTX5060, "ASUS Dual RTX 5060 Ti 8GB")           # excluded word
    assert not is_match(RTX5060, "ASUS TUF A15 RTX 5060 Laptop")        # category exclude
    assert not is_match(RTX5060, "Ryzen 5 7600 RTX 5060 Gaming PC")     # prebuilt
    assert is_match(RTX5060TI16, "Inno3D GeForce RTX 5060Ti 16GB Twin X2")
    cpu = {"category": "cpu", "include": ["ryzen", "7600"], "exclude": []}
    assert is_match(cpu, "AMD Ryzen 5 7600 Processor")
    assert not is_match(cpu, "AMD Ryzen 5 7600X Processor")            # different model token
    either = {"category": "ssd", "include": ["990", "pro|evo"], "exclude": []}
    assert is_match(either, "Samsung 990 EVO 1TB")
    ram = {"category": "ram", "include": ["ddr5", "32gb", "6000"], "exclude": []}
    assert is_match(ram, "CORSAIR Vengeance 32GB (2 x 16GB) 288-Pin PC RAM DDR5 6000")  # "PC RAM" is fine for RAM


def test_slug_text():
    assert slug_text("https://x.com/a/b/msi-rtx-5060.html?x=1") == "msi-rtx-5060"


# ------------------------------------------------------------------ prices

@pytest.mark.parametrize("text,value,old", [
    ("48,500৳", 48500, False),
    ("৳ 47,900", 47900, False),
    ("Tk 51,500", 51500, False),
    ("Special Price Tk 49,800", 49800, False),
    ("Regular Price: 68,000৳", 68000, True),
    ("Save ৳2,500", 2500, True),
    ("₹56,500", 56500, False),
    ("Rs. 1,23,456", 123456, False),
    ("$299.99 (2 Offers)", 299.99, False),
    ("Ex Tax: ৳ 47,900", 47900, False),
])
def test_parse_price_text(text, value, old):
    assert parse_price_text(text) == (value, old)


@pytest.mark.parametrize("text", ["8GB GDDR7", "EMI Tk 4,150/month", "TBA", "2535 MHz", "Buy Now", ""])
def test_not_prices(text):
    assert parse_price_text(text) is None


# ------------------------------------------------------------------ listing pages

def by_url(listings):
    return {l.url.rsplit("/", 1)[-1]: l for l in listings}


def test_startech_listing():
    got = by_url(extract_listings(fixture("startech_listing.html"), "https://www.startech.com.bd/component/graphics-card"))
    assert got["msi-rtx-5060-ventus-2x-oc"].price == 48500             # new price, not the old one
    assert got["msi-rtx-5060-ventus-2x-oc"].name.startswith("MSI GeForce RTX 5060")
    assert got["gigabyte-rtx5060-windforce-oc-8g"].price == 46900
    assert got["zotac-rtx-5060-twin-edge"].in_stock is False
    assert "palit-rtx-5060-dual" not in got                           # "TBA" has no price
    assert "graphics-card" not in got and "msi-graphics-card" not in got  # menu links are not products
    assert len(got) == 5


def test_skyland_listing():
    got = by_url(extract_listings(fixture("skyland_listing.html"), "https://www.skyland.com.bd/component/graphics-card"))
    assert got["gigabyte-rtx-5060-windforce-oc-8g"].price == 47900
    assert got["msi-geforce-rtx-5060-8g-ventus-2x"].price == 49000
    assert got["asus-prime-rtx-5060-o8g"].in_stock is False


def test_mdcomputers_old_price_first_without_markup():
    got = by_url(extract_listings(fixture("mdcomputers_search.html"), "https://mdcomputers.in/index.php?route=product/search"))
    assert got["msi-rtx-5060-shadow-2x-oc-graphics-card-g5060-8s2c"].price == 56500
    assert got["inno3d-rtx5060-twin-x2-oc-v2"].price == 56999
    assert got["zotac-rtx-5060-ti-8gb-twin-edge"].price == 49999
    assert got["asus-dual-graphics-card-rtx5060-o8g"].in_stock is False


def test_newegg_search():
    listings = extract_listings(fixture("newegg_search.html"), "https://www.newegg.com/p/pl?d=rtx+5060")
    got = {l.url.split("/p/")[1].split("?")[0]: l for l in listings}
    assert got["N82E16814932770"].price == 299.99                     # split $<strong>299</strong><sup>.99</sup>
    assert got["N82E16814137970"].price == 309.99                     # shipping cost ignored
    assert got["N82E16814126750"].in_stock is False
    assert got["3D5-002D-000J4"].price == 1034                        # prebuilt is read, then filtered by matching


# ------------------------------------------------------------------ product pages

def test_product_page_jsonld():
    page = extract_product_page(fixture("techland_product.html"))
    assert page.name == "ASUS Dual GeForce RTX 5060 8GB GDDR7 Graphics Card"
    assert page.price == 52500 and page.in_stock


def test_product_page_without_structured_data():
    page = extract_product_page(fixture("ryans_product.html"))
    assert page.price == 49800 and page.in_stock and page.source == "visible"
    oos = extract_product_page(fixture("ryans_product_oos.html"))
    assert oos.price == 47000 and oos.in_stock is False


def test_sitemap_parsing():
    is_index, entries = sitemap_locations(fixture("sitemap_index.xml"))
    assert is_index and entries[0][0] == "https://shop.test/product-sitemap.xml"
    is_index, entries = sitemap_locations(fixture("sitemap_products.xml"))
    assert not is_index and ("https://shop.test/msi-rtx-5060-ventus-2x-oc-8gb", "2026-10-01") in entries


# ------------------------------------------------------------------ robots.txt

def test_robots_wildcards():
    r = Robots("User-agent: *\nAllow: /\nDisallow: /product/search\nDisallow: /*?*product_id=\nDisallow: /*page=1$\n")
    assert r.allowed("/component/graphics-card?page=2")
    assert not r.allowed("/product/search?search=rtx")
    assert not r.allowed("/x?a=1&product_id=5")
    assert not r.allowed("/component/ssd?page=1")
    assert r.allowed("/component/ssd?page=12")
    r2 = Robots("User-agent: Googlebot\nDisallow: /\n\nUser-agent: *\nDisallow: /search\n")
    assert r2.allowed("/category/gpu") and not r2.allowed("/search?q=x")
    assert Robots("").allowed("/anything")


# ------------------------------------------------------------------ recognising models

@pytest.mark.parametrize("title,category,key", [
    ("MSI GeForce RTX 5060 Ti 16G SHADOW 2X OC PLUS 16GB GDDR7 Graphics Card #G506T-16S2CP", None, "rtx-5060-ti-16gb"),
    ("PNY GeForce RTX 5060 8GB Dual Fan GDDR7 Graphics Card", None, "rtx-5060-8gb"),
    ("ZOTAC GAMING GeForce RTX 5060 SOLO Graphics Card", "gpu", "rtx-5060-8gb"),             # memory not written
    ("XFX Swift AMD Radeon RX 9070XT Triple Fan Gaming Edition 16GB GDDR6 Graphics Card", None, "rx-9070-xt-16gb"),
    ("Gigabyte RTX 3050 Windforce OC V2 6GB Graphics Card", None, "rtx-3050-6gb"),
    ("Intel 12th Gen Alder Lake Core i5 12400F Processor (Without GPU-OEM/Tray)", None, "core-i5-12400f"),
    ("Intel - 14th gen 14400f 10 core 2.5ghz tray processor", None, "core-i5-14400f"),
    ("Intel Core Ultra 5 Desktop Processor 225F 10 cores", None, "core-ultra-5-225f"),
    ("AMD Ryzen 7 9800X3D 4.7GHz-5.2GHz 8 Core 104MB Cache AM5 Socket Processor", None, "ryzen-7-9800x3d"),
    ("AMD Ryzen 5 5500 6-Core Desktop Processor with Wraith Stealth Cooler", None, "ryzen-5-5500"),
    ("PNY XLR8 Gaming 32GB (16X2) DDR5 6000MHz RGB Desktop RAM", None, "ddr5-32gb-6000"),
    ("Corsair Vengeance 32GB (16GBx2) 6000MHz 1.30V CL36 DDR5 RAM", None, "ddr5-32gb-6000"),
    ("Kingston 8GB DDR4 3200MHz Laptop RAM", None, "ddr4-8gb-3200-laptop"),
    ("Samsung 1TB 990 EVO Plus PCIe 4.0 x4 NVMe 2.0 Internal SSD", None, "samsung-990-evo-plus-1tb"),
    ("Samsung 990 Pro 1TB M.2 2280 SSD #MZ-V9P1T0BW", None, "samsung-990-pro-1tb"),
    ("Western Digital WD Black SN770 1TB M.2 2280 PCIe Gen4 NVMe SSD", None, "wd-sn770-1tb"),
    ("Crucial P310 1TB SSD, PCIe Gen4 NVMe M.2 2280, for Laptop, Desktop (PC), & Handheld Gaming Consoles", None, "crucial-p310-1tb"),
])
def test_recognize(title, category, key):
    m = recognize(title, category)
    assert m is not None and m.key == key


@pytest.mark.parametrize("title", [
    "Lenovo LOQ 15 Core i5 13450HX RTX 4050 6GB Laptop",
    "HP Pro Tower 280 G9 Core i5 12500 8GB RAM 512GB SSD Desktop",
    "HP Pro Tower 280 G9 Intel Core i5-12500 Desktop PC",
    "Samsung T7 Portable SSD, 1TB External Solid State Drive",
    "AMD Ryzen 5 7600X + GIGABYTE B650 AORUS ELITE AX Motherboard",
    "DeepCool GH-01 A-RGB Graphics Card Holder",
    "XFX Radeon RX 9070XT 16GB Graphics Card Bundle with Alienware Monitor",
    "WD Red Plus 4TB 5400 RPM NAS Hard Drive",
])
def test_not_parts(title):
    assert recognize(title) is None


# ------------------------------------------------------------------ whole shop runs (no network)

class FakeFetcher:
    """Serves saved pages instead of the internet, and records what was asked."""

    def __init__(self, pages: dict, blocked: tuple = ()):
        self.pages, self.blocked, self.asked, self.requests_made = pages, blocked, [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        for key, html in self.pages.items():
            if url.startswith(key):
                return html
        raise RuntimeError(f"HTTP 404 for {url}")


def cheapest(res, key):
    prices = [it.price for it in res.items if it.model and it.model.key == key and it.in_stock]
    return min(prices) if prices else None


def test_listing_shop_reads_every_part(tmp_path):
    shop = {"method": "listing", "currency": "BDT", "page_param": "page", "max_pages": 3,
            "extra_params": {"limit": 90},
            "categories": {"gpu": "https://www.startech.com.bd/component/graphics-card"}}
    page1 = fixture("startech_listing.html")
    fetcher = FakeFetcher({"https://www.startech.com.bd/component/graphics-card?limit=90&page=2": "<html></html>",
                           "https://www.startech.com.bd/component/graphics-card": page1})
    res = run_shop("startech", shop, fetcher, Store(tmp_path))
    # Zotac at 44,000 is out of stock, so Gigabyte at 46,900 is the cheapest real offer
    assert cheapest(res, "rtx-5060-8gb") == 46900
    assert cheapest(res, "rtx-5060-ti-16gb") == 64500
    assert fetcher.asked[0] == "https://www.startech.com.bd/component/graphics-card?limit=90"  # page 1 has no page=1
    assert "gpu" in res.complete and not res.errors


def test_sitemap_shop_reads_part_pages_only(tmp_path):
    shop = {"method": "sitemap", "currency": "BDT", "sitemap": "https://shop.test/sitemap.xml"}
    pages = {
        "https://shop.test/sitemap.xml": fixture("sitemap_index.xml"),
        "https://shop.test/product-sitemap.xml": fixture("sitemap_products.xml"),
        "https://shop.test/gigabyte-geforce-rtx-5060-windforce-oc-8gb-graphics-card": fixture("ryans_product.html"),
        "https://shop.test/msi-rtx-5060-ventus-2x-oc-8gb": fixture("ryans_product_oos.html"),
    }
    store = Store(tmp_path)
    fetcher = FakeFetcher(pages)
    res = run_shop("ryans", shop, fetcher, store)
    assert cheapest(res, "rtx-5060-8gb") == 49800         # MSI page is cheaper but out of stock
    assert "laptop" not in " ".join(fetcher.asked)        # laptop never fetched
    assert "category-sitemap" not in " ".join(fetcher.asked)
    assert len(store.pages("ryans")) >= 2

    # next day: sitemap comes from the cache, the in-stock page is read again first
    fetcher2 = FakeFetcher(pages)
    run_shop("ryans", shop, fetcher2, store)
    assert not any("sitemap" in u for u in fetcher2.asked)
    assert fetcher2.asked[0].endswith("gigabyte-geforce-rtx-5060-windforce-oc-8gb-graphics-card")


def test_listing_category_ending_in_404_is_complete(tmp_path):
    """A single-page Mac category answers page 2 with 404 (PC House, PCB
    Store): the category is finished, not failed."""
    from pcgraph.http import FetchError

    class NotFoundFetcher(FakeFetcher):
        def get(self, url, check_robots=True):
            if "page=2" in url:
                raise FetchError(f"HTTP 404 for {url}", status=404)
            return super().get(url, check_robots)

    shop = {"method": "listing", "currency": "BDT", "page_param": "page", "max_pages": 5,
            "categories": {"mac": "https://shop.test/apple-laptop"}}
    page = ('<html><body><div class="p-item"><h4><a href="https://shop.test/macbook-air">'
            'Apple MacBook Air 13" M4 16GB/512GB</a></h4>'
            '<p>145,000৳</p><p>In Stock</p></div></body></html>')
    res = run_shop("x", shop, NotFoundFetcher({"https://shop.test/apple-laptop": page}), Store(tmp_path))
    assert res.errors == [] and "mac" in res.complete
    assert cheapest(res, "macbook-air-13-m4-16gb-512gb") == 145000


def test_blocked_and_broken_pages_are_reported_not_fatal(tmp_path):
    shop = {"method": "listing", "currency": "BDT", "max_pages": 2,
            "categories": {"gpu": "https://shop.test/gpu"}}
    res = run_shop("x", shop, FakeFetcher({}, blocked=("shop.test/gpu",)), Store(tmp_path))
    assert not res.items and "gpu" not in res.complete
    res = run_shop("x", shop, FakeFetcher({"https://shop.test/gpu": "<html><p>redesigned</p></html>"}),
                   Store(tmp_path))
    assert "no products found" in res.errors[0]


def test_amazon_search_page():
    got = extract_amazon(fixture("amazon_search.html"), "https://www.amazon.com/s?k=samsung+990+pro+1tb")
    names = {l.name: l for l in got}
    assert any("990 PRO 1TB" in n and n.startswith("Samsung") for n in names)     # brand line + title line
    pro = next(l for l in got if "990 PRO 1TB" in l.name)
    assert pro.price == 259.99 and pro.url == "https://www.amazon.com/dp/B0BHJF2VRN"


def test_amazon_shop_keeps_only_the_searched_model(tmp_path):
    shop = {"method": "search", "currency": "USD", "parser": "amazon",
            "search_url": "https://www.amazon.com/s?k={query}"}
    fetcher = FakeFetcher({"https://www.amazon.com/s": fixture("amazon_search.html")})
    store = Store(tmp_path)
    target = Model("samsung-990-pro-1tb", "Samsung 990 Pro 1TB", "ssd")
    res = run_shop("amazon", shop, fetcher, store, models=[target])
    assert {it.model.key for it in res.items} == {"samsung-990-pro-1tb"}            # not the 9100 Pro, not the T7
    assert fetcher.asked == ["https://www.amazon.com/s?k=Samsung+990+Pro+1TB+SSD"]
    assert "samsung-990-pro-1tb" in store.discovered("amazon")["searched"]


def test_store_pages_roundtrip(tmp_path):
    store = Store(tmp_path)
    store.save_pages("ryans", {"https://a/x": {"t": "X", "p": 1.0, "s": True, "k": "k", "c": "2026-10-15T00:00:00+00:00"}})
    assert store.pages("ryans")["https://a/x"]["k"] == "k"


def test_skyland_real_page_with_save_badge_next_to_image():
    # trimmed copy of the real page (Oct 2026): a "Save: 401৳" badge sits beside the image link
    got = by_url(extract_listings(fixture("skyland_real_listing.html"), "https://www.skyland.com.bd/component/graphics-card"))
    assert got["deepcool-gh-01-a-rgb-graphics-card-holder"].price == 1099
    assert got["msi-gt-710-2gd3h-lp-2gb-ddr3-gaming-graphic-card"].price == 7699
    assert len(got) == 3




def test_search_shop_comes_back_as_a_different_browser_when_refused(tmp_path, monkeypatch):
    import pcgraph.sources as sources
    monkeypatch.setattr(sources.time, "sleep", lambda s: None)

    class Moody(FakeFetcher):
        """Refuses every search until the scraper switches browser type."""
        def __init__(self, pages):
            super().__init__(pages)
            self.identity, self.warmed = 0, 0

        def warm_up(self, url):
            self.warmed += 1

        def new_identity(self):
            self.identity += 1
            return self.identity <= 3

        def get(self, url, check_robots=True):
            if self.identity == 0:
                self.asked.append(url)
                raise RuntimeError(f"HTTP 503 for {url}")
            return super().get(url, check_robots)

    shop = {"method": "search", "currency": "USD", "parser": "amazon", "home": "https://www.amazon.com",
            "search_url": "https://www.amazon.com/s?k={query}"}
    fetcher = Moody({"https://www.amazon.com/s": fixture("amazon_search.html")})
    models = [Model(f"samsung-990-pro-{n}", "Samsung 990 Pro 1TB", "ssd") for n in range(5)]
    res = run_shop("amazon", shop, fetcher, Store(tmp_path), models=models)
    assert fetcher.identity == 1 and fetcher.warmed == 2     # once at the start, once after switching
    assert len(res.searched) == 2                             # searches 4 and 5 went through


def test_amazon_bot_check_page_counts_as_refused(tmp_path, monkeypatch):
    import pcgraph.sources as sources
    monkeypatch.setattr(sources.time, "sleep", lambda s: None)
    shop = {"method": "search", "currency": "USD", "parser": "amazon",
            "search_url": "https://www.amazon.com/s?k={query}"}
    fetcher = FakeFetcher({"https://www.amazon.com/s": fixture("amazon_bot_check.html")})
    models = [Model(f"m{n}", "Samsung 990 Pro 1TB", "ssd") for n in range(10)]
    res = run_shop("amazon", shop, fetcher, Store(tmp_path), models=models)
    assert not res.items and len(fetcher.asked) == 3                 # gives up instead of asking 10 times
    assert "bot-check page" in res.errors[0] and "stopped early" in res.errors[-1]


@pytest.mark.parametrize("title,name", [
    ("Apacer AS2280P4 1TB M.2 PCIe Gen 3 x4 SSD", "Apacer AS2280P4 1TB"),
    ("Apacer AS2280Q4L 1TB M.2 PCIe Gen 4 NVMe 2.0 SSD", "Apacer AS2280Q4L 1TB"),
    ("Netac NV5000-N 1TB M.2 NVMe PCIe Gen4x4 SSD", "Netac NV5000-N 1TB"),
    ("OCPC XTL-200 512GB SATA III SSD", "OCPC XTL-200 512GB"),
    ("Lexar NM800PRO 512GB M.2 2280 PCIe Gen4 NVMe SSD", "Lexar NM800PRO 512GB"),
    ("Samsung 990 EVO Plus 1TB PCIe 4.0 NVMe SSD (MZ-V9S1T0BW)", "Samsung 990 EVO Plus 1TB"),
    ("Kingston NV3 1TB SNV3S/1000G NVMe SSD", "Kingston NV3 1TB"),
    ("WD Black SN850X 1TB WDS100T2X0E NVMe SSD", "WD SN850X 1TB"),
])
def test_ssd_series_names_are_kept_but_order_codes_are_not(title, name):
    m = recognize(title, "ssd")
    assert m is not None and m.name == name


@pytest.mark.parametrize("title,name", [
    ("Samsung 990 EVO Plus 1TB PCIe 4.0 NVMe M.2 SSD", "1TB NVMe SSD (any brand)"),
    ("Kingston A400 480GB 2.5 Inch SATA III SSD", "480GB SATA SSD (any brand)"),
    ("Apacer AS2280P4 1024GB M.2 PCIe Gen3 SSD", "1TB NVMe SSD (any brand)"),
    ("Crucial MX500 2TB M.2 SATA SSD", "2TB SATA SSD (any brand)"),
    ("Verbatim Vi560 S3 1TB M.2 SSD", "1TB SATA SSD (any brand)"),
    ("1TB NVMe", "1TB NVMe SSD (any brand)"),
    ("2048GB NVMe", "2TB NVMe SSD (any brand)"),
])
def test_ssd_groups(title, name):
    from pcgraph.models import ssd_group
    assert ssd_group(title).name == name


def test_ssd_group_skips_portable_and_unknown_type():
    from pcgraph.models import ssd_group
    assert ssd_group("Samsung T7 1TB Portable SSD") is None
    assert ssd_group("1TB SSD") is None


def test_ssd_listing_also_counts_for_its_group():
    from pcgraph.run import with_groups
    from pcgraph.sources import Item
    it = Item("WD Black SN850X 1TB NVMe SSD", "https://x", 15000.0, True, recognize("WD Black SN850X 1TB NVMe SSD", "ssd"))
    keys = {i.model.key for i in with_groups([it])}
    assert keys == {it.model.key, "ssd-any-nvme-1tb"}


def test_refurbished_and_open_box_listings_are_not_counted():
    assert recognize("Refurbished AMD Ryzen 5 7600 - Ryzen 5 7000 Series Zen 4 6-Core 3.8 GHz", "cpu") is None
    assert recognize("Open Box: MSI GeForce RTX 5060 8GB GDDR7 Graphics Card", "gpu") is None
    assert recognize("Samsung 990 PRO 1TB NVMe SSD (Renewed)", "ssd") is None
    assert recognize("Used - Like New Intel CORE I5-9600K 3.7 GHZ SKT1151 9MB CACHE BOX", "cpu") is None
    assert recognize("Used: Intel Core i5-9600K Processor", "cpu") is None
    assert recognize("AMD Ryzen 5 7600 6-Core, 12-Thread Unlocked Desktop Processor", "cpu").key == "ryzen-5-7600"


def test_whole_computers_are_not_counted_as_their_processor():
    assert recognize("Intel NUC 12 Extreme NUC12DCMi9 Barebone System - Core i9-12900", "cpu") is None
    assert recognize("Intel Core i9-12900 Desktop Processor 16 Cores", "cpu").key == "core-i9-12900"


def test_daily_searches_cover_every_category():
    from pcgraph.sources import _daily_share
    models = ([Model(f"gpu-{i}", f"GPU {i}", "gpu", i) for i in range(56)]
              + [Model(f"cpu-{i}", f"CPU {i}", "cpu", i) for i in range(120)]
              + [Model(f"ram-{i}", f"RAM {i}", "ram", i) for i in range(44)]
              + [Model(f"ssd-{i}", f"SSD {i}", "ssd", i) for i in range(341)])
    last = {"gpu-0": "2026-10-17", "cpu-5": "2026-10-01"}
    order = _daily_share(models, last, 150)
    cats = [m.category for m in order]
    assert len(order) == 150 and len({m.key for m in order}) == 150
    assert {c: cats.count(c) for c in ("gpu", "cpu", "ram", "ssd")} == {"gpu": 15, "cpu": 32, "ram": 12, "ssd": 91}
    assert set(cats[:4]) == {"gpu", "cpu", "ram", "ssd"}          # every category early in the run
    assert "gpu-0" not in {m.key for m in order}                   # checked most recently: waits


def test_every_day_categories_are_searched_daily_and_the_rest_rotate():
    from pcgraph.sources import _daily_share
    models = ([Model(f"gpu-{i}", f"GPU {i}", "gpu", i) for i in range(56)]
              + [Model(f"cpu-{i}", f"CPU {i}", "cpu", i) for i in range(120)]
              + [Model(f"mac-{i}", f"Mac {i}", "mac", i) for i in range(30)]
              + [Model(f"ram-{i}", f"RAM {i}", "ram", i) for i in range(44)]
              + [Model(f"ssd-{i}", f"SSD {i}", "ssd", i) for i in range(341)]
              + [Model(f"mb-{i}", f"Board {i}", "mb", i) for i in range(400)])
    last = {"gpu-0": "2026-10-17", "ssd-0": "2026-10-17"}
    order = _daily_share(models, last, 300, every_day={"gpu", "cpu", "mac"})
    cats = [m.category for m in order]
    keys = {m.key for m in order}
    assert len(order) == 300 and len(keys) == 300
    # every graphics card, processor and Mac, even one checked yesterday; the other 94 searches shared out
    assert {c: cats.count(c) for c in ("gpu", "cpu", "mac", "ram", "ssd", "mb")} == {
        "gpu": 56, "cpu": 120, "mac": 30, "ram": 5, "ssd": 41, "mb": 48}
    assert "gpu-0" in keys and "ssd-0" not in keys
    assert set(cats[:6]) == {"gpu", "cpu", "mac", "ram", "ssd", "mb"}   # every category early in the run


def test_other_parts_are_all_searched_within_a_week():
    from pcgraph.sources import _daily_share
    models = ([Model(f"gpu-{i}", f"GPU {i}", "gpu", i) for i in range(56)]
              + [Model(f"ram-{i}", f"RAM {i}", "ram", i) for i in range(44)]
              + [Model(f"ssd-{i}", f"SSD {i}", "ssd", i) for i in range(341)]
              + [Model(f"mb-{i}", f"Board {i}", "mb", i) for i in range(400)])
    order = _daily_share(models, {}, 450, every_day={"gpu"}, others_days=7)
    cats = [m.category for m in order]
    # every graphics card, and a seventh of each other category (rounded up), well under the limit
    assert {c: cats.count(c) for c in ("gpu", "ram", "ssd", "mb")} == {"gpu": 56, "ram": 7, "ssd": 49, "mb": 58}
    # a week of runs reaches every model
    last: dict[str, str] = {}
    for day in range(1, 8):
        for m in _daily_share(models, last, 450, every_day={"gpu"}, others_days=7):
            last[m.key] = f"2026-10-{day:02d}"
    assert len(last) == len(models)
    # the daily limit still caps the run
    assert len(_daily_share(models, {}, 100, every_day={"gpu"}, others_days=7)) == 100


def test_server_run_searches_the_most_sold_models_first(tmp_path):
    # the run on our server reads no Bangladeshi shop, so it goes by each model's latest prices
    from pcgraph.run import popular_first
    shops = {"startech": {"region": "bd"}, "ryans": {"region": "bd"}, "skyland": {"region": "bd"},
             "newegg": {"region": "intl"}}
    store = Store(tmp_path)
    store.save_history("gt-710-2gb", {"days": {"2026-10-17": {"startech": 5000}}})
    store.save_history("rtx-5070-ti-16gb", {"days": {"2026-10-16": {"startech": 179000, "ryans": 198000, "skyland": 169000},
                                                      "2026-10-18": {"newegg": 999.0}}})   # a US-only day is skipped
    models = [Model("arc-a310-4gb", "Arc A310", "gpu"), Model("gt-710-2gb", "GT 710", "gpu"),
              Model("rtx-5070-ti-16gb", "RTX 5070 Ti", "gpu")]
    order = popular_first(models, {}, store, shops)
    assert [m.key for m in order] == ["rtx-5070-ti-16gb", "gt-710-2gb", "arc-a310-4gb"]
    # on GitHub, where today's Bangladeshi shops were read, today's count decides
    today = {"arc-a310-4gb": [("startech", None), ("ryans", None)], "gt-710-2gb": [("startech", None)]}
    assert [m.key for m in popular_first(models, today, store, shops)] == ["arc-a310-4gb", "gt-710-2gb", "rtx-5070-ti-16gb"]


def test_every_listing_is_recorded_and_saved(tmp_path):
    import gzip
    import json as _json
    shop = {"method": "search", "currency": "USD", "parser": "amazon",
            "search_url": "https://www.amazon.com/s?k={query}"}
    fetcher = FakeFetcher({"https://www.amazon.com/s": fixture("amazon_search.html")})
    store = Store(tmp_path)
    target = Model("samsung-990-pro-1tb", "Samsung 990 Pro 1TB", "ssd")
    res = run_shop("amazon", shop, fetcher, store, models=[target])
    assert len(res.seen) > len(res.items)                       # unmatched results are kept in the record
    assert any(r["m"] == "samsung-990-pro-1tb" for r in res.seen)
    assert any(r["m"] != "samsung-990-pro-1tb" for r in res.seen)
    path = store.save_listings("2026-10-17", "amazon", res.seen + res.seen)   # duplicates collapse
    assert path == tmp_path / "listings" / "2026" / "10" / "17" / "amazon.json.gz"
    rows = _json.loads(gzip.decompress(path.read_bytes()))
    assert len(rows) == len({(r["u"], r["c"]) for r in res.seen})
    assert {"c", "t", "p", "s", "u", "m"} <= set(rows[0])
    first = path.read_bytes()
    store.save_listings("2026-10-17", "amazon", res.seen)
    assert path.read_bytes() == first                           # same data -> identical file (no noisy commits)


def test_desktop_processor_wording_is_still_a_cpu():
    assert recognize("AMD Ryzen 5 9600X AM5 Desktop Gaming Processor", "cpu").key == "ryzen-5-9600x"
    assert recognize("AMD Ryzen 7 9700X AM5 Desktop Gaming Processor", "cpu").key == "ryzen-7-9700x"
    assert recognize("Intel Core i5-14400 Desktop Processor", "cpu").key == "core-i5-14400"
    assert recognize("Gaming Desktop PC Ryzen 5 9600X 32GB RAM 1TB SSD", "cpu") is None
    assert recognize("AMD Ryzen 5 9600X Desktop Tower Build", "cpu") is None


def test_benchmark_parsers():
    from pcgraph.benchmarks import build, gpu_chip, passmark_chart, toms_gpu, PASSMARK_CPU, PASSMARK_GPU, TOMS_GPU
    assert gpu_chip("NVIDIA GeForce RTX 4060 Ti 16GB") == gpu_chip("rtx-4060-ti-8gb") == "rtx-4060-ti"
    assert gpu_chip("Radeon RX 9070 XT") == "rx-9070-xt"
    pm = ('<ul class="chartlist"><li><span>AMD Ryzen 5 7600</span><span>(18%)</span>'
          '<span>26,961</span><span>$189.00*</span></li></ul>')
    assert passmark_chart([pm]) == {"AMD Ryzen 5 7600": 26961}
    toms = ("<table><tr><th>Graphics Card</th><th>MSRP</th><th>1080p Ultra</th><th>1440p Ultra</th><th>4K Ultra</th></tr>"
            "<tr><td>GeForce RTX 5060</td><td>299</td><td>43.4% (88.5)</td><td>35.7% (59.8)</td><td>19.7% (21.8)</td></tr></table>")
    assert toms_gpu(toms) == {"rtx-5060": {"fps1080": 88.5, "fps1440": 59.8, "fps4k": 21.8}}
    gpm = '<ul class="chartlist"><li><span>GeForce RTX 5060</span><span>(50%)</span><span>20,610</span></li></ul>'
    catalog = {"rtx-5060-8gb": {"category": "gpu"}, "ryzen-5-7600": {"category": "cpu"}}
    out = build({PASSMARK_CPU[0]: pm, PASSMARK_GPU[0]: gpm, TOMS_GPU: toms}, catalog)
    assert out["gpu"]["rtx-5060-8gb"] == {"passmark": 20610, "fps1080": 88.5, "fps1440": 59.8, "fps4k": 21.8}
    assert out["cpu"]["ryzen-5-7600"] == {"passmark": 26961}


# ------------------------------------------------------------------ motherboards and power supplies

@pytest.mark.parametrize("title,key", [
    ("MSI B550M Pro-VDH Wi-Fi AM4 Micro-ATX Motherboard", "msi-pro-b550m-vdh-wifi"),
    ("MSI PRO B650M-B DDR5 AMD AM5 m-ATX Motherboard", "msi-pro-b650m-b"),
    ("ASUS ROG STRIX B850-F GAMING WIFI7 NEO AMD AM5 ATX Gaming Motherboard", "asus-rog-strix-b850-f-wifi-neo"),
    ("Asus PRIME B850M-F-CSM AMD AM5 mATX Motherboard", "asus-prime-b850m-f"),
    ("GIGABYTE B850M AORUS ELITE WIFI6E ICE AMD AM5 DDR5 Micro ATX Motherboard", "gigabyte-b850m-aorus-elite-wifi-ice"),
    ("Motherboard Gigabyte B860M Aorus Elite WIFI6E ICE Intel-200 Series", "gigabyte-b860m-aorus-elite-wifi-ice"),
    ("Asus TUF GAMING B760M-PLUS WIFI D4 Motherboard", "asus-tuf-b760m-plus-wifi-ddr4"),
    ("Gigabyte A520M K V2 DDR4 M-ATX Motherboard", "gigabyte-a520m-k-v2"),
    ("Asus AMD B650 Micro-ATX motherboard", None),                      # which board?
    ("AMD Ryzen 5 7600X + GIGABYTE B650 AORUS ELITE AX Motherboard", None),
])
def test_motherboards(title, key):
    m = recognize(title, "mb")
    assert (m.key if m else None) == key


@pytest.mark.parametrize("title,key", [
    ("Corsair RMe Series RM1000e 1000W 80+ Gold Fully Modular ATX Power Supply (JP)", "corsair-rm1000e"),
    ("Corsair RM1000e 1000W 80 Plus Gold Fully Modular ATX 3.0 Power Supply (UK)", "corsair-rm1000e"),
    ("Cooler Master MWE 650W BRONZE V2 230V 80 PLUS POWER SUPPLY", "cooler-master-mwe-bronze-v2-650w"),
    ("Cooler Master MWE 650 BRONZE V2 80 PLUS Bronze", "cooler-master-mwe-bronze-v2-650w"),
    ("THERMALTAKE TOUGHPOWER GF1 ARGB 650W GOLD POWER SUPPLY", "thermaltake-toughpower-gf1-argb-gold-650w"),
    ("MSI RTX 5050 Ventus 2X OC 8GB GDDR6 Graphics Card", None),
    ("Crucial 1TB Gen4 NVMe SSD + Cooler Master 550W Bronze PSU Combo Offer", None),
    ("CORSAIR 600W PCIE 5.0 12VHPWR TYPE-4 PSU FLAT RIBBON POWER CABLE", None),
    ("Aigo Q15 mATX Business Office Chassis With Max 400Watt Power Supply", None),
    ("Corsair CX Series CX650 650W 80 PLUS Bronze ATX Power Supply #CP-9020278", "corsair-cx650"),
])
def test_power_supplies(title, key):
    m = recognize(title, "psu")
    assert (m.key if m else None) == key


def test_psu_tiers():
    from pcgraph.tiers import parse_psu_list, rate_psu
    head = "Brand,Lineup / Model,,,Eff.,Form Factor,Tier,Models,Part number,Temp,Warranty,Year\n,,,,\n,,,,\n"
    sheet = head + "\n".join([
        "Corsair,RM-e,,,G,ATX,A,750/850/1000W,,,7,",
        "Corsair,RM-x,2021,,G,ATX,A+,650/750/850W,,,10,",
        ",,Shift,,G,ATX,A+,850/1000/1200W,,,,",
        "Cooler Master,MWE V2,,Bronze,B,ATX,C-,,MPE-ACABW-B,,,",
        ",,,,,ATX,B,,MPE-ACAAB,,,",
        "Cooler Master,Elite,,-,,ATX,E,,,,,",
    ])
    rows = parse_psu_list(sheet)
    assert rate_psu("Corsair RM850e", ["Corsair RM850e ATX 3.1 Gold Fully Modular SMPS"], rows)["tier"] == "A"
    assert rate_psu("Corsair RM750x", ["Corsair RM750x 750W Gold"], rows)["tier"] == "S"    # A + 10 years
    mwe = rate_psu("Cooler Master MWE Bronze V2 650W", ["Cooler Master MWE 650W BRONZE V2 80 Plus"], rows)
    assert mwe["tier"] == "C" and "B to C" in mwe["reason"]                                 # the lower version
    elite = rate_psu("Cooler Master Elite Gold 1000W", ["Cooler Master Elite Gold 1000 80 Plus Gold"], rows)
    assert (elite["tier"], elite["basis"]) == ("B", "estimate")        # not the old Elite line (E)
    assert rate_psu("Gamdias Helios 600W", ["Gamdias HELIOS M1-600B 600W 80 Plus Bronze PSU"], rows)["tier"] == "C"
    assert rate_psu("PC Power Solid 200W", ["PC Power SOLID 200W Non-Modular Power Supply"], rows)["tier"] == "D"


def test_motherboard_tiers():
    from pcgraph.tiers import load_rules, rate_mb
    rules = load_rules()["motherboard"]
    assert rate_mb("ASUS ROG CROSSHAIR X870E HERO", [], rules)["tier"] == "S"
    assert rate_mb("MSI MAG B850 TOMAHAWK WIFI", [], rules)["tier"] == "A"
    assert rate_mb("MSI PRO B650M-B", [], rules)["tier"] == "B"
    assert rate_mb("MSI PRO H610M-S DDR4", [], rules)["tier"] == "C"
    assert rate_mb("Arktek H61M EL", [], rules)["tier"] == "D"
    assert "Core Ultra 7" in rate_mb("Gigabyte B860M AORUS ELITE WIFI", [], rules)["reason"]


# ------------------------------------------------------------------ second-hand market

@pytest.mark.parametrize("title,details,used", [
    ("ASUS Dual GeForce RTX 3060 Ti OC Edition 8GB [pre owned]", "", True),
    ("Corsair CV550 550Watt 80 Plus Bronze", "Key Features ... Condition : pre owned Warranty : 1 Month", True),
    ("Msi Ventus OC Rtx 3060 12GB", "Official Warranty 2 Year Remaining From Startech. Box, paper everything available.", True),
    ("Inno3D RTX 5060 Twin X2 OC 8GB [New]", "Warranty 90 Days Box Available", True),       # "new", shop warranty
    ("Zotac RTX 5060 Ti", "HEALTH REPORT Overall Condition A+ (Excellent)", True),
    ("Inno3D RTX 5060 Twin X2 OC 8GB [New]", "Memory 8GB GDDR7 Warranty 1095 Days Box Available", False),
    ("ASUS Dual GeForce RTX 5070 12GB", "warranty 3 year official", False),
    ("GD900 Thermal paste 1gm", "Can be used for electronic components, CPU, GPU", False),
])
def test_used_evidence(title, details, used):
    from pcgraph.models import used_evidence
    assert (used_evidence(title, details) is not None) == used


def test_used_titles_recognised_only_when_allowed():
    t = "EVGA RTX 3080 FTW3 ULTRA 10GB [Pre-owned]"
    assert recognize(t, "gpu") is None
    assert recognize(t, "gpu", allow_used=True).key == "rtx-3080-10gb"
    from pcgraph.models import guess_category
    assert guess_category("MSI RX 6700 XT Mech 2X 12GB [Pre-owned]") == "gpu"
    assert guess_category("Antec G850 850W 80 Plus Gold Semi Modular Power Supply [pre owned]") == "psu"

def test_guess_category_claims_macs_not_mac_accessories():
    from pcgraph.models import guess_category
    assert guess_category('Apple MacBook Air 13" M4 16GB/512GB SSD') == "mac"
    assert guess_category("Apple Mac mini M4 16GB RAM 256GB SSD") == "mac"
    assert guess_category("Apple iMac 24 M4 16GB/256GB") == "mac"
    # A part or accessory FOR a Mac keeps its own category / none.
    assert guess_category("16GB DDR4 3200MHz RAM for MacBook") == "ram"
    assert guess_category("Tomtoc Sleeve for MacBook 14") is None
    # A used Mac is recognised only as used stock, however it is worded.
    assert recognize("Used Apple MacBook Air 13 M2 8GB/256GB", "mac") is None
    assert recognize("Used Apple MacBook Air 13 M2 8GB/256GB", "mac",
                     allow_used=True).key == "macbook-air-13-m2-8gb-256gb"


def test_whole_feed_shops_recognise_macs(tmp_path):
    """PC Palace (WooCommerce whole feed) and Tech Monster (Saleecom) sell no
    Macs today, but a Mac in either feed must be recognised -- new stock as a
    new Mac, pre-owned stock only as a used Mac -- and a Mac accessory must
    never become one."""
    import json
    mac_title = 'Apple MacBook Air 13" M4 16GB/512GB SSD'
    woo = {"method": "woocommerce", "currency": "BDT", "home": "https://pcpalacebd.com"}
    rows = [
        {"name": mac_title, "categories": [{"name": "Laptop"}], "permalink": "https://pcpalacebd.com/p/mac",
         "is_in_stock": True, "prices": {"price": "145000", "currency_minor_unit": 0}},
        {"name": "Tomtoc Sleeve for MacBook 14", "categories": [{"name": "Accessories"}],
         "permalink": "https://pcpalacebd.com/p/sleeve", "is_in_stock": True,
         "prices": {"price": "1500", "currency_minor_unit": 0}},
    ]
    res = run_shop("pcpalace", woo, FakeFetcher(
        {"https://pcpalacebd.com/wp-json/wc/store/v1/products": json.dumps(rows)}), Store(tmp_path))
    macs = [it for it in res.items if it.model and it.model.category == "mac"]
    assert [(it.model.key, it.price, it.in_stock, it.used) for it in macs] == [
        ("macbook-air-13-m4-16gb-512gb", 145000.0, True, False)]
    assert not any(it.model for it in res.items if "Sleeve" in it.title)

    saleecom = {"method": "saleecom", "currency": "BDT", "home": "https://techmonsterbd.com",
                "saleecom_shop": "testshop", "product_url": "https://techmonsterbd.com/products/{slug}"}
    feed = {"count": 1, "data": [{"name": f"[Pre-owned] {mac_title}", "slug": "macbook-air",
                                  "salePrice": 110000, "quantity": 1, "tags": []}]}
    detail = {"data": {"category": {"name": "Laptop"}, "productCondition": "Pre-owned"}}
    pages = {"https://api-client.saleecom.com/api/product/get-by-slug/": json.dumps(detail),
             "https://api-client.saleecom.com/api/product/get-all-data": json.dumps(feed)}
    res = run_shop("techmonster", saleecom, FakeFetcher(pages), Store(tmp_path / "tm"))
    macs = [it for it in res.items if it.model and it.model.category == "mac"]
    assert [(it.model.key, it.price, it.in_stock, it.used) for it in macs] == [
        ("macbook-air-13-m4-16gb-512gb", 110000.0, True, True)]


def test_sitemap_extra_urls_survive_a_blocked_sitemap(tmp_path):
    """Advice seeds: even when the sitemap itself cannot be read, the seeded
    Mac pages are still read."""
    seed = "https://www.advice.co.th/product/mac/macbook-air/13-6-inch-macbook-air-m5"
    shop = {"method": "sitemap", "currency": "THB", "sitemap": "https://www.advice.co.th/sitemap.xml",
            "sitemap_extra_urls": [seed]}
    page = ("<html><head><title>MacBook Air M5</title></head><body>"
            "<h1>Apple MacBook Air 13-inch M5 16GB/512GB</h1>"
            "<p>Price 44,900 THB</p><p>In Stock</p></body></html>")
    res = run_shop("advice", shop, FakeFetcher({seed: page}), Store(tmp_path))
    assert any("sitemap" in e for e in res.errors)          # sitemap 404 is reported...
    macs = [it for it in res.items if it.model and it.model.category == "mac"]
    assert [it.model.key for it in macs] == ["macbook-air-13-m5-16gb-512gb"]  # ...seed still lands



# ------------------------------------------------------------------ Macs

@pytest.mark.parametrize("title,key", [
    ("MacBook Neo 8/256GB", "macbook-neo-13-a18-pro-8gb-256gb"),
    ('MacBook Air M5 15" 16GB/1TB (10C CPU 10C GPU)', "macbook-air-15-m5-16gb-1tb"),
    ('Macbook Pro 14" M5 Pro Chip 24GB/2TB (18C CPU 20C GPU)', "macbook-pro-14-m5-pro-24gb-2tb"),
    ("MacBook Air M5 Chip 13-inch Processor: Apple M5 chip with 10-core CPU RAM: 16GB Unified Memory, "
     "Storage: 512GB SSD Display: 13.6-inch", "macbook-air-13-m5-16gb-512gb"),
    ("Apple 2025 MacBook Air 13-inch Laptop with M4 chip, 16GB Unified Memory, 256GB SSD Storage",
     "macbook-air-13-m4-16gb-256gb"),
    ("Apple Mac mini M4 Chip 16GB RAM 256GB SSD", "mac-mini-m4-16gb-256gb"),
    ("Apple MacBook Pro 14 M4 Max 36GB/1TB", "macbook-pro-14-m4-max-36gb-1tb"),
    ("APPLE MACBOOK AIR 15-INCH M3 8C10G/512GB/8GB MRYT3ZP/A", "macbook-air-15-m3-8gb-512gb"),  # ALL IT: storage first
    ('MacBook Pro 16" M4 Pro Chip 24/512GB Space Black (Display Unit)', None),   # a shop's demo unit
    ("Laptop Sleeve for MacBook Air 13 M4", None),
    ("MacBook Pro M5 Chip 14-inch", None),                                         # which configuration?
])
def test_macs(title, key):
    m = recognize(title)
    assert (m.key if m else None) == key


def test_mac_warranty():
    from pcgraph.models import mac_warranty
    assert mac_warranty("MacBook Air M4 16/256GB (US Version)") == "unofficial"
    assert mac_warranty("2-Year Warranty* (1-Year Official Warranty – Bangladesh & Global)") == "official"
    assert mac_warranty("MacBook Air M4 13-Inch") is None


def test_mac_edge_cases():
    from pcgraph.models import mac_warranty
    assert recognize("MacBook Air M5 Chip 15-inch (512GB/1TB) RAM: 16GB Unified Memory, Storage: 512GB SSD").key \
        == "macbook-air-15-m5-16gb-512gb"                          # "512GB/1TB" is two storage options
    assert recognize("Apple Mac Mini M6 Chip 16/256GB (12C CPU 12C GPU)").key == "mac-mini-m6-16gb-256gb"
    assert mac_warranty("Apple Mac mini M6 12 Core CPU 12 Core GPU CN 24/512GB") == "unofficial"   # China model


def test_alder_lake_desktop_processor_title():
    title = "Intel 12th Gen Core i5 12400 Tray Desktop Alder Lake Processor"
    assert recognize(title, "cpu").key == "core-i5-12400"
    assert recognize(title + " Desktop PC with 16GB RAM", "cpu") is None


def test_run_crossing_dhaka_midnight_records_each_days_minimum():
    from pcgraph.run import record_shop_days
    from pcgraph.sources import Item
    day, following = "2026-11-01", "2026-11-02"
    days = {following: {"another_shop": 120}}
    items = [Item("A", "", 100, True, observed_at=day + "T23:59:59+06:00"),
             Item("B", "", 90, True, observed_at=following + "T00:00:01+06:00"),
             Item("C", "", 80, True, observed_at=following + "T00:00:01+06:00")]
    record_shop_days(days, day, "techland", items)
    assert days == {day: {"techland": 100}, following: {"another_shop": 120, "techland": 80}}
    record_shop_days(days, day, "listing", [Item("D", "", 110, True)])
    assert days[day]["listing"] == 110


def test_old_cached_price_does_not_create_a_new_history_day():
    from pcgraph.run import record_shop_days
    from pcgraph.sources import Item

    days = {"2026-11-23": {"techland": 18000}}
    item = Item("Test part", "", 17000, True, observed_at="2026-11-23T21:00:00+06:00")
    record_shop_days(days, "2026-11-24", "techland", [item])
    assert days == {"2026-11-23": {"techland": 18000}}
