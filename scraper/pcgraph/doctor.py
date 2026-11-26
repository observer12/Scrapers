"""Check what the scraper sees on one page. Use it when a shop stops working.

    python -m pcgraph.doctor "https://www.startech.com.bd/component/graphics-card"
    python -m pcgraph.doctor URL --category gpu         # read the titles as GPUs
    python -m pcgraph.doctor --file saved_page.html --url URL   # read a page you saved
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config
from .http import Fetcher
from .match import slug_text
from .models import recognize
from .parse import extract_amazon, extract_listings, extract_product_page
from .remote import remote_host, shop_hosts
from .sources import SALEECOM


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("--url", dest="url_opt")
    ap.add_argument("--file", help="read HTML from this file instead of downloading")
    ap.add_argument("--category", choices=["gpu", "cpu", "ram", "ssd", "mb", "psu", "mac"], help="what the page lists")
    ap.add_argument("--engine", choices=["requests", "browser"], default="requests",
                    help="browser = connect like Chrome (curl_cffi)")
    ap.add_argument("--save", help="also save the downloaded HTML to this file")
    args = ap.parse_args(argv)
    url = args.url or args.url_opt
    if not url:
        ap.error("give a URL")

    settings, shops = config.load()

    if args.file:
        html = Path(args.file).read_text(encoding="utf-8", errors="replace")
    else:
        host = remote_host(url)
        matches = [shop_hosts(shop, (SALEECOM,) if shop.get("method") == "saleecom" else ())
                   for shop in shops.values()]
        allowed_hosts = set().union(*(hosts for hosts in matches if host in hosts))
        if not host or not allowed_hosts:
            print("Download is limited to configured shop hosts. Use --file to inspect saved HTML.")
            return 2
        fetcher = Fetcher(settings.get("user_agent", "pc-graph-tracker/1.0"),
                          engine=args.engine, allowed_hosts=allowed_hosts)
        print(f"engine: {args.engine}")
        try:
            html = fetcher.get(url)
        except Exception as exc:
            print(f"download failed: {exc}")
            return 1
        print(f"downloaded {len(html):,} characters (HTTP {fetcher.last_status})")
        if args.save:
            Path(args.save).parent.mkdir(parents=True, exist_ok=True)
            Path(args.save).write_text(html, encoding="utf-8")
            print(f"saved to {args.save}")

    listings = extract_amazon(html, url) if "amazon." in url else extract_listings(html, url)
    print(f"\nAs a LISTING page: {len(listings)} products found")
    for l in sorted(listings, key=lambda x: x.price)[:40]:
        flag = "" if l.in_stock else "  [out of stock]"
        model = recognize(l.name, args.category)
        print(f"  {l.price:>12,.2f}  {(model.key if model else '-'):<28} {l.name[:80]}{flag}")

    page = extract_product_page(html)
    print("\nAs a PRODUCT page:")
    print(f"  name:     {page.name[:100]}")
    print(f"  price:    {page.price} (found via {page.source})")
    print(f"  in stock: {page.in_stock}")
    model = recognize(page.name or "") or recognize(f"{page.name} {slug_text(url).replace('-', ' ')}")
    print(f"  model:    {model.key if model else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
