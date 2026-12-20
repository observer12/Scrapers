"""Mac-only Shopify Apple resellers added 2026-12-20.

Machines + Switch (MY), iStudio + Switch (SG), Imagine (IN). Scope is
exactly GPU, CPU, RAM, SSD, motherboard, PSU + Macs including MacBooks;
these five sell only Macs, so they fill the Mac column and never count
toward the four-shops goal for the six component categories.

One shared collector (run_shopify): the "all" catalog feed filtered at
discovery to product_type Mac, conditional prices refused (EMI/monthly,
cashback-effective, student/education, member, rebate, deposit), priced
in-stock variants only, and a cached one-time product-page read for the
selected Memory when the title hides the RAM (the same title is sold at
two prices for two RAM sizes at every one of these shops).
"""

import json
from pathlib import Path

import pytest
import yaml

from pcgraph import config
from pcgraph.http import FetchError
from pcgraph.sources import run_shop
from pcgraph.store import Store

ROOT = Path(__file__).resolve().parents[2]
SHOP_IDS = ("machines", "switchmy", "istudiosg", "switchsg", "imagine")


def _shops() -> dict:
    all_shops = (yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))
                 or {}).get("shops", {})
    return {sid: all_shops[sid] for sid in SHOP_IDS}


class DictFetcher:
    def __init__(self, pages):
        self.pages = pages
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        self.requests_made += 1
        if url in self.pages:
            return self.pages[url]
        raise FetchError(f"HTTP 404 for {url}", 404)


def _product(title, handle, product_type, variants, tags=None):
    return {"title": title, "handle": handle, "product_type": product_type,
            "tags": tags or [],
            "variants": [{"title": t, "price": p, "available": ok,
                          "option1": t, "option2": None, "option3": None}
                         for t, p, ok in variants]}


def _feed(products):
    return json.dumps({"products": products})


def test_mac_shopify_configs_load():
    shops = _shops()
    assert (shops["machines"]["region"], shops["machines"]["currency"]) == ("my", "MYR")
    assert (shops["switchmy"]["region"], shops["switchmy"]["currency"]) == ("my", "MYR")
    assert (shops["istudiosg"]["region"], shops["istudiosg"]["currency"]) == ("sg", "SGD")
    assert (shops["switchsg"]["region"], shops["switchsg"]["currency"]) == ("sg", "SGD")
    assert (shops["imagine"]["region"], shops["imagine"]["currency"]) == ("in", "INR")
    for shop in shops.values():
        assert shop["method"] == "shopify" and shop["runner"] == "github"
        # Plain requests get HTTP 403 at all five (verified 2026-12-20).
        assert shop["engine"] == "browser"
        assert shop["require_stock"] is True
        # Macs only: no component category is ever read at these shops.
        assert shop["categories"] == {"mac": {"handle": "all", "product_types": ["Mac"]}}
        assert shop["detail_categories"] == ["mac"]
        assert 0 < shop["max_detail_pages"] <= 40
    # Imagine rate-limits (HTTP 429 seen); it is read more gently.
    assert shops["imagine"]["delay_seconds"] >= 3
    # The whole config still validates.
    config.load(ROOT)


def test_shopify_list_category_shape_is_validated(tmp_path):
    (tmp_path / "config").mkdir()
    bad = {"shops": {"badshop": {
        "name": "Bad", "region": "my", "currency": "MYR", "method": "shopify",
        "home": "https://example.com",
        "categories": {"mac": [{"handle": "all", "product_types": []}]},
        "detail_categories": ["case"]}}}
    (tmp_path / "config" / "shops.yaml").write_text(yaml.safe_dump(bad), encoding="utf-8")
    with pytest.raises(config.ConfigError, match="product_types"):
        config.load(tmp_path)


