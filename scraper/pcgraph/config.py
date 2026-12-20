"""Load config/shops.yaml and check it for mistakes."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ("gpu", "cpu", "ram", "ssd", "mb", "psu", "mac")
METHODS = ("listing", "sitemap", "search", "woocommerce", "saleecom", "shared", "archive", "products", "shopify", "pricelist")   # shared = feed_of   # archive = old prices only, never read
REGIONS = ("bd", "in", "ae", "sg", "my", "th", "intl", "used")   # used = second-hand shops in Bangladesh; ae/sg/my/th are the regional shops from issue #21


class ConfigError(Exception):
    pass


def load(root: Path = ROOT) -> tuple[dict, dict[str, dict]]:
    """Returns (settings, shops). Models are found automatically, so there is no product list."""
    settings = yaml.safe_load((root / "config" / "shops.yaml").read_text(encoding="utf-8")) or {}
    shops = settings.pop("shops", {}) or {}
    problems = []
    for shop_id, shop in shops.items():
        if shop.get("method") not in METHODS:
            problems.append(f"shop '{shop_id}': method must be one of {', '.join(METHODS)}")
        if shop.get("region") not in REGIONS:
            problems.append(f"shop '{shop_id}': region must be one of {', '.join(REGIONS)}")
        if shop.get("currency") not in ("BDT", "INR", "USD", "AED", "SGD", "MYR", "THB"):
            problems.append(f"shop '{shop_id}': currency must be BDT, INR, USD, AED, SGD, MYR or THB")
        if shop.get("method") == "archive":
            pass
        elif shop.get("method") == "search" and "{query}" not in str(shop.get("search_url", "")):
            problems.append(f"shop '{shop_id}': search_url needs {{query}}")
        elif shop.get("method") == "shopify":
            # A category is a collection handle, {handle, product_types} for
            # a mixed collection read through a type filter (Brightstar, the
            # Mac-only Apple resellers), or a list of either (several Mac
            # collections read as one category).
            for category, entry in (shop.get("categories") or {}).items():
                if category not in CATEGORIES:
                    problems.append(f"shop '{shop_id}': unknown category '{category}'")
                    continue
                entries = entry if isinstance(entry, list) else [entry]
                if not entries:
                    problems.append(f"shop '{shop_id}': {category} must be a collection handle")
                for item in entries:
                    if isinstance(item, dict):
                        if not item.get("handle"):
                            problems.append(f"shop '{shop_id}': {category} needs a collection handle")
                        types = item.get("product_types")
                        if not isinstance(types, list) or not types or not all(
                                isinstance(t, str) and t.strip() for t in types):
                            problems.append(
                                f"shop '{shop_id}': {category} product_types must be a non-empty list")
                    elif not isinstance(item, str) or not item.strip():
                        problems.append(f"shop '{shop_id}': {category} must be a collection handle")
            for category in shop.get("detail_categories") or []:
                if category not in CATEGORIES:
                    problems.append(f"shop '{shop_id}': unknown detail category '{category}'")
    if problems:
        raise ConfigError("Fix these in config/shops.yaml:\n  - " + "\n  - ".join(problems))
    return settings, shops
