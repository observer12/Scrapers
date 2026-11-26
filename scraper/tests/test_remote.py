"""Check outbound destination policy without making network requests."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pcgraph.http import Blocked, Fetcher
from pcgraph.remote import allowed_remote, remote_host


@pytest.mark.parametrize("url", [
    "https://catalog.example.test/parts",
    "https://www.catalog.example.test:443/parts",
    "http://catalog.example.test/",
])
def test_allows_explicit_shop_and_www_alias(url):
    assert allowed_remote(url, {"catalog.example.test"})


@pytest.mark.parametrize("url", [
    "https://other.example.test/",
    "https://catalog.example.test:8443/",
    "file:///not-a-network-destination",
    "https://192.0.2.10/",
    "https://reader@catalog.example.test/",
    "/relative",
])
def test_only_allows_configured_plain_http_or_https_hosts(url):
    assert not allowed_remote(url, {"catalog.example.test"})


def test_fetcher_does_not_connect_to_an_unconfigured_host():
    client = Fetcher("test", delay=0, allowed_hosts={"catalog.example.test"})
    client.session = Mock()
    with pytest.raises(Blocked):
        client.get("https://other.example.test/page")
    client.session.get.assert_not_called()


@pytest.mark.parametrize("destination", [
    "https://other.example.test/page",
    "http://catalog.example.test/page",
])
def test_checks_redirect_destination_before_requesting_it(destination):
    client = Fetcher("test", delay=0, allowed_hosts={"catalog.example.test"})
    client.session = Mock()
    client.session.get.return_value = SimpleNamespace(status_code=302, headers={"location": destination})
    with pytest.raises(Blocked):
        client.get("https://catalog.example.test/start", check_robots=False)
    client.session.get.assert_called_once_with(
        "https://catalog.example.test/start", timeout=30, allow_redirects=False,
    )


def test_follows_relative_redirects_on_the_configured_host():
    client = Fetcher("test", delay=0, allowed_hosts={"catalog.example.test"})
    client.session = Mock()
    client.session.get.side_effect = [
        SimpleNamespace(status_code=302, headers={"location": "/parts"}),
        SimpleNamespace(status_code=200, headers={}, content=b"Catalog", encoding="utf-8"),
    ]
    assert client.get("https://catalog.example.test/start", check_robots=False) == "Catalog"
    assert client.session.get.call_args.args[0] == "https://catalog.example.test/parts"
    assert remote_host("https://catalog.example.test/") == "catalog.example.test"
