import gzip

import pytest

from pcgraph import http
from pcgraph.http import FetchError, gunzip_capped


def test_a_normal_gzip_response_is_unpacked():
    assert gunzip_capped(gzip.compress(b"<urlset></urlset>" * 1000)) == b"<urlset></urlset>" * 1000


def test_a_decompression_bomb_is_refused_not_expanded(monkeypatch):
    monkeypatch.setattr(http, "MAX_BODY", 1_000_000)
    bomb = gzip.compress(b"0" * 50_000_000)
    assert len(bomb) < 100_000  # tiny on the wire, 50 MB when expanded
    with pytest.raises(FetchError, match="expands past"):
        gunzip_capped(bomb, "https://shop.example/sitemap.xml.gz")


def test_a_gzip_body_exactly_at_the_limit_is_accepted(monkeypatch):
    monkeypatch.setattr(http, "MAX_BODY", 1000)
    assert gunzip_capped(gzip.compress(b"a" * 1000)) == b"a" * 1000
    with pytest.raises(FetchError):
        gunzip_capped(gzip.compress(b"a" * 1001))


def test_decode_uses_the_capped_unpacker(monkeypatch):
    monkeypatch.setattr(http, "MAX_BODY", 1000)
    with pytest.raises(FetchError):
        http._decode(gzip.compress(b"x" * 5000), "application/xml", None, "https://shop.example/s.xml.gz")
    assert http._decode(gzip.compress(b"hello"), "application/xml", None, "https://shop.example/s.xml.gz") == "hello"


def test_an_oversized_plain_body_is_refused(monkeypatch):
    monkeypatch.setattr(http, "MAX_BODY", 10)
    with pytest.raises(FetchError):
        http._check_size(b"x" * 11, "https://shop.example/")
    http._check_size(b"x" * 10, "https://shop.example/")
