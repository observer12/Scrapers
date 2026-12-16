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


def test_regional_shops_that_sell_macs_collect_them():
    # Audit 2026-12-16: no regional shop listed a mac category, so MacBook/
    # iMac/Mac mini/Mac Studio prices only ever came from BD + Amazon.
    # Microless, Arab Gamers, ALL IT and Banana sell Macs; the rest of the
    # regional shops sell none (accessories only) or read sitemaps whose
    # slug filter already passes Mac pages.
    _, shops = config.load()
    for shop_id in ("microless", "arabgamers", "allit", "banana"):
        assert shops[shop_id]["categories"].get("mac"), shop_id
    assert "mac" in shops["allit"]["detail_categories"]
