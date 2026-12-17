"""Next SG + UAE shops added 2026-12-17: TechDeals (SG) + PCDubai (AE).

Singapore needed a fourth shop after Global Cybermind failed with a
Cloudflare 403, and the UAE needed a fourth GitHub-runner shop while
Microless/Gear-up stay home-runner. Both candidates were probed from the
VM on 2026-12-17 (robots, feed, product spot check) and dry-run on the
saved feeds: TechDeals recognised 253 in-stock priced listings across
GPU/CPU/RAM/SSD/motherboard/PSU (MacBooks are listed in its laptop
collection, none available that day); PCDubai recognised 448 across the
six categories (it sells no Macs). Scope is strictly GPU, CPU, RAM, SSD,
motherboard, PSU + Macs/MacBooks.

TechDeals also pinned two Shopify variant shapes the reader mishandled:
tray CPUs (one product per socket, a variant per processor) and size
lists written with "|" ("650w | 750w | 850w").
"""

import json
from pathlib import Path

import yaml

from pcgraph.sources import run_shop
from pcgraph.store import Store

ROOT = Path(__file__).resolve().parents[2]


def _shops() -> dict:
    all_shops = (yaml.safe_load((ROOT / "config" / "shops.yaml").read_text(encoding="utf-8"))
                 or {}).get("shops", {})
    return {sid: all_shops[sid] for sid in ("techdeals", "pcdubai")}


class DictFetcher:
    def __init__(self, pages):
        self.pages = pages
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        self.requests_made += 1
        if url in self.pages:
            return self.pages[url]
        raise AssertionError(f"unexpected fetch: {url}")


def _product(title, handle, variants):
    return {"title": title, "handle": handle,
            "variants": [{"title": t, "price": p, "available": ok} for t, p, ok in variants]}


def _feed(products):
    return json.dumps({"products": products})


def test_next_shop_configs():
    techdeals, pcdubai = _shops()["techdeals"], _shops()["pcdubai"]
    assert (techdeals["method"], techdeals["region"], techdeals["currency"],
            techdeals["runner"]) == ("shopify", "sg", "SGD", "github")
    assert techdeals["home"] == "https://www.techdeals.com.sg"
    assert techdeals["categories"] == {
        "gpu": "graphics-card-1", "cpu": "cpu", "ram": "ram",
        "ssd": "ram-memory", "mb": "motherboard", "psu": "power-supply",
        "mac": "laptop"}
    assert techdeals["require_stock"] is True

    assert (pcdubai["method"], pcdubai["region"], pcdubai["currency"],
            pcdubai["runner"]) == ("woocommerce", "ae", "AED", "github")
    assert pcdubai["home"] == "https://pcdubai.com"
    # Strict scope: only the six tracked categories are ever requested;
    # PCDubai sells no Macs, so there is no mac category.
    assert pcdubai["woocommerce_categories"] == {
        "gpu": 2767, "cpu": 2758, "ram": 2760, "ssd": 2766, "mb": 2757, "psu": 2774}
    assert pcdubai["require_stock"] is True


def test_techdeals_tray_cpu_and_pipe_size_list_variants(tmp_path):
    """Live 2026-12-17 shapes: tray-CPU variants are different processors
    priced separately (bare Ryzen numbers included), a "|" watt list must
    not price the 650W variant as the 850W model, and only recognised Mac
    models are taken from the laptop collection."""
    shop = _shops()["techdeals"]
    base = shop["home"].rstrip("/")
    pages = {f"{base}/collections/{handle}/products.json?limit=250&page=1": _feed([])
             for handle in shop["categories"].values()}
    pages[f"{base}/collections/cpu/products.json?limit=250&page=1"] = _feed([
        _product("AMD Ryzen AM5 Socket Tray CPU(No Box) Desktop Processor, "
                 "3-years Warranty. ( Without Cpu Cooler)", "ryzen-am5-tray", [
                     ("7500F Tray CPU", "201.00", True),
                     ("7800X3D Tray CPU", "465.00", True),
                     ("7950X3D Tray CPU", "845.00", False),
                     ("9950X Tray CPU", "665.00", True)]),
        _product("Intel Core Ultra LGA1851 Socket Tray CPU(No Box) Desktop "
                 "Processor, 3-years Warranty. ( Without Cpu Cooler)",
                 "core-ultra-tray", [
                     ("Ultra 5 225F Tray CPU", "237.00", True),
                     ("Ultra 7 265K Tray CPU", "469.00", True)]),
        # The title's "9000X series" must not swallow the variant model.
        _product("AMD Ryzen™ 9 9000X series 3D Gaming and Content Creation "
                 "Processor 9900X3D | 9950X3D", "ryzen-9-9000x", [
                     ("Ryzen 9 9900X3D", "935.00", True),
                     ("Ryzen 9 9950X3D", "1389.00", False)]),
    ])
    pages[f"{base}/collections/power-supply/products.json?limit=250&page=1"] = _feed([
        _product("DarkFlash EMT Series 80+ Bronze Psu Black - 650w | 750w | 850w",
                 "darkflash-emt", [
                     ("EMT650 650w Black", "59.00", True),
                     ("EMT750 750w Black", "72.00", False),
                     ("EMT850 850w Black", "82.00", False)]),
    ])
    pages[f"{base}/collections/laptop/products.json?limit=250&page=1"] = _feed([
        _product("MacBook Air 13-Inch: Apple M5 chip with 10-core CPU and "
                 "10-core GPU, 16GB, 512GB SSD - Starlight", "macbook-air-m5",
                 [("Default Title", "2349.00", False)]),
        _product("Gigabyte Gaming A16, FHD+, i7-13620H, RTX 5060 8G, "
                 "DDR5 16GB x2, M.2 1TB x1, Win11", "gigabyte-a16",
                 [("Default Title", "2377.00", True)]),
    ])
    res = run_shop("techdeals", shop, DictFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}

    by_model = {it.model.key: it for it in res.items if it.model}
    # Each tray variant is its own processor at its own price/stock.
    assert by_model["ryzen-5-7500f"].price == 201.00
    assert by_model["ryzen-7-7800x3d"].price == 465.00
    assert by_model["ryzen-9-7950x3d"].in_stock is False
    assert by_model["ryzen-9-9950x"].price == 665.00
    assert by_model["core-ultra-5-225f"].price == 237.00
    assert by_model["core-ultra-7-265k"].price == 469.00
    assert by_model["ryzen-9-9900x3d"].price == 935.00
    assert "ryzen-9-9000x" not in by_model
    # The 650W variant is the 650W model, never the title's last size.
    assert by_model["darkflash-emt650"].price == 59.00
    assert by_model["darkflash-emt650"].in_stock is True
    assert not any("850w" in key for key in by_model if "emt" in key)
    # Macs only from the laptop collection: the gaming laptop yields none.
    macs = [it for it in res.items if it.model and it.model.category == "mac"]
    assert len(macs) == 1 and macs[0].in_stock is False
    assert all(it.model is None for it in res.items if "Gigabyte Gaming" in it.title)


