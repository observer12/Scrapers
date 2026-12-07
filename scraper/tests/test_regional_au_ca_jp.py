"""Tests for the Australia / Canada / Japan shops (2026-12-08):
Scorptec + PC Case Gear (AU), Memory Express + Canada Computers (CA),
Dospara + Tsukumo (JP).

Verification status, 2026-12-08 (see shops.yaml-snippet.yaml for the
full notes): Dospara is the only shop verified live from this VM
(HTTP 200, real prices — the fixtures below are excerpts from those
live pages). Tsukumo and Memory Express prices are proven in plain HTML
by the search crawler, so their fixtures are synthetic excerpts modelled
on the crawled renderings. Scorptec, PC Case Gear and Canada Computers
render their grids in JavaScript and answer 403 to both engines from
this VM, so they are pinned by config only — the home runner settles
the reader against the live pages. Canada Computers ships GPU-only:
its other five category IDs could not be confirmed from outside.
"""

from pathlib import Path

import pytest
import yaml

from pcgraph import config
from pcgraph.http import Blocked, FetchError
from pcgraph.models import recognize
from pcgraph.parse import extract_listings, parse_price_text
from pcgraph.sources import run_shop
from pcgraph.store import Store

FIX = Path(__file__).parent / "fixtures" / "regional"
ROOT = Path(__file__).parents[2]  # the work-copy root, holding shops.yaml-snippet.yaml


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class FakeFetcher:
    """Serves saved pages instead of the internet (same shape as the
    Thailand infra tests): a page is served when the URL starts with a
    key, so a repeated page (Dospara ?sz=100&page=2) serves the same
    fixture and the reader's dedup ends the category."""

    def __init__(self, pages=None, blocked=()):
        self.pages, self.blocked = pages or {}, blocked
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


# ------------------------------------------------------------------ config

def _au_ca_jp_shops() -> tuple[dict, str]:
    """(New-region shop blocks, raw config text): the merge snippet while
    it exists, else the merged config/shops.yaml (so this test still
    passes after the coordinator merges the snippet and deletes it). A
    snippet for another batch (no au/ca/jp shops in it) falls back to
    the merged config the same way."""
    if (ROOT / "shops.yaml-snippet.yaml").exists():
        raw = (ROOT / "shops.yaml-snippet.yaml").read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw) or {}
        ours = {sid: s for sid, s in parsed.get("shops", parsed).items()
                if s.get("region") in ("au", "ca", "jp")}
        if ours:
            return ours, raw
    raw = (ROOT / "config" / "shops.yaml").read_text(encoding="utf-8")
    all_shops = (yaml.safe_load(raw) or {}).get("shops", {})
    return {sid: s for sid, s in all_shops.items()
            if s.get("region") in ("au", "ca", "jp")}, raw


def test_snippet_loads_as_shop_configs(tmp_path):
    """The delivered snippet is valid shops.yaml content for the six
    shops, and the new regions/currencies pass config validation."""
    snippet, _ = _au_ca_jp_shops()
    assert set(snippet) == {"scorptec", "pccasegear", "memoryexpress",
                            "canadacomputers", "dospara", "tsukumo"}
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "shops.yaml").write_text(
        yaml.safe_dump({"user_agent": "test", "shops": snippet}), encoding="utf-8")
    _, shops = config.load(tmp_path)
    for shop_id, shop in shops.items():
        assert shop["method"] == "listing"
        assert shop["runner"] == "home"  # no regional shop uses Actions minutes
        assert shop["require_stock"] is True
    # Jolly's clarification (2026-12-08): CAN is the country code for
    # display only. The registry uses region `ca` + currency CAD — never
    # `currency: CAN` or `region: can`, which would break the FX lookup.
    # (Checked on the parsed config, not the raw text: the snippet's own
    # header comment names the forbidden forms.)
    dump = yaml.safe_dump(snippet)
    assert "currency: CAN" not in dump and "region: can" not in dump
    assert "CAN" not in dump
    assert {s["region"] for s in shops.values()} == {"au", "ca", "jp"}
    assert {s["currency"] for s in shops.values()} == {"AUD", "CAD", "JPY"}


