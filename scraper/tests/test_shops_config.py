"""The shop config itself: Ryans reads its sitemap, the way TechLand does.

Ryans' category pages answer 403 since 1 Dec 2026, so the listing method is
dead for it. The sitemap reader needs no code: it is the same path TechLand
uses every day, and test_sitemap_shop_reads_part_pages_only already runs it
against saved Ryans product pages. These tests pin the config entry so a
later edit cannot silently put Ryans back on listings.
"""

from pcgraph import config


def test_ryans_reads_its_sitemap():
    _, shops = config.load()
    ryans = shops["ryans"]
    assert ryans["method"] == "sitemap"
    assert ryans["sitemap"] == "https://www.ryans.com/sitemap.xml"
    assert ryans["pages_per_day"] == 1200
    # Nothing left over from the listing method: the sitemap reader ignores
    # these keys, so leaving them would silently mislead the next reader.
    for key in ("categories", "page_param", "extra_params", "max_pages", "detail_categories"):
        assert key not in ryans


def test_techland_still_reads_its_sitemap():
    _, shops = config.load()
    assert shops["techland"]["method"] == "sitemap"
    assert shops["techland"]["sitemap"] == "https://www.techlandbd.com/sitemap.xml"


def test_dazzle_reads_a_fixed_list_of_in_stock_macs():
    _, shops = config.load()
    dazzle = shops["dazzle"]
    assert dazzle["method"] == "products"
    assert dazzle["home"] == "https://dazzle.com.bd"
    urls = dazzle["product_urls"]
    assert len(urls) == 15
    assert all(u.startswith("https://dazzle.com.bd/product/") for u in urls)
    # every Mac line is covered, and nothing out of stock is listed: Dazzle
    # publishes no stock in its structured data, so an out-of-stock page
    # reports a stray price (e.g. ৳1,000 for a Studio) marked in stock
    assert any("macbook-air-m5-13-inch-10-core-cpu-8-core-gpu" in u for u in urls)
    assert any("macbook-neo" in u for u in urls)
    assert any("imac-24-inch-2023-m3" in u for u in urls)
    assert any("mac-mini-m4" in u for u in urls)
    assert not any("mac-studio" in u for u in urls)


def test_icentre_reads_its_product_api():
    _, shops = config.load()
    icentre = shops["icentre"]
    assert icentre["method"] == "icentre"
    assert icentre["home"] == "https://icentre-bd.com"


def test_maczen_reads_its_sitemap():
    _, shops = config.load()
    maczen = shops["maczen"]
    assert maczen["method"] == "sitemap"
    assert maczen["sitemap"] == "https://www.maczenbd.com/sitemap.xml"
    assert maczen["pages_per_day"] == 1200