def _woo_row(name, slug, price, in_stock, category, currency="AED", description=""):
    return {"name": name, "permalink": f"https://pcdubai.com/product/{slug}/",
            "is_in_stock": in_stock,
            "prices": {"price": str(price), "currency_code": currency,
                       "currency_minor_unit": 2},
            "categories": [{"name": category}], "tags": [],
            "short_description": description, "description": ""}


def test_pcdubai_woocommerce_categories_currency_and_stock(tmp_path):
    """Only the six tracked category IDs are requested, AED prices parse
    from minor units, zero-price/out-of-stock rows are never in stock,
    and a wrong-currency or used row is dropped."""
    shop = _shops()["pcdubai"]
    rows = {
        2767: [_woo_row("Zotac Gaming GeForce RTX 5060 AMP Core 8GB GDDR7 "
                        "Graphics Card, DLSS 4 &gt; Black", "zotac-rtx-5060",
                        220000, True, "Graphic Cards"),
               _woo_row("PNY NVIDIA RTX PRO 6000 96GB GDDR7 Blackwell "
                        "Workstation Graphics Card", "rtx-pro-6000",
                        7900000, True, "Graphic Cards")],
        2758: [_woo_row("Intel Core i9-14900K 6.0GHz, 24 Cores, 32 Threads "
                        "Tray Processor", "i9-14900k", 177000, True, "Processors"),
               _woo_row("Intel Core i7-14700KF Tray Processor", "i7-14700kf",
                        0, False, "Processors")],
        2760: [_woo_row("CORSAIR Vengeance 16GB 6000MHz DDR5 Memory Kit "
                        "&gt; Grey", "corsair-16gb", 119900, True, "RAM")],
        2766: [_woo_row("MSI SPATIUM M470 PRO 1TB PCIe 4.0 NVMe M.2 SSD "
                        "&gt; Black", "msi-m470-1tb", 105000, True, "SSD"),
               # Wrong store view/currency: never recorded.
               _woo_row("Samsung 990 PRO 1TB NVMe SSD", "samsung-990-1tb",
                        50000, True, "SSD", currency="USD")],
        2757: [_woo_row("NZXT N7 B850 AMD AM5 DDR5 ATX Motherboard &gt; Black",
                        "nzxt-n7-b850", 82900, True, "Motherboards"),
               # Used evidence in a new-stock category feed: dropped.
               _woo_row("ASUS ROG Strix B650E-F Gaming WiFi Motherboard",
                        "asus-b650e-f", 60000, True, "Motherboards",
                        description="Pre-owned, in good condition")],
        2774: [_woo_row("MSI MAG A1000PLS PCIE5 1000W 80 PLUS Platinum ATX "
                        "Power Supply &gt; Black", "msi-a1000pls",
                        72500, True, "Power Supplies")],
    }
    pages = {}
    for cid, cat_rows in rows.items():
        url = (f"https://pcdubai.com/wp-json/wc/store/v1/products"
               f"?per_page=100&page=1&category={cid}")
        pages[url] = json.dumps(cat_rows)
    fetcher = DictFetcher(pages)
    res = run_shop("pcdubai", shop, fetcher, Store(tmp_path))
    assert res.errors == []
    assert res.complete == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    # Exactly the six tracked categories, one page each in this fixture.
    assert len(fetcher.asked) == 6
    assert all("category=" in url for url in fetcher.asked)

    by_model = {it.model.key: it for it in res.items if it.model}
    assert by_model["rtx-5060-8gb"].price == 2200.00
    assert by_model["core-i9-14900k"].price == 1770.00
    assert by_model["ddr5-16gb-6000"].price == 1199.00
    assert by_model["msi-spatium-m470-pro-1tb"].price == 1050.00
    assert by_model["nzxt-n7-b850"].price == 829.00
    assert by_model["msi-mag-a1000pls"].price == 725.00
    titles = [it.title for it in res.items]
    assert not any("990 PRO" in t for t in titles)       # wrong currency
    assert not any("B650E-F" in t for t in titles)       # used row
    zero = [it for it in res.items if "14700KF" in it.title]
    assert zero and zero[0].in_stock is False and zero[0].price == 0
