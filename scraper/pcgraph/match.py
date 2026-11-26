"""Decide whether a shop's listing is the product we track.

Shops write the same part in many ways: "RTX5060", "rtx-5060", "RTX 5060 8G",
"GeForce RTX 5060 8 GB". Everything is turned into a list of simple words
("tokens") first, then compared against the include/exclude words in
config/products.yaml.
"""

from __future__ import annotations

import re

# Words that always disqualify a listing in a category, on top of the
# product's own "exclude" list (laptops, prebuilt PCs, combos...).
CATEGORY_EXCLUDES: dict[str, set[str]] = {
    "gpu": {"laptop", "notebook", "desktop", "pc", "prebuilt", "combo"},
    "cpu": {"laptop", "notebook", "desktop", "pc", "combo", "motherboard", "mobo"},
    "ram": {"laptop", "notebook", "sodimm", "so", "server", "ecc", "rdimm"},
    "ssd": {"external", "portable", "enclosure", "usb"},
}


def tokens(text: str) -> list[str]:
    """Turn a product name or URL slug into normalised words."""
    t = text.lower().replace("™", "").replace("®", "")
    # memory speeds: "6000MHz", "6000 MT/s" -> "6000"
    t = re.sub(r"(\d+)\s*(?:mhz|mt/s|mts|mt)\b", r"\1", t)
    # sizes: "8 GB" -> "8gb", "1 TB" -> "1tb", "8G" -> "8gb"
    t = re.sub(r"\b(\d{1,4})\s*(gb|tb)\b", r"\1\2", t)
    t = re.sub(r"\b(\d{1,3})\s*g\b", r"\1gb", t)
    # "RTX5060" -> "rtx 5060", "RX9070" -> "rx 9070"
    t = re.sub(r"\b(rtx|gtx|rx|arc)(\d)", r"\1 \2", t)
    # "5060Ti" -> "5060 ti", "9070XT" -> "9070 xt"
    t = re.sub(r"(\d)(ti|xtx|xt|super)\b", r"\1 \2", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return t.split()


def _term_present(term: str, words: set[str]) -> bool:
    """A term may be "a|b" (either word) and may itself be several words."""
    for alternative in str(term).split("|"):
        needed = tokens(alternative)
        if needed and all(w in words for w in needed):
            return True
    return False


def is_match(product: dict, text: str) -> bool:
    """True when `text` (a listing name or URL slug) is this product."""
    words = set(tokens(text))
    if not words:
        return False
    for term in product.get("include", []):
        if not _term_present(term, words):
            return False
    excluded = set(CATEGORY_EXCLUDES.get(product.get("category", ""), set()))
    for term in product.get("exclude", []) or []:
        excluded.update(tokens(str(term)))
    return not (excluded & words)


def slug_text(url: str) -> str:
    """The last part of a product URL, e.g. ".../asus-rtx-5060-8gb" -> "asus-rtx-5060-8gb"."""
    path = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    last = path.rsplit("/", 1)[-1]
    return re.sub(r"\.(html?|php)$", "", last)
