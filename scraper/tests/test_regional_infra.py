"""Tests for the regional-scraper infrastructure from issue #21.

Shared pieces only: new regions/currencies, FX quotes, currency parsing,
the bare-price hint, the products/pricelist methods, missing-FX handling.
Per-shop behaviour lives in test_regional_<country>.py.
"""

from pathlib import Path

import pytest

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.parse import extract_listings, parse_price_text
from pcgraph.run import to_bdt
from pcgraph.sources import run_shop
from pcgraph.store import Store


# ------------------------------------------------------------------ config

def test_regional_regions_and_currencies_are_accepted(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(
        "shops:\n"
        "  vedant:\n    method: listing\n    region: in\n    currency: INR\n    home: https://www.vedantcomputers.com/\n"
        "  microless:\n    method: listing\n    region: ae\n    currency: AED\n    home: https://uae.microless.com/\n"
        "  viipc:\n    method: pricelist\n    region: sg\n    currency: SGD\n    home: https://www.viipc.sg/\n"
        "    pricelist_url: https://www.viipc.sg/list.jpg\n"
        "  allit:\n    method: listing\n    region: my\n    currency: MYR\n    home: https://www.allithypermarket.com.my/\n"
        "  jib:\n    method: sitemap\n    region: th\n    currency: THB\n    home: https://www.jib.co.th/\n"
        "    sitemap: https://www.jib.co.th/web/sitemap.xml\n",
        encoding="utf-8",
    )
    _, shops = config.load(root)
    assert shops["microless"]["region"] == "ae"
    assert shops["viipc"]["currency"] == "SGD"
    assert shops["jib"]["method"] == "sitemap"


def test_unknown_region_or_currency_is_still_rejected(tmp_path):
    root = tmp_path
    (root / "config").mkdir()
    (root / "config" / "shops.yaml").write_text(
        "shops:\n  bad:\n    method: listing\n    region: xx\n    currency: EUR\n    home: https://example.test/\n",
        encoding="utf-8",
    )
    with pytest.raises(config.ConfigError):
        config.load(root)


# ------------------------------------------------------------------ prices

@pytest.mark.parametrize("text, value", [
    ("AED 3,554.98", 3554.98), ("7,701 AED", 7701.0), ("2047.5 AED", 2047.5),
    ("SGD 520", 520.0), ("S$699", 699.0),
    ("RM1,329.00", 1329.0), ("RM 13190", 13190.0),
    ("฿18,900", 18900.0), ("46,900.-", None),  # bare: needs the currency hint
    ("₹42,000.00", 42000.0), ("US$299.99", 299.99),
])
def test_regional_price_formats(text, value):
    parsed = parse_price_text(text)
    assert (parsed[0] if parsed else None) == value


@pytest.mark.parametrize("text", ["firm 100", "harm 100", "form 100"])
def test_rm_inside_a_word_is_not_a_price(text):
    assert parse_price_text(text) is None


@pytest.mark.parametrize("text, hint, value", [
    ("46,900.-", "THB", 46900.0), ("32,490.-", "THB", 32490.0),
    ("1,590", "AED", 1590.0), ("2026", "THB", None), ("5", "THB", None),
    ("46,900.-", None, None),
])
def test_bare_number_needs_a_currency_hint_and_a_separator(text, hint, value):
    parsed = parse_price_text(text, hint)
    assert (parsed[0] if parsed else None) == value


# ------------------------------------------------------------------ conversion

def test_to_bdt_keeps_native_price_when_the_dated_rate_is_missing():
    rates = {"BDT": 122.0}  # an old snapshot, saved before the regional currencies
    assert to_bdt(367.0, "AED", rates) is None
    assert to_bdt(367.0, "AED", {"BDT": 122.0, "AED": 3.67}) == pytest.approx(12200.0)
    assert to_bdt(100.0, "USD", {"BDT": 122.0}) == 12200.0
    assert to_bdt(100.0, "BDT", None) == 100.0
    assert to_bdt(100.0, "AED", None) is None


# ------------------------------------------------------------------ products / pricelist methods (no network)

class FakeFetcher:
    """Serves saved pages/bytes instead of the internet."""

    def __init__(self, pages=None, files=None, blocked=()):
        self.pages, self.files, self.blocked = pages or {}, files or {}, blocked
        self.asked, self.requests_made = [], 0

    def get(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        for key, html in self.pages.items():
            if url.startswith(key):
                return html
        raise FetchError(f"HTTP 404 for {url}", 404)

    def get_bytes(self, url, check_robots=True):
        self.asked.append(url)
        if any(b in url for b in self.blocked):
            raise Blocked(f"robots.txt disallows {url}")
        self.requests_made += 1
        for key, (body, modified) in self.files.items():
            if url.startswith(key):
                return body, modified
        raise FetchError(f"HTTP 404 for {url}", 404)


GPU_PAGE = """<html><head><script type="application/ld+json">{"@type": "Product",
"name": "ASUS TUF GeForce RTX 5060 8GB", "offers": {"price": "7701",
"priceCurrency": "AED", "availability": "https://schema.org/InStock"}}</script>
</head><body><h1>ASUS TUF GeForce RTX 5060 8GB</h1></body></html>"""

OOS_PAGE = """<html><head><script type="application/ld+json">{"@type": "Product",
"name": "Noctua NH-P1 CPU Cooler", "offers": {"price": "8790",
"priceCurrency": "INR", "availability": "https://schema.org/OutOfStock"}}</script>
</head><body><h1>Noctua NH-P1 CPU Cooler</h1></body></html>"""


def test_products_method_reads_fixed_urls_and_marks_stock(tmp_path):
    shop = {"method": "products", "currency": "AED", "product_urls": [
        "https://gear-up.me/asus-tuf-rtx-5060.html",
        "https://gear-up.me/noctua-nh-p1.html",
    ]}
    fetcher = FakeFetcher({"https://gear-up.me/asus-tuf-rtx-5060.html": GPU_PAGE,
                           "https://gear-up.me/noctua-nh-p1.html": OOS_PAGE})
    res = run_shop("gearup", shop, fetcher, Store(tmp_path))
    assert res.ok is None  # price shops: ok comes from priced models
    assert len(res.items) == 2
    in_stock = [it for it in res.items if it.in_stock]
    assert len(in_stock) == 1 and in_stock[0].price == 7701.0
    assert in_stock[0].model is not None and in_stock[0].model.key.startswith("rtx-5060")
    assert res.pages_read == 2


def test_products_method_survives_a_dead_url(tmp_path):
    shop = {"method": "products", "currency": "AED", "product_urls": [
        "https://gear-up.me/gone.html", "https://gear-up.me/asus-tuf-rtx-5060.html",
    ]}
    res = run_shop("gearup", shop, FakeFetcher({"https://gear-up.me/asus-tuf-rtx-5060.html": GPU_PAGE}),
                   Store(tmp_path))
    assert len(res.items) == 1  # the 404 is skipped, the good page still reads
    assert res.errors == []


def test_pricelist_tracker_records_edition_and_reports_change(tmp_path):
    shop = {"method": "pricelist", "currency": "SGD",
            "pricelist_url": "https://www.viipc.sg/list.jpg"}
    first = FakeFetcher(files={"https://www.viipc.sg/list.jpg": (b"edition-one", "Fri, 19 Sep 2025 00:00:00 GMT")})
    res = run_shop("viipc", shop, first, Store(tmp_path))
    assert res.ok is True and res.items == []
    assert res.notes and "first seen" in res.notes[0]
    assert "edition-one" not in res.notes[0]  # only the hash prefix is reported
    second = FakeFetcher(files={"https://www.viipc.sg/list.jpg": (b"edition-two", "Fri, 26 Sep 2025 00:00:00 GMT")})
    res = run_shop("viipc", shop, second, Store(tmp_path))
    assert "changed" in res.notes[0]
    third = FakeFetcher(files={"https://www.viipc.sg/list.jpg": (b"edition-two", "Fri, 26 Sep 2025 00:00:00 GMT")})
    res = run_shop("viipc", shop, third, Store(tmp_path))
    assert "unchanged" in res.notes[0]


def test_pricelist_tracker_reports_fetch_failure_and_robots(tmp_path):
    shop = {"method": "pricelist", "currency": "SGD",
            "pricelist_url": "https://example.test/list.pdf"}
    res = run_shop("dynacore", shop, FakeFetcher(), Store(tmp_path))
    assert res.ok is False and res.errors
    res = run_shop("dynacore", shop,
                   FakeFetcher(blocked=("example.test/list.pdf",)), Store(tmp_path))
    assert res.ok is False and any("robots.txt" in e for e in res.errors)

def test_dry_run_reads_existing_state_without_advancing_caches(tmp_path, monkeypatch, capsys):
    from pcgraph import run
    from pcgraph.sources import ShopResult

    monkeypatch.setattr(config, "ROOT", tmp_path)
    shop = {"method": "products", "region": "th", "currency": "THB", "runner": "home"}
    monkeypatch.setattr(config, "load", lambda: ({}, {"jib": shop}))
    store = Store(tmp_path / "data")
    store.save_discovered("jib", {"edition": "previous"})
    store.save_pages("jib", {"old": {"p": 100}})

    def collect(sid, shop, fetcher, cache, refresh):
        assert cache.discovered(sid) == {"edition": "previous"}
        assert cache.pages(sid) == {"old": {"p": 100}}
        cache.save_discovered(sid, {"edition": "new"})
        cache.save_pages(sid, {"new": {"p": 200}})
        return ShopResult(sid, errors=["test failure"])

    monkeypatch.setattr(run, "run_shop", collect)
    assert run.main(["--runner", "home", "--dry-run"]) == 0
    assert store.discovered("jib") == {"edition": "previous"}
    assert store.pages("jib") == {"old": {"p": 100}}
    assert "test failure" in capsys.readouterr().out

@pytest.mark.parametrize("availability", ["BackOrder", "OutOfStock", "", "Unknown"])
def test_strict_product_stock_excludes_unconfirmed_offers(tmp_path, availability):
    url = "https://example.test/gpu"
    shop = {"method": "products", "currency": "AED", "product_urls": [url], "require_stock": True}
    result = run_shop("gearup", shop, FakeFetcher({url: GPU_PAGE.replace("InStock", availability)}), Store(tmp_path))
    assert len(result.items) == 1
    assert result.items[0].model is not None
    assert not result.items[0].in_stock


def test_page_budget_does_not_prove_full_coverage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pcgraph import sources

    url = "https://example.test/gpu"
    monkeypatch.setattr(sources, "extract_listings", lambda *args, **kwargs: [
        SimpleNamespace(name="ASUS TUF GeForce RTX 5060 8GB", url=url, price=7701.0, in_stock=True)])
    shop = {"method": "listing", "currency": "AED", "max_pages": 1, "categories": {"gpu": url}}
    result = run_shop("microless", shop, FakeFetcher({url: "card"}), Store(tmp_path))
    assert result.pages_read == 1 and len(result.items) == 1
    assert "gpu" not in result.complete


def test_cached_quote_does_not_create_a_new_daily_point():
    from pcgraph.run import record_shop_days
    from pcgraph.sources import Item

    days = {"2026-11-23": {"vedant": 18000.0}}
    old = Item("Ryzen", "", 17290.0, True, observed_at="2026-11-23T23:00:00+06:00")
    new = Item("Ryzen", "", 17900.0, True, observed_at="2026-11-25T00:01:00+06:00")
    record_shop_days(days, "2026-11-24", "vedant", [old, new])
    assert days == {"2026-11-23": {"vedant": 18000.0}, "2026-11-25": {"vedant": 17900.0}}

def test_strict_stock_requires_positive_evidence_on_visible_cards():
    url = "https://example.com/catalogue"
    card = '<article><a href="/product">Test graphics card model</a><span>AED 300</span><span>{status}</span></article>'
    for status, available in [("", False), ("Available on request", False),
                              ("Out of stock", False), ("Not in stock", False), ("In stock", True)]:
        rows = extract_listings(card.format(status=status), url, "AED", require_stock=True)
        assert len(rows) == 1
        assert rows[0].in_stock is available
    assert extract_listings(card.format(status=""), url, "AED")[0].in_stock


PRODUCT_WITHOUT_AVAILABILITY = ('<html><head></head><body><h1>Test graphics card model</h1>'
                                '<span>THB 12,900</span></body></html>')


def test_product_page_without_availability_is_not_in_stock_when_product_stock_is_strict():
    from types import SimpleNamespace
    from pcgraph.sources import ShopResult, read_details

    url = "https://example.test/product/gpu"
    listing = [SimpleNamespace(name="Test graphics card model", url=url, price=12900.0, in_stock=True)]
    strict = {"currency": "THB", "require_stock": False, "require_product_stock": True}
    result = ShopResult("banana")
    read_details(strict, FakeFetcher({url: PRODUCT_WITHOUT_AVAILABILITY}), result, listing, "gpu")
    assert len(result.items) == 1 and result.items[0].in_stock is False

    # Shops without require_product_stock keep the old fallback to require_stock (lenient here).
    lenient = {"currency": "THB", "require_stock": False}
    result = ShopResult("other")
    read_details(lenient, FakeFetcher({url: PRODUCT_WITHOUT_AVAILABILITY}), result, listing, "gpu")
    assert len(result.items) == 1 and result.items[0].in_stock is True


def test_card_without_stock_label_stays_in_stock_for_lenient_card_shops():
    url = "https://example.com/catalogue"
    card = '<article><a href="/product">Test graphics card model</a><span>THB 12,900</span></article>'
    rows = extract_listings(card, url, "THB", require_stock=False)
    assert len(rows) == 1 and rows[0].in_stock is True


def test_pcthemes_banana_gist_read_product_pages_strictly_and_cards_leniently():
    from pcgraph import config

    root = Path(__file__).resolve().parents[2]
    _, shops = config.load(root)
    for shop_id in ("pcthemes", "banana", "gist"):
        assert shops[shop_id]["require_stock"] is False
        assert shops[shop_id]["require_product_stock"] is True


# Real product pages saved on 2026-12-02 from the live shops (PC Themes, GIST) by a CI fetch run.
# Each carries its own availability in JSON-LD, so the strict product-page check decides them.
@pytest.mark.parametrize("name,currency,in_stock", [
    ("pcthemes_product_in.html", "SGD", True),
    ("pcthemes_product_oos.html", "SGD", False),
    ("gist_product_in.html", "THB", True),
    ("gist_product_oos.html", "THB", False),
])
def test_real_product_pages_match_their_stock_under_strict_product_check(name, currency, in_stock):
    from pcgraph.parse import extract_product_page

    html = (Path(__file__).parent / "fixtures" / "regional" / name).read_text(encoding="utf-8")
    assert extract_product_page(html, currency, require_stock=True).in_stock is in_stock


def _embedded_product_page(availability: str | None, button: str) -> str:
    import json as _json
    product = {"@type": "Product", "name": "Test graphics card model 8GB", "url": "/product/gpu-1",
               "price": 1500, "buttonState": button}
    if availability is not None:
        product["availability"] = availability
    return ('<html><body><script type="application/json">'
            + _json.dumps({"products": [product]}) + '</script></body></html>')


def test_strict_embedded_out_of_stock_beats_a_buy_button():
    from pcgraph.parse import extract_listings

    url = "https://example.test/catalogue"
    page = _embedded_product_page("https://schema.org/OutOfStock", "BUY_NOW")
    strict = extract_listings(page, url, "THB", require_stock=True)
    assert len(strict) == 1 and strict[0].in_stock is False
    # Non-strict shops keep the button as the signal.
    lenient = extract_listings(page, url, "THB", require_stock=False)
    assert len(lenient) == 1 and lenient[0].in_stock is True


def test_strict_embedded_explicit_in_stock_with_buy_button_is_in_stock():
    from pcgraph.parse import extract_listings

    url = "https://example.test/catalogue"
    page = _embedded_product_page("https://schema.org/InStock", "BUY_NOW")
    rows = extract_listings(page, url, "THB", require_stock=True)
    assert len(rows) == 1 and rows[0].in_stock is True
