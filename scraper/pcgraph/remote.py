"""Restrict scraped URLs and redirects to configured public HTTP(S) names."""

import ipaddress
from urllib.parse import urlsplit


def remote_host(url: str) -> str:
    if not isinstance(url, str) or any(c in url for c in ("\\", "\n", "\r", "\t")):
        return ""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        if parts.scheme not in {"http", "https"} or parts.username is not None or parts.password is not None:
            return ""
        if parts.port not in {None, 443 if parts.scheme == "https" else 80}:
            return ""
    except ValueError:
        return ""
    if "." not in host:
        return ""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host.removeprefix("www.")
    return ""


def allowed_remote(url: str, hosts: set[str]) -> bool:
    host = remote_host(url)
    return bool(host) and host in hosts


def shop_hosts(shop: dict, extra_urls: tuple[str, ...] = ()) -> set[str]:
    urls = [shop.get(key, "") for key in ("home", "sitemap", "search_url", "pricelist_url")]
    urls.extend(shop.get("additional_source_urls", []))
    urls.extend(shop.get("product_urls", []))
    urls.extend(extra_urls)
    for entry in shop.get("categories", {}).values():
        urls.extend(entry if isinstance(entry, list) else [entry])
    return {host for url in urls if (host := remote_host(url))}
