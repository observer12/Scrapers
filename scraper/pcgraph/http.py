"""Polite web requests: obey robots.txt, wait between requests, retry on hiccups.

Two engines, both free and open source:
  "requests" - the standard Python library (default)
  "browser"  - curl_cffi, which connects the way Chrome does. Some shops (e.g. Newegg)
               turn away Python's default connection but accept a browser-like one.
Pick the engine per shop in config/shops.yaml with  engine: browser
"""

from __future__ import annotations

import time
import zlib
from urllib.parse import urljoin, urlparse

import requests

from .remote import allowed_remote
from .robots import Robots

# The largest page or price list any shop legitimately serves (big sitemaps are the heaviest, a few tens of MB).
# Anything past this is refused instead of parsed: a hostile or broken shop cannot make the runner run out of memory.
MAX_BODY = 120 * 1024 * 1024

RETRY_CODES = (429, 500, 502, 503, 504)
REDIRECT_CODES = (301, 302, 303, 307, 308)


class Blocked(Exception):
    """The site's robots.txt does not allow this URL, so we skip it."""


class FetchError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


# browser types to try in turn when a site turns one away (all ship with curl_cffi >= 0.7)
PROFILES = ("chrome", "safari17_0", "edge101", "chrome124")


def _browser_session(profile: str = "chrome"):
    try:
        from curl_cffi import requests as curl_requests
    except ImportError as exc:  # pragma: no cover - only when the package is missing
        raise RuntimeError("engine 'browser' needs the curl_cffi package (pip install curl_cffi)") from exc
    return curl_requests.Session(impersonate=profile)


class Fetcher:
    def __init__(self, user_agent: str, delay: float = 1.5, timeout: float = 30, retries: int = 3,
                 engine: str = "requests", allowed_hosts: set[str] | None = None):
        self.allowed_hosts = allowed_hosts
        self.engine = engine
        self.profile = 0
        if engine == "browser":
            # keep the browser's own User-Agent so it matches the browser fingerprint
            self.session = _browser_session()
            self.session.headers.update({"Accept-Language": "en-US,en;q=0.9"})
        else:
            self.session = requests.Session()
            self.session.headers.update({
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            })
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self._robots: dict[str, Robots] = {}
        self._last_request: dict[str, float] = {}
        self.requests_made = 0
        self.last_status = 0

    def new_identity(self) -> bool:
        """Start over as a different browser type with fresh cookies. False when none are left."""
        if self.engine != "browser" or self.profile + 1 >= len(PROFILES):
            return False
        self.profile += 1
        self.session = _browser_session(PROFILES[self.profile])
        self.session.headers.update({"Accept-Language": "en-US,en;q=0.9"})
        return True

    def warm_up(self, url: str) -> None:
        """Open the home page first, the way a person would, so the site hands out its usual cookies."""
        try:
            self.get(url)
        except Exception:
            pass

    def _wait(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            pause = self.delay - (time.monotonic() - last)
            if pause > 0:
                time.sleep(pause)
        self._last_request[host] = time.monotonic()

    def _check_destination(self, url: str) -> None:
        if self.allowed_hosts is not None and not allowed_remote(url, self.allowed_hosts):
            raise Blocked("URL is outside the configured shop hosts")

    def _request(self, url: str):
        for _ in range(6):
            self._check_destination(url)
            self._wait(urlparse(url).netloc)
            response = self.session.get(url, timeout=self.timeout, allow_redirects=False)
            location = response.headers.get("location")
            if response.status_code not in REDIRECT_CODES or not location:
                return response
            destination = urljoin(url, location)
            if urlparse(url).scheme == "https" and urlparse(destination).scheme != "https":
                raise Blocked("Redirect would leave HTTPS")
            url = destination
        raise FetchError("Too many redirects")

    def robots_for(self, url: str) -> Robots:
        self._check_destination(url)
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            try:
                resp = self._request(origin + "/robots.txt")
                text = resp.text if resp.status_code == 200 else ""
            except Exception:
                text = ""
            self._robots[origin] = Robots(text)
        return self._robots[origin]

    def allowed(self, url: str) -> bool:
        parts = urlparse(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        return self.robots_for(url).allowed(path)

    def _get_response(self, url: str, check_robots: bool):
        self._check_destination(url)
        if check_robots and not self.allowed(url):
            raise Blocked(f"robots.txt disallows {url}")
        error: Exception | None = None
        for attempt in range(self.retries):
            try:
                resp = self._request(url)
            except (Blocked, FetchError):
                raise
            except Exception as exc:  # connection problems, timeouts
                error = exc
                if self.engine == "browser":
                    # a site that closes the connection may be reacting to this
                    # browser fingerprint: retry as a different browser type
                    self.new_identity()
                time.sleep(3 * (attempt + 1))
                continue
            self.requests_made += 1
            self.last_status = resp.status_code
            if resp.status_code < 300:
                return resp
            error = FetchError(f"HTTP {resp.status_code} for {url}", resp.status_code)
            if resp.status_code not in RETRY_CODES:
                break  # 403/404 will not fix themselves
            time.sleep(3 * (attempt + 1))
        raise error or FetchError(f"failed to fetch {url}")

    def get(self, url: str, check_robots: bool = True) -> str:
        resp = self._get_response(url, check_robots)
        _check_size(resp.content, url)
        return _decode(resp.content, resp.headers.get("content-type") or "", resp.encoding, url)

    def get_bytes(self, url: str, check_robots: bool = True) -> tuple[bytes, str | None]:
        """Return the original price-list bytes and the server's edition timestamp."""
        resp = self._get_response(url, check_robots)
        _check_size(resp.content, url)
        return resp.content, resp.headers.get("Last-Modified")


def _check_size(body: bytes, url: str) -> None:
    if len(body) > MAX_BODY:
        raise FetchError(f"response from {url} is larger than {MAX_BODY} bytes; refusing to parse it")


def gunzip_capped(body: bytes, url: str = "") -> bytes:
    """gzip.decompress with a ceiling: a few kilobytes of gzip can expand to gigabytes (a decompression bomb)."""
    unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = unpacker.decompress(body, MAX_BODY + 1)
    if len(out) > MAX_BODY or unpacker.unconsumed_tail:
        raise FetchError(f"{url or 'gzip response'} expands past {MAX_BODY} bytes; refusing to parse it")
    return out


def _decode(body: bytes, content_type: str, encoding: str | None, url: str) -> str:
    if url.endswith(".gz") and body[:2] == b"\x1f\x8b":
        body = gunzip_capped(body, url)
    if "charset=" in content_type.lower() and encoding:
        return body.decode(encoding, errors="replace")
    return body.decode("utf-8", errors="replace")  # most shops are UTF-8 (needed for ৳ / ₹)