def _machines_feed():
    return [
        # Real Mac, RAM in the title: recognised from the feed alone.
        _product("13-inch MacBook Air: Apple M5 chip with 10-core CPU and 8-core GPU, "
                 "16GB, 512GB SSD - Sky Blue",
                 "air-m5-16-512", "Mac", [("Default Title", "5499.00", True)]),
        # Real Mac, RAM only on the product page (detail read + cache).
        _product("14-inch MacBook Pro: Apple M5 Pro chip with 15-core CPU and "
                 "16-core GPU, 1TB SSD - Space Black",
                 "pro-m5pro-1tb", "Mac", [("Default Title", "10499.00", True)]),
        # Out of stock: recorded, never priced as in stock, no detail read.
        _product("Mac Studio: Apple M5 Max chip with 18-core CPU and 32-core GPU, 512GB SSD",
                 "studio-m5max", "Mac", [("Default Title", "8999.00", False)]),
        # Not Macs / not computers: filtered at discovery, whatever the title.
        _product("iPhone 17 Pro 256GB - Cosmic Orange", "iphone-17-pro", "iPhone",
                 [("Default Title", "5499.00", True)]),
        _product("AppleCare+ for 13-inch MacBook Air (M5) (3 year plan)",
                 "applecare-air-m5", "AppleCare", [("Default Title", "899.00", True)]),
        _product("GRIPP MacBook Air Hardshell Case 13.6 (M2 2022)", "air-case", "Cases",
                 [("Default Title", "199.00", True)]),
        # A case that somehow carries the Mac type is still refused.
        _product("Tucano Sleeve for MacBook Pro 14-inch", "pro-sleeve", "Mac",
                 [("Default Title", "249.00", True)]),
        # Conditional prices: never the shelf price.
        _product("13-inch MacBook Air M5 16GB 512GB - Student Education Price",
                 "air-student", "Mac", [("Default Title", "4949.00", True)]),
        _product("13-inch MacBook Air M5 16GB 512GB after cashback",
                 "air-cashback", "Mac", [("Default Title", "4999.00", True)]),
        _product("15-inch MacBook Air M5 16GB 512GB", "air-emi", "Mac",
                 [("EMI 24 months", "262.00", True), ("Default Title", "6299.00", True)]),
        # Bundled extras in real titles are features, not accessories:
        # Neo names its Magic Keyboard, Imagine Airs name the adapter.
        _product("13-inch MacBook Neo: Apple A18 Pro chip with 6-core CPU and "
                 "5-core GPU, Magic Keyboard, 256GB SSD - Citrus",
                 "neo-256", "Mac", [("Default Title", "2899.00", True)]),
        _product("13-inch MacBook Air: Apple M5 chip with 10 core CPU and "
                 "8 core GPU, 16GB, 512GB SSD -Sky Blue -70W Adapter",
                 "air-adapter", "Mac", [("Default Title", "5499.00", True)]),
        # A monthly figure with no trap words is caught by the price floor.
        _product("Mac mini: Apple M4 chip with 10-core CPU and 10-core GPU, 16GB, 256GB SSD",
                 "mini-monthly", "Mac", [("Default Title", "149.00", True)]),
    ]


def test_mac_discovery_filter_traps_and_detail_cache(tmp_path):
    shop = _shops()["machines"]
    base = shop["home"].rstrip("/")
    detail_url = f"{base}/products/pro-m5pro-1tb"
    pages = {
        f"{base}/collections/all/products.json?limit=250&page=1": _feed(_machines_feed()),
        f"{base}/products/neo-256": "<p>Memory 8GB Capacity 256GB</p>",
        detail_url: ('<fieldset><legend>Memory</legend>'
                     '<input type="radio" name="Memory" value="24GB" checked />'
                     '<input type="radio" name="Memory" value="48GB" /></fieldset>'
                     '<p>Storage: 1TB</p>'),
    }
    fetcher = DictFetcher(pages)
    store = Store(tmp_path)
    res = run_shop("machines", shop, fetcher, store)
    assert res.errors == []
    assert res.complete == {"mac"}

    by_url = {it.url.rsplit("/", 1)[-1]: it for it in res.items}
    # Only Mac computers were read; iPhone/AppleCare/case/sleeve/student/
    # cashback/monthly-only never became items.
    assert set(by_url) == {"air-m5-16-512", "pro-m5pro-1tb", "studio-m5max",
                           "air-emi", "neo-256", "air-adapter"}
    assert by_url["neo-256"].model.key == "macbook-neo-13-a18-pro-8gb-256gb"
    assert by_url["air-adapter"].model.key == "macbook-air-13-m5-16gb-512gb"
    assert by_url["air-m5-16-512"].model.key == "macbook-air-13-m5-16gb-512gb"
    assert by_url["air-m5-16-512"].price == 5499.00
    assert by_url["air-m5-16-512"].in_stock is True
    # RAM came from the checked Memory radio, not the option list.
    assert by_url["pro-m5pro-1tb"].model.key == "macbook-pro-14-m5-pro-24gb-1tb"
    assert by_url["pro-m5pro-1tb"].price == 10499.00
    assert "24GB RAM" in by_url["pro-m5pro-1tb"].title
    # Out of stock stays out of stock and cost no detail read.
    assert by_url["studio-m5max"].in_stock is False
    assert fetcher.asked.count(detail_url) == 1
    assert not any("studio-m5max" in url for url in fetcher.asked if "/products/" in url)
    # The EMI variant was refused; the shelf-price variant priced the Mac.
    assert by_url["air-emi"].price == 6299.00
    assert by_url["air-emi"].model.key == "macbook-air-15-m5-16gb-512gb"

    # Second run: the configuration is cached, the page is not read again.
    fetcher2 = DictFetcher(pages)
    res2 = run_shop("machines", shop, fetcher2, store)
    assert detail_url not in fetcher2.asked
    again = {it.url.rsplit("/", 1)[-1]: it for it in res2.items}
    assert again["pro-m5pro-1tb"].model.key == "macbook-pro-14-m5-pro-24gb-1tb"


