"""USA +2 shops (2026-12-17): Central Computers and CDW, taking the USA
from Amazon + Newegg to four shops. Scope is strictly GPU/CPU/RAM/SSD/
motherboard/PSU plus Macs/MacBooks.

Probe outcomes pinned here (all from the VM, 2026-12-17):
- Central Computers answers the VM (200s): sitemap method, 16,618
  product URLs, 2,298 part-looking by slug. Product pages carry JSON-LD
  price + InStock, so require_stock is on. No Macs -- every MacBook
  slug is an accessory.
- CDW answers the VM (200s) but its listing cards carry no stock
  signal and its product links carry a robots-disallowed ?pfm= query,
  so every category is detail-read with the query stripped, and the
  product page's data-stockstatus is the stock evidence ("In Stock"
  vs "2-4+ Days" expected). Detail-heavy, so it runs on the home
  runner, not Actions minutes.
- B&H (Cloudflare challenge, search disallowed by robots.txt) and
  Adorama (403 product pages, components mostly whole PCs/accessories
  in its sitemaps) were probed and not configured.
"""

from pathlib import Path

from pcgraph import config
from pcgraph.models import recognize, slug_might_be_part
from pcgraph.parse import extract_listings, extract_product_page
from pcgraph.sources import _recognize_sitemap

FIXTURES = Path(__file__).parent / "fixtures" / "regional"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _shops() -> dict:
    _, shops = config.load()
    return shops


# ------------------------------------------------------------------ config

def test_central_config_is_sitemap_on_github():
    shop = _shops()["centralcomputers"]
    assert (shop["region"], shop["currency"], shop["runner"]) == ("intl", "USD", "github")
    assert shop["method"] == "sitemap"
    assert shop["sitemap"] == "https://www.centralcomputer.com/media/sitemap_product.xml"
    assert shop["require_stock"] is True


def test_cdw_config_is_listing_detail_on_home():
    shop = _shops()["cdw"]
    assert (shop["region"], shop["currency"], shop["runner"]) == ("intl", "USD", "home")
    assert shop["method"] == "listing"
    assert shop["page_param"] == "pcurrent"  # robots.txt disallows *page=
    assert shop["detail_strip_query"] is True
    assert set(shop["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"}
    assert set(shop["detail_categories"]) == set(shop["categories"])
    # the Mac listing is Apple laptops only, never the whole laptop aisle
    assert "b=APL" in shop["categories"]["mac"]


def test_usa_has_four_shops():
    shops = _shops()
    usa = {sid for sid, s in shops.items()
           if s.get("region") == "intl" and s.get("currency") == "USD"
           and s.get("method") != "archive"}
    assert {"amazon", "newegg", "centralcomputers", "cdw"} <= usa


# ------------------------------------------------------------------ Central

def test_central_product_page_price_stock_recognition():
    page = extract_product_page(fixture("central_product.html"), "USD", require_stock=True)
    assert page.price == 899.99
    assert page.in_stock is True
    model = _recognize_sitemap(
        page.name,
        "asus-prime-rtx5070-12g-prime-nvidia-geforce-rtx-5070-edition-"
        "graphics-card-12gb-gddr7-pci-express-5-0-2x-hdmi-2-1a")
    assert model is not None and model.key == "rtx-5070-12gb"


def test_central_slug_filter_scope():
    # in-scope part slugs pass; accessories and whole systems do not
    assert slug_might_be_part("amd-ryzen-7-9800x3d-desktop-processor-without-cooler")
    assert not slug_might_be_part("deepcool-ak400-cpu-air-cooler")
    assert slug_might_be_part("corsair-vengeance-ddr5-32gb-2x16gb-memory-kit")
    assert not slug_might_be_part("amazingthing-matte-pro-14-inch-macbook-sleeve-with-pocket-black")


# ------------------------------------------------------------------ CDW

def test_cdw_listing_rows_and_pfm_query():
    listings = extract_listings(
        fixture("cdw_listing.html"),
        "https://www.cdw.com/category/computer-accessories/computer-components/graphic-cards/?w=AA4",
        "USD", require_stock=True)
    assert len(listings) == 2
    assert all("pfm=srh" in l.url for l in listings)  # stripped at detail-read time
    assert {l.price for l in listings} == {999.99, 1048.99}
    assert all(recognize(l.name, "gpu") for l in listings)


def test_cdw_product_in_stock():
    page = extract_product_page(fixture("cdw_product_instock.html"), "USD", require_stock=True)
    assert page.price == 999.99
    assert page.in_stock is True
    model = recognize(page.name, "gpu")
    assert model is not None and model.key == "rtx-5060-ti-16gb"


def test_cdw_product_expected_stock_is_not_in_stock():
    page = extract_product_page(fixture("cdw_product_expected.html"), "USD", require_stock=True)
    assert page.price == 1048.99
    assert page.in_stock is False
