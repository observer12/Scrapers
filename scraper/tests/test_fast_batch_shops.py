"""Fast-batch shops added 2026-12-16: Dynacore (SG), Anigma (AE), Brightstar (MY).

All three are Shopify shops read through products.json, strictly for the
tracked parts (GPU, CPU, RAM, SSD, motherboard, PSU + Macs). Macs were
added 2026-12-18: none of the three has an Apple collection, so mac reads
the laptop/desktop/mini-PC collections and keeps recognised Macs only
(no Mac was in those collections that day; Brightstar's one MacBook Neo
product page sits in no readable collection). Dynacore and
Anigma have one collection per category; Brightstar has one mixed
"pc-components" collection, read through product_type filters so cases,
coolers, fans and accessories are never taken. Capacity often lives only
in Brightstar's variant names, so each variant model is priced separately.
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
BRIGHTSTAR = "https://brightstarcomp.com"


def _shops() -> dict:
    all_shops = (yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))
                 or {}).get("shops", {})
    return {sid: all_shops[sid] for sid in ("dynacore", "anigma", "brightstar")}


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


def _product(title, handle, product_type, variants):
    return {"title": title, "handle": handle, "product_type": product_type,
            "variants": [{"title": t, "price": p, "available": ok} for t, p, ok in variants]}


def _feed(products):
    return json.dumps({"products": products})


def test_fast_batch_configs_load():
    shops = _shops()
    dynacore, anigma, brightstar = shops["dynacore"], shops["anigma"], shops["brightstar"]
    assert (dynacore["region"], dynacore["currency"], dynacore["engine"]) == ("sg", "SGD", "browser")
    assert (anigma["region"], anigma["currency"]) == ("ae", "AED")
    assert (brightstar["region"], brightstar["currency"]) == ("my", "MYR")
    for shop in shops.values():
        assert shop["method"] == "shopify" and shop["runner"] == "github"
        assert shop["require_stock"] is True
        # Strictly the tracked categories: six parts + Macs.
        assert set(shop["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}
    assert dynacore["categories"]["mac"] == ["laptop", "desktop", "mini-pcs"]
    assert anigma["categories"]["mac"] == ["laptops", "mini-pcs-in-uae"]
    assert brightstar["categories"]["mac"] == ["laptop", "desktop"]
    assert brightstar["categories"]["gpu"] == {
        "handle": "pc-components", "product_types": ["Graphic Card"]}
    assert brightstar["categories"]["ssd"] == {
        "handle": "storage", "product_types": ["Solid State Drive"]}


def test_shopify_category_shape_is_validated(tmp_path):
    (tmp_path / "config").mkdir()
    bad = {"shops": {"badshop": {
        "name": "Bad", "region": "my", "currency": "MYR", "method": "shopify",
        "home": "https://example.com",
        "categories": {"gpu": {"handle": "pc-components", "product_types": []},
                       "case": "cases"}}}}
    (tmp_path / "config" / "shops.yaml").write_text(yaml.safe_dump(bad), encoding="utf-8")
    with pytest.raises(config.ConfigError, match="product_types"):
        config.load(tmp_path)


def test_brightstar_mixed_collection_is_type_filtered_and_fetched_once(tmp_path):
    """Only tracked product_types are taken from pc-components/storage, the
    shared feed is fetched once, and variant capacities price separately."""
    shop = _shops()["brightstar"]
    pc_components = [
        _product("ZOTAC GAMING GeForce RTX 5060 Twin Edge Plus Graphics Card",
                 "zotac-rtx-5060", "Graphic Card", [("Default Title", "1599.00", True)]),
        _product("Apacer DDR4 3200Mhz Desktop Memory", "apacer-ddr4", "Memory",
                 [("8GB", "279.00", True), ("16GB", "499.00", True), ("32GB", "1329.00", False)]),
        # Not tracked parts: must never be read, whatever the title says.
        _product("NZXT H7 Flow RGB Mid-Tower ATX PC Chassis", "nzxt-h7",
                 "Desktop Chassis", [("Matte Black", "499.00", True)]),
        _product("NZXT Kraken Core 240 RGB AIO CPU Cooler", "nzxt-kraken",
                 "CPU Cooler", [("Default Title", "379.00", True)]),
    ]
    storage = [
        _product("Samsung 9100 PRO NVMe M.2 Solid State Drive [1TB/2TB/4TB]",
                 "samsung-9100-pro", "Solid State Drive",
                 [("1TB", "1399.00", True), ("2TB", "2899.00", True)]),
        _product("Kingston XS1000 external solid state drive (SSD) - 1TB",
                 "kingston-xs1000", "Solid State Drive", [("Default Title", "399.00", True)]),
        _product("SanDisk Ultra Fit USB 3.2 Flash Drive - 128GB", "sandisk-ultra-fit",
                 "Flash Drive", [("Default Title", "60.00", True)]),
    ]
    pages = {
        f"{BRIGHTSTAR}/collections/pc-components/products.json?limit=250&page=1":
            _feed(pc_components),
        f"{BRIGHTSTAR}/collections/storage/products.json?limit=250&page=1": _feed(storage),
        f"{BRIGHTSTAR}/collections/laptop/products.json?limit=250&page=1": _feed([]),
        f"{BRIGHTSTAR}/collections/desktop/products.json?limit=250&page=1": _feed([]),
    }
    fetcher = DictFetcher(pages)
    res = run_shop("brightstar", shop, fetcher, Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}
    # Five categories share pc-components, but it is fetched only once.
    assert fetcher.asked.count(
        f"{BRIGHTSTAR}/collections/pc-components/products.json?limit=250&page=1") == 1
    assert len(fetcher.asked) == 4

    by_model = {it.model.key: it for it in res.items if it.model}
    assert by_model["rtx-5060-8gb"].price == 1599.00
    # Capacity lives in the variant name: each size is its own model/price.
    assert by_model["ddr4-8gb-3200"].price == 279.00
    assert by_model["ddr4-16gb-3200"].price == 499.00
    assert by_model["ddr4-32gb-3200"].price == 1329.00
    assert by_model["ddr4-32gb-3200"].in_stock is False
    assert by_model["samsung-9100-pro-1tb"].price == 1399.00
    assert by_model["samsung-9100-pro-2tb"].price == 2899.00
    titles = [it.title for it in res.items]
    assert not any("Chassis" in t or "Cooler" in t or "Flash Drive" in t for t in titles)
    # The external SSD is read (right type) but never recognised as a part.
    assert all(it.model is None for it in res.items if "external" in it.title.lower())


def test_bundle_and_portable_products_are_never_recognised(tmp_path):
    """Live 2026-12-16 shapes: Anigma's GPU bundle and Dynacore's
    motherboard+CPU bundle / portable SSD must yield no model."""
    shop = _shops()["anigma"]
    base = shop["home"].rstrip("/")
    handles = [h for entry in shop["categories"].values()
               for h in (entry if isinstance(entry, list) else [entry])]
    pages = {f"{base}/collections/{handle}/products.json?limit=250&page=1": _feed([])
             for handle in handles}
    pages[f"{base}/collections/gpu/products.json?limit=250&page=1"] = _feed([
        _product("ASUS 20 EDITION BUNDLE - ASTRAL-RTX5090, CROSSHAIR X870E, ROG GR20",
                 "asus-20-edition-bundle", "GPU", [("Default Title", "66389.00", True)]),
        _product("GIGABYTE GeForce RTX 5060 Ti EAGLE MAX OC 8GB GDDR7 Graphics Card",
                 "gigabyte-rtx-5060-ti", "GPU", [("Default Title", "2719.00", True)]),
    ])
    pages[f"{base}/collections/solid-state-drive/products.json?limit=250&page=1"] = _feed([
        _product("SanDisk Extreme Portable SSD SDSSDE61 USB 3.2 Gen 2 1TB Black",
                 "sandisk-portable", "Solid State Drive", [("Default Title", "499.00", True)]),
    ])
    res = run_shop("anigma", shop, DictFetcher(pages), Store(tmp_path))
    assert res.errors == []
    recognised = {it.model.key: it for it in res.items if it.model}
    assert set(recognised) == {"rtx-5060-ti-8gb"}
    assert recognised["rtx-5060-ti-8gb"].price == 2719.00


def test_mac_reads_laptop_desktop_feeds_and_keeps_only_macs(tmp_path):
    """Macs span several collections: only recognised Macs are recorded,
    other laptops and Mac accessories in the same feeds never are, and a
    product filed under two collections counts once."""
    shop = _shops()["brightstar"]
    macbook = _product(
        "Apple 13-inch MacBook Neo Productivity Laptop - 8GB + 256GB [MHFA4ZP]",
        "macbook-neo", "Productivity Laptop", [("Silver", "2999.00", True)])
    pages = {
        f"{BRIGHTSTAR}/collections/pc-components/products.json?limit=250&page=1": _feed([]),
        f"{BRIGHTSTAR}/collections/storage/products.json?limit=250&page=1": _feed([]),
        f"{BRIGHTSTAR}/collections/laptop/products.json?limit=250&page=1": _feed([
            macbook,
            _product("MSI Modern 14 Productivity Laptop [F13MG-881MYNN]",
                     "msi-modern-14", "Productivity Laptop",
                     [("Default Title", "2499.00", True)]),
            _product('Tomtoc Defender A13 Laptop Sleeve for 16" Macbook [A13F3D1]',
                     "tomtoc-sleeve", "Laptop Sleeve",
                     [("Default Title", "129.00", True)]),
        ]),
        # Same MacBook also filed under desktop: still one item.
        f"{BRIGHTSTAR}/collections/desktop/products.json?limit=250&page=1":
            _feed([macbook]),
    }
    res = run_shop("brightstar", shop, DictFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert "mac" in res.complete
    macs = [it for it in res.items if it.model and it.model.category == "mac"]
    assert [it.model.key for it in macs] == ["macbook-neo-13-a18-pro-8gb-256gb"]
    assert macs[0].price == 2999.00 and macs[0].in_stock is True
    assert not any("MSI Modern" in it.title or "Sleeve" in it.title
                   for it in res.items)