def test_mac_detail_budget_caps_first_run(tmp_path):
    shop = dict(_shops()["imagine"], max_detail_pages=1)
    base = shop["home"].rstrip("/")
    macs = [
        _product(f"13-inch MacBook Air: Apple M5 chip with 10-core CPU and "
                 f"8-core GPU, 512GB SSD - Colour {n}",
                 f"air-{n}", "Mac", [("Default Title", "139900.00", True)])
        for n in range(3)
    ]
    pages = {f"{base}/collections/all/products.json?limit=250&page=1": _feed(macs)}
    for n in range(3):
        pages[f"{base}/products/air-{n}"] = "<p>Memory: 16GB Storage: 512GB</p>"
    fetcher = DictFetcher(pages)
    res = run_shop("imagine", shop, fetcher, Store(tmp_path))
    recognised = [it for it in res.items if it.model]
    # One detail read this run; the other two Macs wait for the next runs
    # instead of reading every Mac page at once.
    assert len(recognised) == 1
    assert recognised[0].model.key == "macbook-air-13-m5-16gb-512gb"
    assert sum("/products/air-" in url for url in fetcher.asked) == 1
    assert len(res.items) == 3


def test_mac_list_handles_dedupe_and_truncation_is_incomplete(tmp_path):
    shop = dict(_shops()["switchsg"], max_pages=1, detail_categories=[],
                categories={"mac": ["mac", "macbook-air"]})
    base = shop["home"].rstrip("/")
    neo = _product("13-inch MacBook Neo: Apple A18 Pro chip with 6-core CPU and "
                   "5-core GPU, 8GB, 256GB SSD - Citrus",
                   "neo-256", "Mac", [("Default Title", "999.00", True)])
    pages = {
        f"{base}/collections/mac/products.json?limit=250&page=1": _feed([neo] * 250),
        f"{base}/collections/macbook-air/products.json?limit=250&page=1": _feed([neo]),
    }
    res = run_shop("switchsg", shop, DictFetcher(pages), Store(tmp_path))
    # The same product in two collections (and repeated in one feed) is one
    # item; a feed cut off at max_pages is not a complete category.
    assert len(res.items) == 1
    assert res.items[0].model.key == "macbook-neo-13-a18-pro-8gb-256gb"
    assert res.items[0].price == 999.00 and res.items[0].in_stock is True
    assert res.complete == set()


def test_blocked_shops_are_home_only():
    all_shops = (yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))
                 or {}).get("shops", {})
    for sid in ("skyland", "advice", "gearup"):
        assert all_shops[sid]["runner"] == "home", sid
        assert all_shops[sid]["engine"] == "browser", sid


def test_mac_ram_cache_negative_and_expiry(tmp_path):
    shop = dict(_shops()["machines"], max_detail_pages=1)
    base = shop["home"].rstrip("/")
    mac = _product("13-inch MacBook Air: Apple M5 chip with 10-core CPU and "
                   "8-core GPU, 512GB SSD - Sky Blue",
                   "air-noram", "Mac", [("Default Title", "5499.00", True)])
    pages = {f"{base}/collections/all/products.json?limit=250&page=1": _feed([mac]),
             f"{base}/products/air-noram": "<p>No memory named</p>"}
    store = Store(tmp_path)
    fetcher = DictFetcher(pages)
    res = run_shop("machines", shop, fetcher, store)
    assert res.items[0].model is None
    # Negative result cached: second run spends no detail read on it.
    fetcher2 = DictFetcher(pages)
    run_shop("machines", shop, fetcher2, store)
    assert f"{base}/products/air-noram" not in fetcher2.asked
    # Expired cache is re-read and can then recognise the Mac.
    cache = store.discovered("machines")
    for entry in cache["shopify_mac_configs"].values():
        entry["checked"] = "2026-01-01T00:00:00+00:00"
    store.save_discovered("machines", cache)
    pages[f"{base}/products/air-noram"] = "<p>Memory: 16GB Storage: 512GB</p>"
    fetcher3 = DictFetcher(pages)
    res3 = run_shop("machines", shop, fetcher3, store)
    assert f"{base}/products/air-noram" in fetcher3.asked
    assert res3.items[0].model.key == "macbook-air-13-m5-16gb-512gb"
