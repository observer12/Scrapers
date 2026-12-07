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


def test_globalbrand_reads_its_sitemap():
    """Global Brand's CPU category page stopped yielding products (2026-12-06
    run: "no products found on .../components/processor"), so it reads its
    sitemap instead, the way Ryans does. Verified 2026-12-08: 6,941 sitemap
    URLs, 869 look like parts; 12/12 sampled product pages read."""
    _, shops = config.load()
    globalbrand = shops["globalbrand"]
    assert globalbrand["method"] == "sitemap"
    assert globalbrand["sitemap"] == "https://www.globalbrand.com.bd/sitemap.xml"
    assert globalbrand["pages_per_day"] == 1200
    for key in ("categories", "page_param", "extra_params", "max_pages", "detail_categories"):
        assert key not in globalbrand


def test_pcbstore_reads_its_sitemap():
    """PCB Store's deep category pages 404 (2026-12-06 run: 6 errors, e.g. gpu
    page 17, cpu page 11), so it enumerates from its sitemap index instead,
    the way Ryans does. Verified 2026-12-08: 6,075 sitemap URLs, 1,200 look
    like parts; 12/12 sampled product pages read. It keeps engine: browser,
    the engine it already used."""
    _, shops = config.load()
    pcbstore = shops["pcbstore"]
    assert pcbstore["method"] == "sitemap"
    assert pcbstore["sitemap"] == "https://pcbstore.com.bd/sitemap.xml"
    assert pcbstore["pages_per_day"] == 1200
    assert pcbstore["engine"] == "browser"
    for key in ("categories", "page_param", "extra_params", "max_pages", "detail_categories"):
        assert key not in pcbstore
