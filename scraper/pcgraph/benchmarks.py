"""Performance scores for every CPU and GPU, for the site's value-for-money ratings.

Two public sources, both read once a month (workflow "Update benchmarks"):

  PassMark         CPU Mark and G3D Mark for nearly every CPU and GPU made. Used to rank
                   every model on one scale (PassMark itself publishes "score per dollar").
  Tom's Hardware   real-game results for current cards and chips: average fps at 1080p,
                   1440p and 4K Ultra (GPUs) and the gaming / single / multi-threaded scores
                   (CPUs, % of the fastest). Shown where available, with cost per frame.

Writes data/benchmarks.json:
  {"updated": "...", "sources": {...},
   "gpu": {"rtx-5060-8gb": {"passmark": 19876, "fps1080": 98.1, "fps1440": 72.5, "fps4k": 39.0}},
   "cpu": {"ryzen-5-7600": {"passmark": 27012, "gaming": 81.5, "single": 85.2, "multi": 40.1}}}

    python -m pcgraph.benchmarks                 # download and write
    python -m pcgraph.benchmarks --from-dir DIR  # use saved pages (1.html ... named by SOURCES order)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from . import config
from .http import Fetcher
from .models import recognize

PASSMARK_CPU = [f"https://www.cpubenchmark.net/{p}_cpus.html" for p in ("high_end", "mid_range", "midlow_range", "low_end")]
PASSMARK_GPU = [f"https://www.videocardbenchmark.net/{p}_gpus.html" for p in ("high_end", "mid_range", "midlow_range", "low_end")]
TOMS_GPU = "https://www.tomshardware.com/reviews/gpu-hierarchy,4388.html"
TOMS_CPU = "https://www.tomshardware.com/reviews/cpu-hierarchy,4312.html"
SOURCES = PASSMARK_CPU + PASSMARK_GPU + [TOMS_GPU, TOMS_CPU]


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def passmark_chart(pages: list[str]) -> dict[str, int]:
    """PassMark chart pages -> {name: score}. Each <li> reads 'name | (pct%) | score | price'."""
    out: dict[str, int] = {}
    for html in pages:
        for li in _soup(html).select("ul.chartlist li"):
            parts = [x.strip() for x in li.get_text("|", strip=True).split("|") if x.strip()]
            nums = [p for p in parts[1:] if re.fullmatch(r"[\d,]+", p)]
            if parts and nums:
                out.setdefault(parts[0], int(nums[0].replace(",", "")))
    return out


def gpu_chip(name: str) -> str:
    """'GeForce RTX 4060 Ti 8GB' / catalog id 'rtx-4060-ti-8gb' -> 'rtx-4060-ti' (memory size dropped:
    benchmark tables list a chip once, and the memory size changes little in these averages)."""
    s = name.lower()
    s = re.sub(r"\b(nvidia|geforce|amd|radeon|intel|graphics|\d+\s?gb)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return re.sub(r"-\d+gb$", "", s)


def _paren_number(text: str) -> float | None:
    m = re.search(r"\(([\d.]+)", text)
    return float(m.group(1)) if m else None


def toms_gpu(html: str) -> dict[str, dict]:
    """Rasterization table of the GPU hierarchy -> {chip: {fps1080, fps1440, fps4k}}."""
    tables = _soup(html).find_all("table")
    if not tables:
        return {}
    rows = tables[0].find_all("tr")
    head = [c.get_text(" ", strip=True).lower() for c in rows[0].find_all(["th", "td"])]
    names = {"1080p ultra": "fps1080", "1440p ultra": "fps1440", "4k ultra": "fps4k"}
    col = {key: next((i for i, h in enumerate(head) if h.startswith(label)), None) for label, key in names.items()}
    out: dict[str, dict] = {}
    for r in rows[1:]:
        cells = [c.get_text(" ", strip=True) for c in r.find_all(["th", "td"])]
        if not cells:
            continue
        vals = {k: _paren_number(cells[i]) for k, i in col.items() if i is not None and i < len(cells)}
        vals = {k: v for k, v in vals.items() if v}
        out.setdefault(gpu_chip(cells[0]), vals)
    return out


def toms_cpu(html: str) -> dict[str, dict]:
    """Gaming, single- and multi-threaded tables of the CPU hierarchy -> {name: {gaming, single, multi}}."""
    tables = _soup(html).find_all("table")
    out: dict[str, dict] = {}
    for kind, idx, col in (("gaming", 0, 2), ("single", 1, 1), ("multi", 2, 1)):
        if idx >= len(tables):
            continue
        for r in tables[idx].find_all("tr")[1:]:
            cells = [c.get_text(" ", strip=True) for c in r.find_all(["th", "td"])]
            if len(cells) <= col:
                continue
            m = re.search(r"[\d.]+", cells[col])
            name = re.sub(r"\s*\(\$.*?\)", "", cells[0])
            if m:
                out.setdefault(name, {})[kind] = float(m.group())
    return out


def build(pages: dict[str, str], catalog: dict[str, dict]) -> dict:
    """Map every source to the catalog's model ids."""
    gpus = [k for k, v in catalog.items() if v.get("category") == "gpu"]
    cpus = [k for k, v in catalog.items() if v.get("category") == "cpu"]
    result = {"gpu": {}, "cpu": {}}

    pm_cpu = passmark_chart([pages[u] for u in PASSMARK_CPU if u in pages])
    for name, score in pm_cpu.items():
        m = recognize(f"{name} processor", "cpu")
        if m and m.key in cpus:
            cur = result["cpu"].setdefault(m.key, {})
            cur["passmark"] = max(cur.get("passmark", 0), score)

    pm_gpu = passmark_chart([pages[u] for u in PASSMARK_GPU if u in pages])
    by_chip: dict[str, int] = {}
    for name, score in pm_gpu.items():
        by_chip.setdefault(gpu_chip(name), score)
    toms_g = toms_gpu(pages.get(TOMS_GPU, ""))
    for key in gpus:
        chip = gpu_chip(key)
        row = {}
        if chip in by_chip:
            row["passmark"] = by_chip[chip]
        row.update(toms_g.get(chip, {}))
        if row:
            result["gpu"][key] = row

    for name, scores in toms_cpu(pages.get(TOMS_CPU, "")).items():
        m = recognize(f"{name} processor", "cpu")
        if m and m.key in cpus:
            result["cpu"].setdefault(m.key, {}).update(scores)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-dir", help="saved pages named 1.html, 2.html ... in SOURCES order")
    args = ap.parse_args(argv)
    settings, _ = config.load()
    pages: dict[str, str] = {}
    if args.from_dir:
        for i, url in enumerate(SOURCES, 1):
            f = Path(args.from_dir) / f"{i}.html"
            if f.exists():
                pages[url] = f.read_text(encoding="utf-8", errors="ignore")
    else:
        fetcher = Fetcher(settings.get("user_agent", "pc-graph-tracker/1.0"), delay=3, engine="browser")
        for url in SOURCES:
            try:
                pages[url] = fetcher.get(url)
                print(f"read {url}", flush=True)
            except Exception as exc:
                print(f"could not read {url}: {exc}", file=sys.stderr)

    data_dir = config.ROOT / "data"
    catalog = json.loads((data_dir / "catalog.json").read_text(encoding="utf-8"))
    result = build(pages, catalog)
    if len(result["gpu"]) < 10 or len(result["cpu"]) < 10:
        print(f"too few scores ({len(result['gpu'])} GPUs, {len(result['cpu'])} CPUs): keeping the old file",
              file=sys.stderr)
        return 1
    out = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {
            "passmark_cpu": "https://www.cpubenchmark.net/", "passmark_gpu": "https://www.videocardbenchmark.net/",
            "toms_gpu": TOMS_GPU, "toms_cpu": TOMS_CPU,
        },
        **result,
    }
    (data_dir / "benchmarks.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    known = {c: sum(1 for v in json.loads((data_dir / "catalog.json").read_text()).values() if v.get("category") == c)
             for c in ("gpu", "cpu")}
    print(f"benchmarks: {len(result['gpu'])} of {known['gpu']} GPUs, {len(result['cpu'])} of {known['cpu']} CPUs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
