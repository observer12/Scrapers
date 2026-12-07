"""Playwright engine: construction, safe shutdown, and the 403-reload rule.

No real browser is started here: the browser is faked. The live proof that a
real Chromium gets past Ideal Tech / Advice is the one GitHub Actions dry run
on the proof branch, not this file.
"""

import sys

import pytest

from pcgraph.http import Fetcher


def test_playwright_fetcher_builds_without_launching_a_browser():
    fetcher = Fetcher("pc-graph-tracker/1.0", delay=0, engine="playwright")
    assert fetcher.engine == "playwright"
    assert fetcher._pw_browser is None  # the browser starts lazily, on first use
    fetcher.close()


def test_close_never_raises_even_when_the_browser_is_on_another_thread():
    fetcher = Fetcher("pc-graph-tracker/1.0", delay=0, engine="playwright")

    class _RaisingBrowser:
        def close(self):
            raise RuntimeError("Sync API: objects live on another thread")

    class _Pw:
        def __init__(self):
            self.stopped = False

        def stop(self):
            self.stopped = True

    pw = _Pw()
    fetcher._pw_browser = _RaisingBrowser()
    fetcher._pw = pw
    fetcher.close()  # must not raise: run.py calls this from the main thread
    assert pw.stopped is True
    assert fetcher._pw_browser is None


class _FakeResponse:
    def __init__(self, status):
        self.status = status
        self.headers = {}


class _FakePage:
    """A page whose first load 403s (challenge) and whose reload answers 200."""

    def __init__(self, first=403, reloaded=200):
        self.url = "https://idealtech.com.my/product-sitemap.xml"
        self._first = first
        self._reloaded = reloaded
        self.reloads = 0

    def goto(self, url, wait_until, timeout):
        return _FakeResponse(self._first)

    def wait_for_load_state(self, state, timeout):
        return None

    def reload(self, wait_until, timeout):
        self.reloads += 1
        return _FakeResponse(self._reloaded)

    def content(self):
        return "<urlset><url><loc>https://idealtech.com.my/x</loc></url></urlset>"


def _playwright_fetcher_with_page(page):
    fetcher = Fetcher("pc-graph-tracker/1.0", delay=0, engine="playwright")
    fetcher._pw_page = page
    return fetcher


def test_a_403_first_load_is_reloaded_once_and_the_reload_wins():
    page = _FakePage(first=403, reloaded=200)
    fetcher = _playwright_fetcher_with_page(page)
    resp = fetcher._playwright_request("https://idealtech.com.my/product-sitemap.xml")
    assert resp.status_code == 200
    assert "<urlset>" in resp.text
    assert page.reloads == 1


def test_a_hard_block_403s_again_on_reload_and_is_reported_as_a_block():
    page = _FakePage(first=403, reloaded=403)
    fetcher = _playwright_fetcher_with_page(page)
    resp = fetcher._playwright_request("https://idealtech.com.my/product-sitemap.xml")
    assert resp.status_code == 403
    assert page.reloads == 1


def test_a_clean_200_is_never_reloaded():
    page = _FakePage(first=200, reloaded=200)
    fetcher = _playwright_fetcher_with_page(page)
    resp = fetcher._playwright_request("https://idealtech.com.my/product-sitemap.xml")
    assert resp.status_code == 200
    assert page.reloads == 0


def test_missing_bundled_chromium_falls_back_to_the_system_chrome(monkeypatch):
    calls = []

    class _FakeContext:
        def new_page(self):
            return object()

    class _FakeBrowser:
        def new_context(self):
            return _FakeContext()

    class _FakeChromium:
        def launch(self, **kwargs):
            calls.append(kwargs)
            if "channel" not in kwargs:
                raise RuntimeError("Executable doesn't exist at ~/.cache/ms-playwright")
            return _FakeBrowser()

    class _FakePw:
        chromium = _FakeChromium()

        def start(self):
            return self

    class _FakeSyncModule:
        def sync_playwright(self):
            return _FakePw()

    monkeypatch.setitem(sys.modules, "playwright.sync_api", _FakeSyncModule())
    fetcher = Fetcher("pc-graph-tracker/1.0", delay=0, engine="playwright")
    page = fetcher._playwright_page()
    assert page is not None
    assert len(calls) == 2
    assert calls[1].get("channel") == "chrome"