def test_australian_shops():
    shops, _ = _au_ca_jp_shops()
    for shop_id in ("scorptec", "pccasegear"):
        shop = shops[shop_id]
        assert shop["region"] == "au" and shop["currency"] == "AUD"
        assert shop["engine"] == "browser"  # JS-rendered grids; 403 both engines from this VM
        assert shop["page_param"] == "page"
        assert set(shop["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert shops["scorptec"]["home"] == "https://www.scorptec.com.au"
    assert shops["scorptec"]["categories"]["gpu"] == "https://www.scorptec.com.au/product/graphics-cards"
    assert shops["scorptec"]["categories"]["cpu"] == "https://www.scorptec.com.au/product/cpu"
    assert shops["scorptec"]["categories"]["ssd"] == \
        "https://www.scorptec.com.au/product/hard-drives-&-ssds/solid-state-drives--ssd"
    assert shops["scorptec"]["max_pages"] == 5
    assert shops["pccasegear"]["home"] == "https://www.pccasegear.com"
    assert shops["pccasegear"]["categories"]["gpu"] == "https://www.pccasegear.com/category/193/graphics-cards"
    assert shops["pccasegear"]["categories"]["ssd"] == \
        "https://www.pccasegear.com/category/210_902/hard-drives-ssds/solid-state-drives-ssd"
    assert shops["pccasegear"]["max_pages"] == 8


def test_canadian_shops():
    shops, _ = _au_ca_jp_shops()
    memx = shops["memoryexpress"]
    assert memx["region"] == "ca" and memx["currency"] == "CAD"
    assert "engine" not in memx  # plain HTML; the requests engine is the default
    assert memx["page_param"] == "Page"  # capital P, as the site's own links use it
    assert memx["max_pages"] == 3  # one page returns every product
    assert set(memx["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert memx["categories"]["gpu"] == "https://www.memoryexpress.com/Category/VideoCards"
    assert memx["categories"]["ssd"] == "https://www.memoryexpress.com/Category/HardDrives"
    # /Category/SolidStateDrives 404s — it must never be configured.
    assert "SolidStateDrives" not in yaml.safe_dump(memx)
    cc = shops["canadacomputers"]
    assert cc["region"] == "ca" and cc["currency"] == "CAD"
    assert cc["engine"] == "browser"
    assert set(cc["categories"]) == {"gpu"}  # GPU-only: the other five IDs are unconfirmed
    assert cc["categories"]["gpu"] == "https://www.canadacomputers.com/en/914/graphics-cards"


def test_japanese_shops():
    shops, _ = _au_ca_jp_shops()
    dos = shops["dospara"]
    assert dos["region"] == "jp" and dos["currency"] == "JPY"
    assert "engine" not in dos  # answers plain requests (verified live 200)
    assert dos["extra_params"] == {"sz": 100}
    assert dos["max_pages"] == 2
    assert set(dos["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert dos["categories"]["gpu"] == "https://www.dospara.co.jp/BR31"
    assert dos["categories"]["cpu"] == "https://www.dospara.co.jp/cpu"
    assert dos["categories"]["ram"] == "https://www.dospara.co.jp/BR12"
    assert dos["categories"]["ssd"] == "https://www.dospara.co.jp/BR115"
    assert dos["categories"]["mb"] == "https://www.dospara.co.jp/BR21"
    assert dos["categories"]["psu"] == "https://www.dospara.co.jp/BR83"
    tsu = shops["tsukumo"]
    assert tsu["region"] == "jp" and tsu["currency"] == "JPY"
    assert "engine" not in tsu  # prices are in plain HTML
    assert tsu["page_path"] == "/p{page}/"  # path pagination, not a query param
    assert "page_param" not in tsu
    assert tsu["max_pages"] == 8
    assert set(tsu["categories"]) == {"gpu", "cpu", "ram", "ssd", "mb", "psu"}
    assert tsu["categories"]["gpu"] == "https://shop.tsukumo.co.jp/search/c20:2018/"
    assert tsu["categories"]["cpu"] == "https://shop.tsukumo.co.jp/search/c20:2005/"
    assert tsu["categories"]["ram"] == "https://shop.tsukumo.co.jp/search/c20:2010/"
    assert tsu["categories"]["ssd"] == "https://shop.tsukumo.co.jp/search/c20:2014/"
    assert tsu["categories"]["mb"] == "https://shop.tsukumo.co.jp/search/c20:2017/"
    assert tsu["categories"]["psu"] == "https://shop.tsukumo.co.jp/search/c20:2028/"


# ------------------------------------------------------------------ prices

@pytest.mark.parametrize("text, hint, value", [
    ("¥149,990", "JPY", 149990.0),
    ("149,990円", "JPY", 149990.0),
    ("¥149,990(税込)", "JPY", 149990.0),   # Tsukumo: ネット価格 with tax note
    ("94,780", "JPY", 94780.0),            # Dospara: bare number + 円 suffix in a sibling node
    ("3,000円OFF", "JPY", None),           # a coupon is not a price
    ("A$749", "AUD", 749.0),
    ("AUD 1,299", "AUD", 1299.0),
    ("CA$1,299", "CAD", 1299.0),
    ("$849.99", "CAD", 849.99),
])
def test_new_currency_price_formats(text, hint, value):
    if value is None:
        assert parse_price_text(text, hint) is None
    else:
        assert parse_price_text(text, hint) == (value, False)


# ------------------------------------------------------------------ Dospara (live excerpts)

def test_dospara_gpu_excerpt_reads_all_cards():
    """The live /BR31 excerpt: three cards, three listings — including
    the Palit card whose brand-feature link sits inside the card. That
    link ("Palit製グラボの特長を見る＞", 16 characters, no digit) used to
    read as a second product in the card and stop the climb before the
    price; the digit rule in parse.py keeps it out."""
    listings = extract_listings(fixture("dospara_gpu_excerpt.html"),
                                "https://www.dospara.co.jp/BR31", currency_hint="JPY")
    assert len(listings) == 3
    assert not any("特長" in l.name or "比較" in l.name for l in listings)
    by_price = {l.price: l for l in listings}
    assert by_price[154800.0].name.startswith("Palit")
    assert recognize(by_price[154800.0].name, "gpu").key == "rtx-5070-12gb"
    assert recognize(by_price[99800.0].name, "gpu").key == "rx-9060-xt-16gb"
    assert recognize(by_price[93800.0].name, "gpu").key == "rtx-5060-ti-8gb"


def test_dospara_cpu_excerpt_reads_all_cards():
    listings = extract_listings(fixture("dospara_cpu_excerpt.html"),
                                "https://www.dospara.co.jp/cpu", currency_hint="JPY")
    assert len(listings) == 2
    assert {l.price for l in listings} == {21800.0, 34800.0}
    assert all(recognize(l.name, "cpu") is not None for l in listings)


def test_dospara_dry_run(tmp_path):
    """GPU + CPU served from the live excerpts; the other four
    categories 404 (no fixture). Page 2 repeats page 1 (?sz=100&page=2)
    and the reader's dedup ends each category, so both complete."""
    shop = _au_ca_jp_shops()[0]["dospara"]
    pages = {
        "https://www.dospara.co.jp/BR31?sz=100": fixture("dospara_gpu_excerpt.html"),
        "https://www.dospara.co.jp/cpu?sz=100": fixture("dospara_cpu_excerpt.html"),
    }
    fetcher = FakeFetcher(pages)
    res = run_shop("dospara", shop, fetcher, Store(tmp_path))
    assert res.complete == {"gpu", "cpu"}
    assert len(res.errors) == 4  # ram, ssd, mb, psu have no fixture
    assert len(res.items) == 5
    assert all(it.model is not None for it in res.items)
    assert {it.price for it in res.items} == {154800.0, 99800.0, 93800.0, 21800.0, 34800.0}
    assert any("BR31?sz=100&page=2" in u for u in fetcher.asked)


# ------------------------------------------------------------------ Tsukumo (modelled fixtures)

def test_tsukumo_pages_read_with_path_pagination(tmp_path):
    """Both search pages parse, and the run follows /p1/ -> /p2/ via
    page_path — no ?page= query param is ever used."""
    p1 = extract_listings(fixture("tsukumo_gpu_page1.html"),
                          "https://shop.tsukumo.co.jp/search/c20:2018/p1/", currency_hint="JPY")
    assert len(p1) == 2
    assert {l.price for l in p1} == {149990.0, 129800.0}
    # extract_listings iterates a set, so card order is not stable —
    # look the products up by recognised model, not by position.
    by_model = {recognize(l.name, "gpu").key: l for l in p1}
    assert by_model["rtx-5070-12gb"].price == 149990.0
    assert by_model["rx-9070-xt-16gb"].price == 129800.0
    shop = _au_ca_jp_shops()[0]["tsukumo"]
    empty_page = ("<!DOCTYPE html><html lang=\"ja\"><head>"
                  "<title>検索結果：PCパーツ,ビデオカード</title></head>"
                  "<body><div class=\"search-result\"></div></body></html>")
    fetcher = FakeFetcher({
        "https://shop.tsukumo.co.jp/search/c20:2018/p1/": fixture("tsukumo_gpu_page1.html"),
        "https://shop.tsukumo.co.jp/search/c20:2018/p2/": fixture("tsukumo_gpu_page2.html"),
        # page 3 comes back empty (the real catalogue runs to ~p23; the
        # empty page only models "category exhausted" for the stop rule).
        "https://shop.tsukumo.co.jp/search/c20:2018/p3/": empty_page,
    })
    res = run_shop("tsukumo", shop, fetcher, Store(tmp_path))
    assert res.complete == {"gpu"}
    assert len(res.items) == 3
    assert {it.price for it in res.items} == {149990.0, 129800.0, 144980.0}
    assert "https://shop.tsukumo.co.jp/search/c20:2018/p1/" in fetcher.asked
    assert "https://shop.tsukumo.co.jp/search/c20:2018/p2/" in fetcher.asked
    assert "https://shop.tsukumo.co.jp/search/c20:2018/p3/" in fetcher.asked
    assert not any("/p4/" in u for u in fetcher.asked)  # stopped at the empty page
    assert not any("?page=" in u or "&page=" in u for u in fetcher.asked)


# ------------------------------------------------------------------ Memory Express (modelled fixture)

def test_memx_gpu_reads_sale_price_not_reg(tmp_path):
    """The Reg price is old (struck/classed), the after-rebate price is
    not a price-shaped leaf at all — the reader takes the sale price,
    which equalled the after-rebate price in every observed sample."""
    listings = extract_listings(fixture("memx_gpu.html"),
                                "https://www.memoryexpress.com/Category/VideoCards",
                                currency_hint="CAD")
    assert len(listings) == 2
    assert {l.price for l in listings} == {849.99, 1299.99}
    assert all(recognize(l.name, "gpu") is not None for l in listings)
    shop = _au_ca_jp_shops()[0]["memoryexpress"]
    fetcher = FakeFetcher({
        "https://www.memoryexpress.com/Category/VideoCards": fixture("memx_gpu.html"),
    })
    res = run_shop("memoryexpress", shop, fetcher, Store(tmp_path))
    assert res.complete == {"gpu"}
    assert {it.price for it in res.items} == {849.99, 1299.99}
    # ?Page=2 repeats the single page; dedup ends the category.
    assert any("?Page=2" in u for u in fetcher.asked)
