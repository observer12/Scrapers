"""Quality tiers (S / A / B / C / D) for every power supply and motherboard the site tracks.

  Power supplies  the community PSU tier list at cultists.network ("PSU Tier List" by Luke
                  Savenije et al., CC BY-NC-SA 4.0). Its tiers A-F are based on reviews
                  (protections, ripple, voltage regulation, components). Mapped to ours:
                      A + 10-year warranty -> S      A -> A      B -> B
                      C, D -> C (low-power builds)   E, F -> D (avoid)
                  A unit the list doesn't rate gets a cautious estimate from facts (never
                  above B, never picked): no 80 Plus rating -> D (the list's own rule),
                  Bronze/White -> C, Silver+ from a maker with A/B units on the list -> B, else C.
  Motherboards    estimated from the chipset and the board line (config/tiers.yaml).

Anything in config/tiers.yaml "overrides" wins. Writes data/tiers.json:
  {"updated": ..., "sources": ..., "models": {"corsair-rm850e": {"tier": "A", "reason": "...",
   "basis": "list", "list_tier": "A", "specs": {"watts": 850, "rating": "Gold", ...}}}}

    python -m pcgraph.tiers                    # rate every model in data/catalog.json
    python -m pcgraph.tiers --update-list      # download the PSU tier list first (monthly)
    python -m pcgraph.tiers --list-file x.csv  # use a saved copy of the list
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import config
from .models import CHIPSETS, mb_parts, psu_modular, psu_rating, psu_tokens

SHEET_ID = "1eL0893Ramlwk6E3s3uSvH1_juom7SMG5SCNzP2Uov8w"
SHEET_GID = "1529225916"          # the "Units Index" tab
SHEET_CSV = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={SHEET_GID}"
PSU_LIST_PAGE = "https://cultists.network/140/psu-tier-list/"
PSU_LIST_CREDIT = "PSU Tier List by Luke Savenije et al. (cultists.network), CC BY-NC-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"

TIERS = ("S", "A", "B", "C", "D")
TIER_MEANING = {
    "psu": {
        "S": "Top-end unit: excellent voltage stability, every protection, high-grade parts, 10+ year warranty.",
        "A": "High quality with full protections. Safe for any gaming build.",
        "B": "Solid mid-range unit with the essential protections. Fine for mid-range builds.",
        "C": "Budget unit: only for low-power builds without a strong graphics card.",
        "D": "Avoid: missing protections, poor test results or no certification.",
    },
    "mb": {
        "S": "Handles flagship CPUs ({top}) under full load or overclocked.",
        "A": "Runs high-end CPUs ({high}) at stock without throttling.",
        "B": "Handles mid-range CPUs ({mid}) comfortably.",
        "C": "Entry-level CPUs only ({entry}).",
        "D": "Avoid: an outdated platform or power delivery that throttles even mid-range CPUs.",
    },
}
CPU_NAMES = {  # which processors the board tiers mean, per platform
    "amd": {"top": "Ryzen 9", "high": "Ryzen 7", "mid": "Ryzen 5", "entry": "65 W chips such as Ryzen 5 non-X"},
    "LGA1851": {"top": "Core Ultra 9", "high": "Core Ultra 7", "mid": "Core Ultra 5", "entry": "Core Ultra 5 non-K"},
    "intel": {"top": "Core i9", "high": "Core i7", "mid": "Core i5", "entry": "Core i3 and Core i5 non-K"},
}


def mb_meaning(tier: str, socket: str | None) -> str:
    names = CPU_NAMES["amd" if (socket or "").startswith(("AM", "s")) else
                      "LGA1851" if socket == "LGA1851" else "intel"]
    return TIER_MEANING["mb"][tier].format(**names)


LIST_TIER_MEANING = {
    "A": "High-end", "B": "Mid-range", "C": "Low-end", "D": "Only for builds without a graphics card",
    "E": "Avoid", "F": "Replace immediately",
}


# ------------------------------------------------------------------ the PSU tier list

def _norm_brand(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


BRAND_ALIASES = {"xpg": ["xpg", "adataxpg"], "deepcool": ["deepcool", "gamerstorm"], "fsp": ["fsp", "fortron"],
                 "bequiet": ["bequiet"], "1stplayer": ["1stplayer"], "cwt": ["cwt", "channelwelltechnology"]}


def parse_psu_list(text: str) -> list[dict]:
    """The "Units Index" tab as rows. Blank cells repeat the row above (brand, line, sub-line...)."""
    rows = list(csv.reader(io.StringIO(text)))
    out: list[dict] = []
    brand = line = sub = variant = eff = warranty = ""
    for r in rows[3:]:
        r = (r + [""] * 12)[:12]
        b, ln, sb, var, ef, form, tier, watts, part, _temp, warr, _year = (c.replace("\n", " ").strip() for c in r)
        if b:
            brand, line, sub, variant, eff, warranty = b, "", "", "", "", ""
        if ln:
            line, sub, variant, eff, warranty = ln, "", "", "", ""
        if sb:
            sub, variant = sb, ""
        if var:
            variant = var
        if ef:
            eff = ef
        if warr:
            warranty = warr
        if not brand or not line or line.lower().startswith("see "):
            continue
        out.append({"brand": brand, "line": line, "sub": sub, "variant": variant, "eff": eff, "form": form,
                    "tier": tier, "watts": watts, "part": part, "warranty": warranty})
    return out


_EFF = {"G": "Gold", "B": "Bronze", "P": "Platinum", "T": "Titanium", "S": "Silver", "W": "80 Plus", "N": None}
_VERSION = re.compile(r"^(?:v\d{1,2}|ii|iii|iv|x2|x3|mk\d|mkii)$")
_SOFT = re.compile(r"^(?:\d{4}|19\d\d|20\d\d|black|white|snow|ice|grey|gray|orange|green|yellow|teal|purple|blue|red|"
                   r"label|green-label|grey-label|gray-label|orange-label|black-label|old|new|builder|professional|"
                   r"profess-|ional|edition|-|china|.*\(.*|\[.*|plus|non|semi|full|fm|mod\.?|atx|\d+\.\d+|80\+?|"
                   r"oem|rev\.?|aura|argb|rgb|anniversary|ed\.?|30th|i)$")
_MODULAR = {"modular": "Fully modular", "non-modular": "Non-modular", "nonmodular": "Non-modular",
            "semi-modular": "Semi-modular", "semimodular": "Semi-modular", "fm": "Fully modular"}
_FILLER = {"gaming", "series", "psu", "power", "supply", "the", "&", "and", "/", "-", "edition"}


def _alts(text: str) -> list[list[str]]:
    """'Earthwatts (EA)' -> [['earthwatts'], ['ea']];  'RM-x' -> [['rmx']];  'Steampunk / SP' -> two."""
    text = text.lower()
    inside = re.findall(r"[\[(]([^\])]+)[\])]", text)
    main = re.sub(r"[\[(][^\])]*[\])]", " ", text)
    alts = []
    for chunk in [*main.split(" / "), *inside]:
        toks = [re.sub(r"-", "", w) for w in chunk.split() if w not in _FILLER]
        toks = [w for w in toks if w]
        if toks:
            alts.append(toks)
    return alts


def _tokens(text: str) -> list[str]:
    return [t for alt in _alts(text)[:1] for t in alt] if text else []


def _watts_ok(spec: str, watts: int) -> bool:
    s = spec.lower().replace(" ", "").replace("?", "")
    if not s or s in ("tbd", "???"):
        return True
    m = re.fullmatch(r"(<=|>=)(\d{3,4})w?", s)
    if m:
        n = int(m.group(2))
        return watts <= n if m.group(1) == "<=" else watts >= n
    m = re.fullmatch(r"(\d{3,4})-(\d{3,4})w?", s)
    if m:
        return int(m.group(1)) <= watts <= int(m.group(2))
    if "x" in s:   # "X50W" = any 450/550/650..., "X00W" = any round hundred
        pat = s.rstrip("w").replace("x", r"\d")
        return bool(re.fullmatch(pat, str(watts)))
    nums = [int(n) for n in re.findall(r"\d{3,4}", s)]
    return not nums or watts in nums


def _list_tier(code: str) -> tuple[str, str] | None:
    """'A*' -> ('A', 'speculative position');  'X', 'N', '' -> None (not tiered)."""
    m = re.fullmatch(r"([A-F])([+\-*]?)", code.strip())
    if not m:
        return None
    note = {"*": "speculative position, few reviews", "-": "low priority: minor issues"}.get(m.group(2), "")
    return m.group(1), note


def _product_tokens(words: list[str], watts: int) -> tuple[set[str], set[str]]:
    exact = set(words)
    stripped = set()
    for w in words:
        if str(watts) in w and w != str(watts):
            s = w.replace(str(watts), "", 1)
            if s:
                stripped.add(s)
        if "-" in w:
            exact.add(w.replace("-", ""))
    return exact | stripped, stripped


def match_psu(brand: str, words: list[str], rating: str | None, watts: int, modular: str | None,
              rows: list[dict]) -> tuple[list[dict], bool]:
    """Rows of the tier list that describe this unit (best match first), and whether the brand is listed."""
    keys = BRAND_ALIASES.get(_norm_brand(brand), [_norm_brand(brand)])
    mine = [r for r in rows if _norm_brand(r["brand"]) in keys]
    if not mine:
        return [], False
    tokens, stripped = _product_tokens(words, watts)
    versions = {w for w in tokens if _VERSION.match(w)}
    sfx = any(w.startswith("sfx") for w in tokens)
    scored = []
    for r in mine:
        # 1. the line must be named in the product
        line_score = 0
        for alt in _alts(r["line"]):
            if all(t in tokens for t in alt):
                line_score = max(line_score, 2 * len(alt))
            elif len(alt) == 1 and any(s.startswith(alt[0]) and len(s) - len(alt[0]) <= 1 for s in stripped):
                line_score = max(line_score, 1)
        if not line_score:
            continue
        # 2. sub-line and variant must not contradict it
        score, ok = line_score, True
        row_versions = {t for t in _tokens(r["line"]) if _VERSION.match(t)}
        for field in ("sub", "variant"):
            for t in _tokens(r[field]):
                if t in ("gold", "bronze", "platinum", "titanium", "silver"):
                    if rating and rating.lower() != t:
                        ok = False
                    elif rating:
                        score += 1
                elif _VERSION.match(t):
                    row_versions.add(t)
                elif t in _MODULAR:
                    if modular and modular != _MODULAR[t]:
                        ok = False
                    elif modular:
                        score += 1
                elif t in tokens:
                    score += 1
                elif _SOFT.match(t):
                    continue
                else:
                    ok = False      # names a sub-line this product doesn't have ("Shift", "Loki", "SE")
        if not ok or (versions and row_versions != versions):
            continue    # a title without a version ("NZXT C750") may be any version: the lower rating wins
        eff = _EFF.get(r["eff"][:1].upper()) if r["eff"] else None
        if rating and eff and eff != rating:
            continue
        named = any(t in ("gold", "platinum", "titanium") for f in ("line", "sub", "variant") for t in _tokens(r[f]))
        if rating in ("Gold", "Platinum", "Titanium") and not eff and not named:
            continue    # an old line with the same name ("Elite") is not this Gold unit
        if not _watts_ok(r["watts"], watts):
            continue
        form = r["form"].lower()
        if form and (form.startswith("sfx") != sfx):
            continue
        scored.append((score, r))
    if not scored:
        return [], True
    best = max(s for s, _ in scored)
    return [r for s, r in scored if s == best], True


def _warranty_years(r: dict) -> int | None:
    m = re.match(r"\d+", r.get("warranty") or "")
    return int(m.group()) if m else None


def rate_psu(name: str, titles: list[str], rows: list[dict]) -> dict:
    parts = next((p for p in (psu_tokens(t) for t in [name] + titles) if p), None)
    specs = psu_specs(name, titles)
    if not parts:
        return {"tier": None, "reason": "Could not read this unit's line from its name.", "basis": "none", "specs": specs}
    brand, words, rating, watts = parts
    rating = specs.get("rating") or rating
    found, listed_brand = match_psu(brand, words, rating, watts, specs.get("modular"), rows)
    tiered = [(r, _list_tier(r["tier"])) for r in found]
    tiered = [(r, t) for r, t in tiered if t]
    if tiered:
        order = "ABCDEF"
        r, (letter, note) = max(tiered, key=lambda x: order.index(x[1][0]))   # several versions: the lower one
        others = sorted({t[0] for _, t in tiered}, key=order.index)
        warranty = _warranty_years(r)
        ours = {"A": "A", "B": "B", "C": "C", "D": "C", "E": "D", "F": "D"}[letter]
        if letter == "A" and warranty and warranty >= 10:
            ours = "S"
        bits = [f"Tier {letter} ({LIST_TIER_MEANING[letter].lower()}) on the PSU tier list"]
        if note:
            bits[0] += f", {note}"
        line = " ".join(x for x in (r["brand"], r["line"], r["sub"], r["variant"]) if x and x != "-")
        bits.append(f"listed as {line}" + (f" {r['watts']}" if r["watts"] else ""))
        if warranty:
            bits.append(f"{warranty}-year warranty")
        if len(others) > 1:
            bits.append(f"versions of this line are rated {' to '.join([others[0], others[-1]])}; the lower rating is shown")
        if warranty:
            specs.setdefault("warranty", warranty)
        return {"tier": ours, "reason": "; ".join(bits) + ".", "basis": "list", "list_tier": r["tier"],
                "specs": specs}
    return estimate_psu(brand, specs, rows, on_list=bool(found))


def estimate_psu(brand: str, specs: dict, rows: list[dict], on_list: bool = False) -> dict:
    """A cautious tier for a unit the list doesn't rate, from facts only: its efficiency rating and
    whether its maker has well-rated units on the list. Never above B; never used for picks."""
    rating = specs.get("rating")
    where = ("On the PSU tier list, but not tiered there yet" if on_list else "Not on the PSU tier list yet")
    keys = BRAND_ALIASES.get(_norm_brand(brand), [_norm_brand(brand)])
    good_maker = any(_norm_brand(r["brand"]) in keys and (_list_tier(r["tier"]) or ("F",))[0] in "AB" for r in rows)
    if not rating and good_maker:
        return {"tier": "C", "reason": f"Estimate: {where.lower()}, and the shops don't state its efficiency rating. "
                                       "Rated cautiously until it is reviewed.", "basis": "estimate", "specs": specs}
    if not rating:
        return {"tier": "D", "reason": f"{where}, and no 80 Plus or Cybenetics efficiency rating. The tier list "
                                       "puts uncertified units in its \"avoid\" tier.", "basis": "rule", "specs": specs}
    if rating in ("Silver", "Gold", "Platinum", "Titanium") and good_maker:
        tier, why = "B", f"80 Plus {rating}, from a maker with A- or B-tier units on the list"
    elif rating in ("Silver", "Gold", "Platinum", "Titanium"):
        tier, why = "C", f"80 Plus {rating}, but its maker has no well-rated units on the list"
    else:
        tier, why = "C", f"{rating if rating == '80 Plus' else '80 Plus ' + rating} efficiency, typical of budget units"
    return {"tier": tier, "reason": f"Estimate: {where.lower()}. {why}. Rated cautiously until it is reviewed.",
            "basis": "estimate", "specs": specs}


def psu_specs(name: str, titles: list[str]) -> dict:
    def common(values):
        values = [v for v in values if v]
        return Counter(values).most_common(1)[0][0] if values else None
    every = titles + [name]
    parts = [psu_tokens(t) for t in every]
    specs = {
        "watts": common([p[3] for p in parts if p]),
        "rating": common([psu_rating(t) for t in every]),
        "modular": common([psu_modular(t) for t in every]),
        "form": "SFX" if any(re.search(r"\bsfx\b", t, re.I) for t in every) else "ATX",
    }
    return {k: v for k, v in specs.items() if v}


# ------------------------------------------------------------------ motherboards

def mb_specs(name: str, titles: list[str]) -> dict:
    parts = [p for p in (mb_parts(t) for t in titles + [name]) if p]
    if not parts:
        return {}
    p = parts[-1]      # the model name itself, cleaned
    def common(key):
        values = [x[key] for x in parts if x.get(key)]
        return Counter(values).most_common(1)[0][0] if values else None
    specs = {"chipset": p["chipset"], "socket": p["socket"], "memory": common("memory") or p["memory"],
             "form": common("form"), "wifi": any(x["wifi"] for x in parts)}
    return {k: v for k, v in specs.items() if v is not None}


def rate_mb(name: str, titles: list[str], rules: dict) -> dict:
    specs = mb_specs(name, titles)
    chip = (specs.get("chipset") or "").lower()
    if not chip:
        return {"tier": None, "reason": "Could not read the chipset from this board's name.", "basis": "none",
                "specs": specs}
    classes = rules.get("chipsets", {})
    cls = next((c for c, chips in classes.items() if chip in chips), "entry")
    label = {"high": "high-end", "mid": "mid-range", "entry": "entry-level"}.get(cls, cls)
    if cls == "avoid":
        why = ("an outdated DDR3-era platform" if CHIPSETS.get(chip, ("", ""))[1] == "DDR3"
               else "not a real Intel chipset (a rebadged older board)")
        return {"tier": "D", "reason": f"{chip.upper()} is {why}: new CPUs and memory for it are no longer made.",
                "basis": "estimate", "specs": specs}
    low = name.lower()
    brand = name.split()[0]
    for line in rules.get("lines", []):
        if "brands" in line and brand not in line["brands"]:
            continue
        if "match" in line and not re.search(line["match"], low):
            continue
        tier = line.get(cls)
        if tier not in TIERS:
            continue
        what = ("a little-known brand without published power-delivery tests" if "brands" in line
                else f"{line['name']} board line")
        article = "an" if label[0] in "aeiou" else "a"
        reason = f"{chip.upper()} is {article} {label} chipset; {what}. {mb_meaning(tier, specs.get('socket'))}"
        if specs.get("socket") in ("AM4", "LGA1200", "LGA1151"):
            reason += f" Older platform ({specs['socket']})."
        return {"tier": tier, "reason": reason, "basis": "estimate", "line": line["name"], "specs": specs}
    return {"tier": None, "reason": "No rule matched this board.", "basis": "none", "specs": specs}


# ------------------------------------------------------------------ everything

def load_rules(root: Path = config.ROOT) -> dict:
    f = root / "config" / "tiers.yaml"
    return yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}


def rate_all(data_dir: Path, rules: dict | None = None, psu_rows: list[dict] | None = None) -> dict:
    rules = rules if rules is not None else load_rules(data_dir.parent)
    if psu_rows is None:
        f = data_dir / "psu_tierlist.json"
        psu_rows = json.loads(f.read_text(encoding="utf-8")).get("rows", []) if f.exists() else []
    catalog = json.loads((data_dir / "catalog.json").read_text(encoding="utf-8"))
    models = {}
    for key, entry in sorted(catalog.items()):
        cat = entry.get("category")
        if cat not in ("psu", "mb"):
            continue
        titles = []
        h = data_dir / "history" / f"{key}.json"
        if h.exists():
            hist = json.loads(h.read_text(encoding="utf-8"))
            titles = [o.get("title", "") for o in hist.get("offers", []) if o.get("title")]
        if cat == "psu":
            rated = rate_psu(entry["name"], titles, psu_rows)
            manual = (rules.get("psu") or {}).get("overrides") or {}
        else:
            rated = rate_mb(entry["name"], titles, rules.get("motherboard") or {})
            manual = (rules.get("motherboard") or {}).get("overrides") or {}
        if key in manual and manual[key].get("tier") in TIERS:
            rated.update({"tier": manual[key]["tier"], "reason": manual[key].get("reason", "Rated by hand."),
                          "basis": "manual"})
        models[key] = rated
    return {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meaning": {"psu": TIER_MEANING["psu"],
                    "mb": {t: TIER_MEANING["mb"][t].replace(" ({top})", "").replace(" ({high})", "")
                           .replace(" ({mid})", "").replace(" ({entry})", "") for t in TIERS}},
        "sources": {"psu": {"name": PSU_LIST_CREDIT, "url": PSU_LIST_PAGE, "license": LICENSE_URL,
                            "rows": len(psu_rows)},
                    "mb": {"name": "PC Graph estimate from chipset and board line (config/tiers.yaml)"}},
        "models": models,
    }


def write(data_dir: Path, result: dict) -> None:
    (data_dir / "tiers.json").write_text(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                                         encoding="utf-8")


def update_list(data_dir: Path, text: str) -> int:
    rows = parse_psu_list(text)
    if len(rows) < 500:
        raise ValueError(f"only {len(rows)} rows: the sheet layout may have changed")
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": PSU_LIST_PAGE,
           "sheet": SHEET_CSV, "credit": PSU_LIST_CREDIT, "license": LICENSE_URL,
           "note": "Adapted from the PSU Tier List; shared under the same license (CC BY-NC-SA 4.0).",
           "rows": rows}
    (data_dir / "psu_tierlist.json").write_text(json.dumps(out, indent=0, ensure_ascii=False) + "\n", encoding="utf-8")
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--update-list", action="store_true", help="download the PSU tier list first")
    ap.add_argument("--list-file", help="read the PSU tier list from this CSV file")
    args = ap.parse_args(argv)
    data_dir = config.ROOT / "data"
    if args.list_file or args.update_list:
        if args.list_file:
            text = Path(args.list_file).read_text(encoding="utf-8")
        else:
            from .http import Fetcher
            settings, _ = config.load()
            text = Fetcher(settings.get("user_agent", "pc-graph-tracker/1.0"), delay=1).get(SHEET_CSV)
        try:
            print(f"PSU tier list: {update_list(data_dir, text)} rows")
        except ValueError as exc:
            print(f"PSU tier list not updated: {exc}", file=sys.stderr)
            return 1
    result = rate_all(data_dir)
    write(data_dir, result)
    counts = Counter((v.get("specs") and k and v.get("tier")) or "unrated" for k, v in result["models"].items())
    print(f"tiers: {len(result['models'])} models rated: {dict(sorted(counts.items()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
