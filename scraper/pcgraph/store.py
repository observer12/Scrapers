"""Read and write the JSON files in the data/ folder (the "database").

data/
  meta.json            shops and models, for the website
  catalog.json         every model ever seen in a Bangladeshi shop (found automatically)
  fx.json              exchange rates per day
  status.json          how the last run went, per shop
  history/<id>.json    one file per model:
                         days:   {"2026-10-15": {"startech": 65000, "amazon": 299.99}}   cheapest per shop
                         latest: {"startech": {"price", "url", "title", "seen"}}          cheapest per shop
                         offers: [{"shop", "title", "url", "price", "seen"}]              every version
  discovered/<shop>.json  sitemap part pages (refreshed weekly) / when each model was last searched
  pages/<shop>.json    last price seen on each product page of sitemap shops
  listings/<yyyy>/<mm>/<dd>/<shop>.json.gz
                       every GPU/CPU/RAM/SSD listing read that day, matched to a model or not,
                       in stock or not: [{"c": category, "t": title, "p": price, "s": in stock,
                       "u": link, "m": model id or null}]  (gzip; read with zcat or Python's gzip)
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


class Store:
    def __init__(self, data_dir: Path, *, write_caches: bool = True):
        self.dir = data_dir
        self.write_caches = write_caches

    # ---- prices
    def history(self, pid: str) -> dict:
        data = _read(self.dir / "history" / f"{pid}.json", {})
        data.setdefault("id", pid)
        data.setdefault("days", {})
        data.setdefault("latest", {})
        return data

    def save_history(self, pid: str, data: dict) -> None:
        _write(self.dir / "history" / f"{pid}.json", data)

    def has_history(self, pid: str) -> bool:
        return (self.dir / "history" / f"{pid}.json").exists()

    # ---- automatic catalog of models
    def catalog(self) -> dict:
        return _read(self.dir / "catalog.json", {})

    def save_catalog(self, data: dict) -> None:
        _write(self.dir / "catalog.json", data)

    # ---- last state of each product page (sitemap shops)
    def pages(self, shop_id: str) -> dict:
        path = self.dir / "pages" / f"{shop_id}.json"
        out = {}
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    out[row.pop("u")] = row
        except (FileNotFoundError, ValueError):
            pass
        return out

    def save_pages(self, shop_id: str, data: dict) -> None:
        if not self.write_caches:
            return
        path = self.dir / "pages" / f"{shop_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # one page per line keeps the daily git diff small
        lines = [json.dumps({"u": u, **v}, ensure_ascii=False, sort_keys=True) for u, v in sorted(data.items())]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---- exchange rates
    def fx(self) -> dict:
        return _read(self.dir / "fx.json", {})

    def write_fx(self, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.dir, delete=False) as file:
            temporary = Path(file.name)
        try:
            _write(temporary, data)
            temporary.replace(self.dir / "fx.json")
        finally:
            temporary.unlink(missing_ok=True)

    def latest_fx(self) -> dict | None:
        data = self.fx()
        return data[max(data)] if data else None

    # ---- sitemap discovery cache
    def discovered(self, shop_id: str) -> dict:
        return _read(self.dir / "discovered" / f"{shop_id}.json", {})

    def save_discovered(self, shop_id: str, data: dict) -> None:
        if not self.write_caches:
            return
        _write(self.dir / "discovered" / f"{shop_id}.json", data)

    # ---- site metadata
    def write_meta(self, shops: dict, products: list[dict], run_at: str) -> None:
        _write(self.dir / "meta.json", {
            "updated": run_at,
            "shops": {
                sid: {k: s[k] for k in ("name", "region", "currency", "home") if k in s}
                for sid, s in shops.items()
            },
            "products": products,
        })

    def status(self) -> dict:
        return _read(self.dir / "status.json", {})

    def save_listings(self, day: str, shop_id: str, rows: list[dict]) -> Path:
        """Every listing read today for one shop (a later run on the same day replaces it)."""
        y, m, d = day.split("-")
        path = self.dir / "listings" / y / m / d / f"{shop_id}.json.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        unique = {(r.get("u"), r.get("c")): r for r in rows}           # same page found twice -> once
        ordered = sorted(unique.values(), key=lambda r: (r.get("c") or "", r.get("t") or "", r.get("u") or ""))
        body = json.dumps(ordered, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with open(path, "wb") as fh:                                    # mtime=0: same data, same file
            with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
                gz.write(body)
        return path

    def write_status(self, status: dict) -> None:
        _write(self.dir / "status.json", status)
