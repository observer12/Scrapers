"""Load config/shops.yaml and check it for mistakes."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ("gpu", "cpu", "ram", "ssd", "mb", "psu", "mac")
METHODS = ("listing", "sitemap", "search", "woocommerce", "saleecom", "shared", "archive", "products", "shopify", "pricelist")   # shared = feed_of   # archive = old prices only, never read
REGIONS = ("bd", "in", "ae", "sg", "my", "th", "intl", "used", "au", "ca", "jp")   # used = second-hand shops in Bangladesh; ae/sg/my/th are the regional shops from issue #21; au/ca/jp are the Australia/Canada/Japan shops (2026-12-08)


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
        if shop.get("currency") not in ("BDT", "INR", "USD", "AED", "SGD", "MYR", "THB", "AUD", "CAD", "JPY"):
            problems.append(f"shop '{shop_id}': currency must be BDT, INR, USD, AED, SGD, MYR, THB, AUD, CAD or JPY")
        if shop.get("method") == "archive":
            pass
        elif shop.get("method") == "search" and "{query}" not in str(shop.get("search_url", "")):
            problems.append(f"shop '{shop_id}': search_url needs {{query}}")
    if problems:
        raise ConfigError("Fix these in config/shops.yaml:\n  - " + "\n  - ".join(problems))
    return settings, shops
