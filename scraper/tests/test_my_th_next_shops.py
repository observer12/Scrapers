"""Tests for the MY/TH next shops (2026-12-17): Dotatech (MY, Shopify),
Compute And More (TH, listing) and IT City (TH, sitemap).

Scope is the six component categories (GPU, CPU, RAM, SSD, motherboard,
PSU) plus Macs/MacBooks where a shop sells them — none of these three
does, verified live 2026-12-17 (see config/shops.yaml notes). C-Zone and
NB Plaza (MY) answered 403 / closed connections from the VM in both
engines and are not configured; Mercular (TH) has no graphics-card
category and stays a substitute only.
"""

import json
from pathlib import Path

import pytest

from pcgraph import config
from pcgraph.http import FetchError
from pcgraph.models import recognize, slug_might_be_part
from pcgraph.parse import extract_product_page
from pcgraph.regional_thailand import extract_itcity_product_page
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIX = Path(__file__).parent / "fixtures" / "regional"


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeFetcher:
    def __init__(self, pages=None, error_urls=None):
        self.pages, self.error_urls = pages or {}, error_urls or {}
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if url in self.error_urls:
            raise FetchError(f"HTTP {self.error_urls[url]} for {url}",
                             self.error_urls[url])
        self.requests_made += 1
        for key, html in self.pages.items():
            if url.startswith(key):
                return html
        raise FetchError(f"HTTP 404 for {url}", 404)


# ------------------------------------------------------------------ config

