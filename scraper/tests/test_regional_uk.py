"""Tests for Overclockers UK (UK, GBP) from issue #21 — the first UK shop.

Method: listing — the category pages carry no visible price tiles; the
products live in a JSON-LD ItemList, which the listing reader reads via
extract_embedded. GBP is a new currency for the tracker (see test_fx.py),
and "uk" is a new region (see test_config.py). The fixture is a synthetic
excerpt modeled on the graphics-cards category page observed in the
2026-12-08 probe (see the header comment in
tests/fixtures/regional/overclockers_gpu_listing.html).
"""

from pathlib import Path

import pytest

from pcgraph import config
from pcgraph.http import FetchError
from pcgraph.parse import extract_listings
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIXTURES = Path(__file__).parent / "fixtures" / "regional"

GPU_URL = "https://www.overclockers.co.uk/pc-components/graphics-cards"
GPU_PAGE_2 = GPU_URL + "?page=2"

# The shops.yaml block for overclockers, kept identical to config/shops.yaml.
OVERCLOCKERS_SHOP_YAML = """shops:
  overclockers:
    require_stock: true
    name: Overclockers UK
    region: uk
    currency: GBP
    home: https://www.overclockers.co.uk
    runner: home
    method: listing
    page_param: page
    max_pages: 15
    categories:
      gpu: https://www.overclockers.co.uk/pc-components/graphics-cards
      cpu: https://www.overclockers.co.uk/pc-components/processors
      ram: https://www.overclockers.co.uk/pc-components/ram-computer-memory
      ssd: https://www.overclockers.co.uk/pc-components/computer-storage/ssd-solid-state-drives
      mb: https://www.overclockers.co.uk/pc-components/motherboards
      psu: https://www.overclockers.co.uk/pc-components/pc-power-supplies
"""

OVERCLOCKERS_CATEGORIES = {
    "gpu": "https://www.overclockers.co.uk/pc-components/graphics-cards",
    "cpu": "https://www.overclockers.co.uk/pc-components/processors",
    "ram": "https://www.overclockers.co.uk/pc-components/ram-computer-memory",
    "ssd": "https://www.overclockers.co.uk/pc-components/computer-storage/ssd-solid-state-drives",
    "mb": "https://www.overclockers.co.uk/pc-components/motherboards",
    "psu": "https://www.overclockers.co.uk/pc-components/pc-power-supplies",
}

# The run test below reads only the GPU category (the other five are pinned
# by the config test); a page 1 with no products would be an error, so the
# run shop carries just the one category.
OVERCLOCKERS_SHOP = {
    "method": "listing", "region": "uk", "currency": "GBP",
    "home": "https://www.overclockers.co.uk", "runner": "home",
    "page_param": "page", "max_pages": 15,
    "categories": {"gpu": GPU_URL},
}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages instead of the internet."""

    def __init__(self, pages=None):
        self.pages = pages or {}
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        self.requests_made += 1
        if url in self.pages:
            return self.pages[url]
        raise FetchError(f"HTTP 404 for {url}", 404)


# ------------------------------------------------------------------ config

def test_overclockers_shop_config_is_accepted(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(OVERCLOCKERS_SHOP_YAML, encoding="utf-8")
    _, shops = config.load(root)
    shop = shops["overclockers"]
    assert shop["method"] == "listing"
    assert shop["region"] == "uk"          # new region (config.py REGIONS)
    assert shop["currency"] == "GBP"       # new currency (config.py + fx.py)
    assert shop["runner"] == "home"
    assert shop["page_param"] == "page"
    assert shop["max_pages"] == 15
    assert shop["categories"] == OVERCLOCKERS_CATEGORIES


# ------------------------------------------------------------------ listing

def test_overclockers_listing_reads_embedded_jsonld():
    """No visible price tiles on the page: the three listings come from the
    JSON-LD ItemList, with GBP prices and the stock flag from availability."""
    listings = extract_listings(fixture("overclockers_gpu_listing.html"), GPU_URL,
                                require_stock=True)
    assert len(listings) == 3
    by_name = {l.name: l for l in listings}
    msi = by_name["MSI GeForce RTX 5080 Ventus 3X OC Black 16GB GDDR7 PCI-Express Graphics Card"]
    assert msi.price == 1729.99 and msi.in_stock is True
    assert msi.url == ("https://www.overclockers.co.uk/msi-geforce-rtx-5080-ventus-3x-oc-black-"
                       "16gb-gddr7-pci-express-graphics-card/GRA-MSI-09550.html")
    zotac = by_name["Zotac GeForce RTX 5080 AMP Extreme Infinity 16GB GDDR7 PCI-Express Graphics Card"]
    assert zotac.price == 1799.99 and zotac.in_stock is True
    r9700 = by_name["PowerColor Radeon AI PRO R9700 32GB GDDR6 PCI-Express Graphics Card"]
    assert r9700.price == 1799.99 and r9700.in_stock is False


def test_overclockers_listing_run(tmp_path):
    """Page 1 yields the three listings; page 2 repeats them, so the reader
    stops after two pages with no error."""
    pages = {GPU_URL: fixture("overclockers_gpu_listing.html"),
             GPU_PAGE_2: fixture("overclockers_gpu_listing.html")}
    res = run_shop("overclockers", OVERCLOCKERS_SHOP, FakeFetcher(pages), Store(tmp_path))
    assert res.errors == []
    assert res.pages_read == 2
    assert res.requests == 2
    assert res.complete == {"gpu"}

    by_url = {it.url: it for it in res.items}
    assert len(by_url) == 3
    msi = by_url["https://www.overclockers.co.uk/msi-geforce-rtx-5080-ventus-3x-oc-black-16gb-gddr7-pci-express-graphics-card/GRA-MSI-09550.html"]
    assert msi.model.key == "rtx-5080-16gb" and msi.price == 1729.99
    assert msi.in_stock is True
    zotac = by_url["https://www.overclockers.co.uk/zotac-geforce-rtx-5080-amp-extreme-infinity-16gb-gddr7-pci-express-graphics-card/GRA-ZTC-04050.html"]
    assert zotac.model.key == "rtx-5080-16gb" and zotac.price == 1799.99
    r9700 = by_url["https://www.overclockers.co.uk/powercolor-radeon-ai-pro-r9700-32gb-gddr6-pci-express-graphics-card/GRA-PWC-01234.html"]
    assert r9700.model is None  # workstation card: no model in the tracker
    assert r9700.price == 1799.99 and r9700.in_stock is False
