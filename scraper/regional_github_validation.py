"""Try one configured retailer without loading or publishing private price data."""
import contextlib
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from pcgraph import config
from pcgraph.http import Fetcher
from pcgraph.remote import shop_hosts
from pcgraph.sources import run_shop
from pcgraph.store import Store

shop_id = sys.argv[1]
settings, shops = config.load()
shop = dict(shops[shop_id])
if shop["method"] == "sitemap":
    shop["pages_per_day"] = min(shop["pages_per_day"], 60)
    shop["max_minutes"] = 4

fetcher = Fetcher(
    settings["user_agent"],
    delay=float(shop.get("delay_seconds", settings.get("delay_seconds", 1.5))),
    timeout=float(settings.get("timeout_seconds", 30)),
    engine=shop.get("engine", "requests"),
    allowed_hosts=shop_hosts(shop),
)
diagnostics = io.StringIO()
with TemporaryDirectory() as tmp, contextlib.redirect_stdout(diagnostics):
    result = run_shop(shop_id, shop, fetcher, Store(Path(tmp)), refresh_sitemaps=True)

offers = [item for item in result.items if item.model and item.in_stock and item.price > 0]
by_category = Counter(item.model.category for item in offers)
issue_text = "\n".join([*result.errors, diagnostics.getvalue()])
report = {
    "shop": shop_id,
    "requests": result.requests,
    "pages_read": result.pages_read,
    "recognised": len({item.model.key for item in result.items if item.model}),
    "priced_models": len({item.model.key for item in offers}),
    "offers_by_category": dict(by_category),
    "complete_categories": sorted(result.complete),
    "errors": len(result.errors),
    "http_errors": dict(Counter(re.findall(r"HTTP ([45]\d{2})", issue_text))),
    "robots_denials": issue_text.lower().count("robots.txt disallows"),
    "missing_categories": issue_text.lower().count("no products"),
    "currency": shop["currency"],
}
if offers:
    first = offers[0]
    url = urlsplit(first.url)
    report["example"] = {
        "model": first.model.key,
        "price": first.price,
        "url": f"{url.scheme}://{url.hostname}{url.path}",
    }
print("REGIONAL_RESULT " + json.dumps(report, sort_keys=True))