def test_new_shops_config():
    _, shops = config.load()
    dotatech = shops["dotatech"]
    assert (dotatech["region"], dotatech["currency"], dotatech["method"],
            dotatech["runner"]) == ("my", "MYR", "shopify", "github")
    # Only the six tracked categories; no Mac collection (none sold).
    assert set(dotatech["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert isinstance(dotatech["categories"]["gpu"], list)
    assert "amd-graphic-card" in dotatech["categories"]["gpu"]
    assert dotatech["categories"]["cpu"] == ["amd-cpu", "intel-cpu"]
    assert dotatech["categories"]["ssd"] == ["ssd-nvme", "ssd-sata"]

    compute = shops["computeandmore"]
    assert (compute["region"], compute["currency"], compute["method"],
            compute["runner"]) == ("th", "THB", "listing", "github")
    assert set(compute["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert all("/categories/components-diy/" in url
               for url in compute["categories"].values())
    # Read under an identified tracker identity: the site serves a JS
    # shell to a browser identity and full pages to this one.
    assert compute["user_agent"].startswith("pc-graph-tracker/")

    itcity = shops["itcity"]
    assert (itcity["region"], itcity["currency"], itcity["method"],
            itcity["runner"]) == ("th", "THB", "sitemap", "github")
    assert itcity["sitemap"] == "https://www.itcity.in.th/sitemap.xml"
    assert itcity["product_parser"] == "itcity"
    assert itcity["require_stock"] is True


def test_shopify_config_rejects_empty_collection_list(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "shops.yaml").write_text(
        "shops:\n  bad:\n    region: my\n    currency: MYR\n"
        "    home: https://example.com\n    method: shopify\n"
        "    categories: {gpu: []}\n", encoding="utf-8")
    with pytest.raises(config.ConfigError):
        config.load(tmp_path)


# ------------------------------------------------------- Dotatech (Shopify)

def _feed(*products):
    return json.dumps({"products": list(products)})


def _product(handle, title, price, available=True):
    return {"handle": handle, "title": title, "product_type": "GPU",
            "variants": [{"title": "Default Title", "price": price,
                          "available": available}]}


def test_shopify_category_reads_every_listed_collection_once(tmp_path):
    """A category split across collections (Dotatech GPU series): every
    collection is read, a product in two of them is recorded once, and
    the category is complete only when every collection was read."""
    shop = {"home": "https://www.dotatech.com.my", "method": "shopify",
            "max_pages": 2,
            "categories": {"gpu": ["amd-graphic-card", "radeon-rx-9070-xt"]}}
    card = _product("rx9070xt", "Sapphire Radeon RX 9070 XT 16GB", "7699.00")
    other = _product("rx9060xt", "Sapphire Radeon RX 9060 XT 16GB", "1899.00")
    fetcher = FakeFetcher({
        "https://www.dotatech.com.my/collections/amd-graphic-card/products.json":
            _feed(card, other),
        "https://www.dotatech.com.my/collections/radeon-rx-9070-xt/products.json":
            _feed(card),
    })
    res = run_shop("dotatech", shop, fetcher, Store(tmp_path))
    assert res.errors == []
    assert sorted(i.title for i in res.items) == [
        "Sapphire Radeon RX 9060 XT 16GB", "Sapphire Radeon RX 9070 XT 16GB"]
    assert all(i.in_stock and i.model and i.model.category == "gpu"
               for i in res.items)
    assert res.complete == {"gpu"}


def test_shopify_category_not_complete_when_a_collection_fails(tmp_path):
    shop = {"home": "https://www.dotatech.com.my", "method": "shopify",
            "max_pages": 1, "categories": {"gpu": ["amd-graphic-card", "gone"]}}
    fetcher = FakeFetcher({
        "https://www.dotatech.com.my/collections/amd-graphic-card/products.json":
            _feed(_product("rx9070xt", "Sapphire Radeon RX 9070 XT 16GB", "7699.00")),
    })
    res = run_shop("dotatech", shop, fetcher, Store(tmp_path))
    assert len(res.items) == 1
    assert res.complete == set()
    assert any("gone" in e for e in res.errors)


# ------------------------------------------------- Compute And More (listing)

LISTING = """<html><body>
<a href="/products/asus-dual-geforce-rtx-5060-oc-8gb-gddr7">
<span>ASUS DUAL GEFORCE RTX 5060 OC 8GB GDDR7</span><span>฿18,390</span></a>
</body></html>"""


def test_listing_404_past_last_page_is_the_end_not_an_error(tmp_path):
    """Compute And More answers 404 past the last category page; the
    category was still read in full."""
    base = "https://computeandmore.com/categories/components-diy/graphic-card"
    shop = {"home": "https://computeandmore.com/", "method": "listing",
            "currency": "THB", "page_param": "page", "max_pages": 13,
            "require_stock": True, "categories": {"gpu": base}}
    fetcher = FakeFetcher({base: LISTING},
                          error_urls={base + "?page=2": 404})
    # Page 1 is served for the bare URL only; ?page=2 must 404, so serve
    # by exact match through error_urls (checked first).
    res = run_shop("computeandmore", shop, fetcher, Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu"}
    assert len(res.items) == 1
    assert res.items[0].price == 18390.0
    assert res.items[0].model.key == "rtx-5060-8gb"


# ------------------------------------------------------------ IT City (TH)

def test_itcity_page_reads_website_price_not_the_saving():
    page = extract_itcity_product_page(fixture("itcity_product_valid.html"))
    assert page is not None
    assert page.price == 16900.0
    assert page.in_stock is True
    assert page.note == "online-only"
    # On the live page the generic reader records the ฿1,090 saving —
    # that is why this shop needs its own reader. It never reads the
    # website price from this price block.
    generic = extract_product_page(fixture("itcity_product_valid.html"),
                                   currency_hint="THB")
    assert generic.price != 16900.0


def test_itcity_out_of_stock_page_is_not_in_stock():
    page = extract_itcity_product_page(fixture("itcity_product_oos.html"))
    assert page is not None
    assert page.price == 5990.0
    assert page.in_stock is False


def test_itcity_comset_whole_pc_is_never_a_part():
    """IT City whole PCs ("Comset", เซทคอมประกอบ) name the CPU and no
    GPU; live dry run 2026-12-17 recognised one as a Core i5-14400 at
    the whole machine's ฿17,290. They are refused at discovery and at
    recognition, in every category."""
    title = "เซทคอมประกอบ (Comset) INTEL CORE i5-14400 / 16GB / D4 / 500GB / 550W"
    assert recognize(title) is None
    assert recognize(title, "cpu") is None
    assert recognize("Comset AMD RYZEN 5 5600 16GB DDR4 500GB", "ram") is None
    assert slug_might_be_part("(Comset)-INTEL-CORE-i5-14400-16GB-D4-500GB-550W") is False
    # A bare CPU with the same words minus the set marker still reads.
    assert recognize("INTEL CORE i5-14400 LGA1700 CPU", "cpu") is not None


def test_itcity_page_without_website_price_label_yields_no_item():
    html = ("<html><head><title>RTX 5060</title></head><body>"
            "<h1>RTX 5060</h1><div>฿ 16,900</div></body></html>")
    assert extract_itcity_product_page(html) is None
