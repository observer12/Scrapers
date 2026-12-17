"""Work out which model a shop listing is, from its title (and URL slug).

Every shop writes the same part differently. This turns a title such as
"MSI GeForce RTX 5060 Ti 16G SHADOW 2X OC PLUS 16GB GDDR7 Graphics Card"
into a model the site tracks: key "rtx-5060-ti-16gb", name "GeForce RTX 5060 Ti 16GB".

One model = one page on the site. Brand versions (ASUS, MSI, Zotac...) of the same
model are grouped together and listed as separate offers on that page.

  GPU  chip + memory             GeForce RTX 5060 Ti 16GB, Radeon RX 9070 XT 16GB, Arc B580 12GB
  CPU  exact processor           Core i5-14400F, Core Ultra 5 245K, Ryzen 7 9800X3D
  RAM  type + size + speed       DDR5 32GB 6000MHz (desktop) / DDR4 8GB 3200MHz Laptop
  SSD  brand + series + size     Samsung 990 Pro 1TB, Kingston NV3 1TB
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CATEGORIES = ("gpu", "cpu", "ram", "ssd", "mb", "psu", "mac")


@dataclass(frozen=True)
class Model:
    key: str
    name: str
    category: str
    rank: float = 0.0   # rough order inside a category (higher = more powerful / bigger)


# ------------------------------------------------------------------ text helpers

def clean(text: str) -> str:
    t = text.lower()
    t = t.replace("™", " ").replace("®", " ").replace("_", " ").replace("–", "-")
    t = re.sub(r"(\d)(ti|xtx|xt|super|gre)(?![a-z])", r"\1 \2", t)   # "9070XT" -> "9070 xt"
    t = re.sub(r"\s+", " ", t)
    return f" {t.strip()} "


def _has(t: str, *words: str) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", t) for w in words)


def slugify(*parts: str) -> str:
    s = "-".join(p for p in parts if p)
    s = re.sub(r"[^a-z0-9]+", "-", s.lower())
    return s.strip("-")


# Words that mean "this is not a bare component" (laptops, PCs, accessories...)
NOT_A_PART = (
    "laptop", "notebook", "macbook", "chromebook", "all in one", "all-in-one", "aio pc", "mini pc",
    "desktop pc", "gaming pc", "brand pc", "prebuilt", "pre-built", "workstation pc", "tablet",
    "monitor", "motherboard", "combo", "bundle", "server", "nas", "console", "handheld",
)
NOT_A_GPU = ("bracket", "holder", "riser", "backplate", "water block", "waterblock", "support stand",
             "anti sag", "anti-sag", "cable", "extension", "thermal pad", "fan for", "replacement fan",
             "dock", "enclosure", "egpu", "power supply", "psu")


def _blocked(t: str, extra: tuple[str, ...] = (), base: tuple[str, ...] = NOT_A_PART) -> bool:
    return any(_has(t, w) for w in base + extra)


# SSD titles often say "for laptop, desktop, PS5 and handheld consoles": only whole machines count
NOT_AN_SSD_BASE = ("laptop", "notebook", "macbook", "chromebook", "all in one", "all-in-one", "mini pc",
                   "desktop pc", "gaming pc", "brand pc", "prebuilt", "tablet", "monitor", "motherboard",
                   "combo", "bundle")


# ------------------------------------------------------------------ GPU

GPU_VRAM_SIZES = {2, 3, 4, 6, 8, 10, 11, 12, 16, 20, 24, 32, 48}
# memory when a listing does not say (only chips sold with a single size)
DEFAULT_VRAM = {
    "rtx 5090": 32, "rtx 5080": 16, "rtx 5070 ti": 16, "rtx 5070": 12, "rtx 5060": 8, "rtx 5050": 8,
    "rtx 4090": 24, "rtx 4080 super": 16, "rtx 4080": 16, "rtx 4070 ti super": 16, "rtx 4070 ti": 12,
    "rtx 4070 super": 12, "rtx 4070": 12, "rtx 4060": 8, "rtx 3090 ti": 24, "rtx 3090": 24,
    "rtx 3080 ti": 12, "rtx 3070 ti": 8, "rtx 3070": 8, "rtx 3060 ti": 8, "rtx 3050": 8,
    "gtx 1660 super": 6, "gtx 1660 ti": 6, "gtx 1660": 6, "gtx 1650": 4, "gtx 1630": 4,
    "gt 1030": 2, "gt 710": 2,
    "rx 9070 xt": 16, "rx 9070": 16, "rx 7900 xtx": 24, "rx 7900 xt": 20, "rx 7900 gre": 16,
    "rx 7800 xt": 16, "rx 7700 xt": 12, "rx 7600 xt": 16, "rx 7600": 8, "rx 6750 xt": 12,
    "rx 6700 xt": 12, "rx 6650 xt": 8, "rx 6600": 8, "rx 6500 xt": 4, "rx 6400": 4, "rx 580": 8,
    "rx 6950 xt": 16, "rx 6900 xt": 16, "rx 6800 xt": 16, "rx 6800": 16, "rx 6600 xt": 8, "rx 5700 xt": 8,
    "rx 5700": 8, "rx 5600 xt": 6, "rtx 2080 ti": 11, "rtx 2080 super": 8, "rtx 2080": 8, "rtx 2070 super": 8,
    "rtx 2070": 8, "rtx 2060 super": 8, "gtx 1080 ti": 11, "gtx 1080": 8, "gtx 1070 ti": 8, "gtx 1070": 8,
    "gtx 1650 super": 4, "gtx 1660 super": 6, "rtx 3070 ti": 8, "rtx 3090": 24,
    "arc b580": 12, "arc b570": 10, "arc a770": 16, "arc a750": 8, "arc a580": 8, "arc a380": 6, "arc a310": 4,
}

_NV = re.compile(r"(?<![a-z0-9])(rtx|gtx|gt)\s?-?\s?(\d{3,4})\s?(ti)?\s?(super)?(?![0-9])")
_NV_PRO = re.compile(r"(?<![a-z0-9])rtx\s?-?\s?(?:pro\s)?a\s?(\d{3,4})(?![0-9])")
_AMD = re.compile(r"(?<![a-z0-9])rx\s?-?\s?(\d{3,4})\s?(xtx|xt|gre)?(?![a-z0-9])")
_ARC = re.compile(r"(?<![a-z0-9])arc\s?-?\s?([ab])\s?(\d{3})(?![0-9])")
_VRAM = re.compile(r"(?<![a-z0-9.])(\d{1,2})\s?(?:gb|g)(?![a-z0-9])")


def _gpu_chip(t: str) -> tuple[str, str, float] | None:
    """(chip id, display name, rank)"""
    m = _NV_PRO.search(t)
    if m:
        n = m.group(1)
        return f"rtx a{n}", f"NVIDIA RTX A{n}", int(n) / 10
    m = _ARC.search(t)
    if m:
        series, n = m.group(1), m.group(2)
        return f"arc {series}{n}", f"Intel Arc {series.upper()}{n}", int(n) * (1.6 if series == "b" else 1.3)
    m = _NV.search(t)
    if m and not (m.group(1) == "gt" and len(m.group(2)) == 4 and m.group(2).startswith(("2", "3", "4", "5"))):
        fam, num, ti, sup = m.group(1), m.group(2), m.group(3), m.group(4)
        if fam == "rtx" and (len(num) != 4 or num[2:] not in ("50", "60", "70", "80", "90")):
            return None   # RTX 2000 / 4000 Ada / 6000 / 8000 are workstation cards, not GeForce
        if fam == "gtx" and not num.startswith(("16", "10", "9", "7")):
            fam = fam  # keep as written
        chip = " ".join(x for x in (fam, num, ti, sup) if x)
        label = " ".join(x for x in (fam.upper(), num, "Ti" if ti else "", "SUPER" if sup else "") if x)
        gen = int(num[:2]) if len(num) == 4 else int(num[0])
        tier = int(num[-2:]) if len(num) == 4 else int(num[1:])
        rank = gen * 10 + tier / 10 + (0.5 if ti else 0) + (0.3 if sup else 0)
        return chip, f"GeForce {label}", rank
    m = _AMD.search(t)
    if m:
        num, suf = m.group(1), m.group(2)
        chip = " ".join(x for x in ("rx", num, suf) if x)
        label = " ".join(x for x in ("RX", num, (suf or "").upper()) if x)
        gen = int(num[0]) if len(num) == 4 else int(num[0]) / 2
        rank = gen * 10 + int(num[1:3]) / 10 + (0.5 if suf in ("xt", "xtx") else 0) + (0.3 if suf == "xtx" else 0)
        return chip, f"Radeon {label}", rank
    return None


def gpu(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if _blocked(t, NOT_A_GPU):
        return None
    msi_card = re.fullmatch(r"MSI\s+RTX\s*\d{4}(?:\s+Ti)?\s+(?:Vanguard|Gaming Trio)\s+(?:SOC|OC)\s+\d{1,2}G(?:B)?",
                            title.strip(), re.I)
    if not hinted and not msi_card and not _has(t, "graphics card", "graphic card", "video card", "gpu", "gddr5", "gddr6",
                               "gddr6x", "gddr7", "graphics", "geforce", "radeon"):
        return None
    chip = _gpu_chip(t)
    if not chip:
        return None
    cid, label, rank = chip
    rest = t.replace(cid, " ")
    sizes = [int(x) for x in _VRAM.findall(rest) if int(x) in GPU_VRAM_SIZES]
    vram = sizes[0] if sizes else DEFAULT_VRAM.get(cid)
    if not vram:
        return None
    return Model(slugify(cid, f"{vram}gb"), f"{label} {vram}GB", "gpu", rank + vram / 1000)


# ------------------------------------------------------------------ CPU

_INTEL_CORE = re.compile(r"(?<![a-z0-9])(?:core\s)?i([3579])\s?-?\s?(?:\d{1,2}(?:th|nd|rd|st)\s(?:gen\s)?(?:[a-z]+\s){0,3})?(\d{4,5})([a-z]{0,2})(?![a-z0-9])")
_INTEL_GEN_FIRST = re.compile(r"(?<![a-z0-9])(1[0-4]\d{3}|[2-9]\d{3})([a-z]{0,2})(?![a-z0-9])")
_INTEL_ULTRA = re.compile(r"(?<![a-z0-9])ultra\s?([3579])\s?-?\s?(?:(?:desktop|processor|series\s2|cpu)\s){0,2}(\d{3})([a-z]{0,2})(?![a-z0-9])")
_INTEL_BUDGET = re.compile(r"(?<![a-z0-9])(pentium(?:\sgold)?|celeron)\s(?:[a-z]+\s){0,3}?(g\d{4}[a-z]?)(?![a-z0-9])")
_RYZEN = re.compile(r"(?<![a-z0-9])ryzen\s?(threadripper|[3579])\s?(?:pro\s)?-?\s?(\d{4})\s?(x3d|xt|x|gt|ge|g|f)?(?![a-z0-9])")
_ATHLON = re.compile(r"(?<![a-z0-9])athlon\s(?:[a-z]+\s)?(\d{3,4}ge?)(?![a-z0-9])")

MOBILE_SUFFIX = ("h", "u", "hs", "hx", "p", "y", "m")


def cpu(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if not hinted and not _has(t, "processor", "cpu", "processors"):
        return None
    # "Desktop Processor", "Desktop Gaming Processor" and "AM5 Desktop" describe the chip itself;
    # any other "desktop" (a desktop PC, a tower) is a whole computer
    chip = re.sub(r"desktop\s+(?:gaming\s+|unlocked\s+|boxed\s+|alder lake\s+)*(?:processor|cpu)", " ", t)
    chip = re.sub(r"(?:am[45]|lga\s?\d{3,4})\s+desktop", " ", chip)
    if _has(chip, "desktop", "tower", "workstation", "ram", "ssd", "hdd"):
        return None
    if _blocked(t, ("cpu cooler", "liquid cooler", "air cooler", "thermal paste", "fan only", "heatsink only",
                    "bracket", "cooler for")):
        return None
    m = _INTEL_ULTRA.search(t)
    if m:
        tier, num, suf = m.groups()
        if suf in MOBILE_SUFFIX:
            return None
        return Model(slugify("core-ultra", tier, num + suf), f"Intel Core Ultra {tier} {num}{suf.upper()}",
                     "cpu", 150 + int(tier) * 10 + int(num) / 100)
    m = _INTEL_CORE.search(t)
    if m:
        tier, num, suf = m.groups()
        if suf in MOBILE_SUFFIX or (len(num) == 5 and num[:2] not in ("10", "11", "12", "13", "14")):
            return None
        gen = int(num[:2]) if len(num) == 5 else int(num[0])
        return Model(slugify(f"core-i{tier}", num + suf), f"Intel Core i{tier}-{num}{suf.upper()}",
                     "cpu", gen * 10 + int(tier) + int(num[-3:]) / 1000)
    if _has(t, "intel"):
        # "Intel 14th gen 14400F processor" (no i5 written): work the tier out from the number
        m = re.search(r"(?<![a-z0-9])(1[0-4])(\d)(\d{2})([a-z]{0,2})(?![a-z0-9])", t)
        if m and m.group(4) not in MOBILE_SUFFIX and _has(t, "processor", "cpu", "core"):
            num = m.group(1) + m.group(2) + m.group(3)
            tier = {"1": "3", "3": "3", "4": "5", "5": "5", "6": "5", "7": "7", "9": "9"}.get(m.group(2))
            if tier:
                suf = m.group(4)
                return Model(slugify(f"core-i{tier}", num + suf), f"Intel Core i{tier}-{num}{suf.upper()}",
                             "cpu", int(m.group(1)) * 10 + int(tier) + int(num[-3:]) / 1000)
    m = _INTEL_BUDGET.search(t)
    if m:
        fam, model = m.groups()
        fam_label = "Pentium Gold" if fam.startswith("pentium") else "Celeron"
        return Model(slugify(fam_label, model), f"Intel {fam_label} {model.upper()}", "cpu", 5)
    m = _RYZEN.search(t)
    if m:
        tier, num, suf = m.group(1), m.group(2), m.group(3) or ""
        if tier == "threadripper":
            return Model(slugify("threadripper", num + suf), f"AMD Ryzen Threadripper {num}{suf.upper()}", "cpu", 300)
        if re.search(rf"{num}\s?(hs|hx|h|u)(?![a-z0-9])", t):
            return None
        suf_label = suf.upper()
        return Model(slugify("ryzen", tier, num + suf), f"AMD Ryzen {tier} {num}{suf_label}",
                     "cpu", int(num[0]) * 10 + int(tier) + int(num[1:]) / 1000 + (0.5 if "3d" in suf else 0))
    m = _ATHLON.search(t)
    if m:
        model = m.group(1)
        return Model(slugify("athlon", model), f"AMD Athlon {model.upper()}", "cpu", 3)
    return None


# ------------------------------------------------------------------ RAM

RAM_SIZES = {2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256}
RAM_SPEEDS = {1333, 1600, 1866, 2133, 2400, 2666, 2933, 3000, 3200, 3333, 3466, 3600, 3733, 3800, 4000,
              4133, 4266, 4400, 4600, 4800, 5200, 5600, 6000, 6200, 6400, 6600, 6800, 7000, 7200,
              7400, 7600, 7800, 8000, 8200, 8400, 8800}


def ram(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if _has(t, "server", "ecc", "rdimm", "registered", "lrdimm", "graphics card", "ssd", "nvme",
            "motherboard", "combo", "bundle", "cooler", "fan", "cpu", "core i3", "core i5", "core i7",
            "core i9", "ryzen", "rtx", "geforce", "display", "inch", "windows", "processor", "tablet", "phone"):
        return None
    if not hinted and not _has(t, "ram", "memory", "dimm", "udimm", "sodimm", "so-dimm"):
        return None
    m = re.search(r"(?<![a-z0-9])(?:lp)?ddr\s?([345])l?(?![0-9])", t)
    if not m:
        return None
    kind = f"DDR{m.group(1)}"
    laptop = _has(t, "sodimm", "so-dimm", "so dimm", "laptop", "notebook")
    # total size: "2x16GB" / "16GBx2" / "(16X2)" kits, else the first plain size
    size = None
    k = (re.search(r"(?<![a-z0-9])(\d)\s?x\s?(\d{1,3})\s?gb(?![a-z0-9])", t)
         or re.search(r"(?<![a-z0-9])(\d{1,3})\s?gb\s?x\s?(\d)(?![a-z0-9])", t))
    kit = None
    if k:
        a, b = int(k.group(1)), int(k.group(2))
        size = a * b
        sticks, each = (a, b) if a <= 8 and b >= a else (b, a)
        if sticks > 1:
            kit = (sticks, each)
    sizes = [int(x) for x in re.findall(r"(?<![a-z0-9.])(\d{1,3})\s?gb(?![a-z0-9])", t)]
    plain = [s for s in sizes if s in RAM_SIZES]
    if plain and (size is None or max(plain) > size):
        size = max(plain) if k else plain[0]
        if kit and kit[0] * kit[1] != size:
            kit = None if size == kit[1] else kit
    if not size or size not in RAM_SIZES:
        return None
    speeds = [int(x) for x in re.findall(r"(?<![a-z0-9])(\d{4})\s?(?:mhz|mt/s|mts)(?![a-z0-9])", t)]
    if not speeds:
        speeds = [int(x) for x in re.findall(r"ddr[345]\s?-?\s?(\d{4})(?![0-9])", t)]
    if not speeds:
        speeds = [int(x) for x in re.findall(r"(?<![a-z0-9])(\d{4})(?![a-z0-9])", t) if int(x) in RAM_SPEEDS]
    speeds = [s for s in speeds if s in RAM_SPEEDS]
    if not speeds:
        return None
    speed = speeds[0]
    form = "Laptop" if laptop else ""
    # Kits and single sticks of the same total size are one model: Bangladeshi shops rarely
    # say which one a listing is ("32GB DDR5 6000MHz"), so splitting them would be guesswork.
    name = f"{kind} {size}GB {speed}MHz" + (" Laptop" if laptop else "")
    return Model(slugify(kind, f"{size}gb", str(speed), "laptop" if laptop else ""), name, "ram",
                 int(m.group(1)) * 1000 + size + speed / 10000 - (0.5 if form else 0))


# ------------------------------------------------------------------ SSD

SSD_BRANDS = [
    ("western digital", "WD"), ("wd black", "WD"), ("wd blue", "WD"), ("wd green", "WD"), ("wd red", "WD"),
    ("wd", "WD"), ("samsung", "Samsung"), ("crucial", "Crucial"), ("kingston", "Kingston"),
    ("lexar", "Lexar"), ("adata", "ADATA"), ("xpg", "ADATA"), ("transcend", "Transcend"),
    ("teamgroup", "TeamGroup"), ("team group", "TeamGroup"), ("t-force", "TeamGroup"), ("team", "TeamGroup"),
    ("hiksemi", "Hiksemi"), ("hikvision", "Hikvision"), ("netac", "Netac"), ("gigabyte", "Gigabyte"),
    ("aorus", "Gigabyte"), ("apacer", "Apacer"), ("pny", "PNY"), ("sandisk", "SanDisk"), ("seagate", "Seagate"),
    ("corsair", "Corsair"), ("msi", "MSI"), ("patriot", "Patriot"), ("kioxia", "Kioxia"),
    ("sk hynix", "SK hynix"), ("hynix", "SK hynix"), ("solidigm", "Solidigm"), ("intel", "Intel"),
    ("kingspec", "KingSpec"), ("twinmos", "TwinMOS"), ("dahua", "Dahua"), ("colorful", "Colorful"),
    ("biwin", "Biwin"), ("acer", "Acer"), ("hp", "HP"), ("fanxiang", "Fanxiang"), ("walton", "Walton"),
    ("oscoo", "OSCOO"), ("ocpc", "OCPC"), ("addlink", "addlink"), ("silicon power", "Silicon Power"),
    ("micron", "Micron"), ("verbatim", "Verbatim"), ("zotac", "Zotac"), ("maxsun", "Maxsun"),
    ("lenovo", "Lenovo"), ("kimtigo", "Kimtigo"), ("orico", "ORICO"), ("teutons", "Teutons"),
    ("arktek", "Arktek"), ("eaget", "Eaget"), ("huadisk", "Huadisk"), ("asus", "ASUS"), ("goldenfir", "Goldenfir"),
    ("hikvision", "Hikvision"), ("ramsta", "Ramsta"), ("gloway", "Gloway"), ("wiwu", "WiWU"), ("dell", "Dell"), ("biostar", "Biostar"),
]
SSD_FILLER = {
    "ssd", "nvme", "m.2", "m2", "pcie", "pci", "e", "pci-e", "gen3", "gen4", "gen5", "gen", "3.0", "4.0",
    "5.0", "x4", "4x4", "2280", "2230", "2242", "internal", "solid", "state", "drive", "sata", "sata3",
    "iii", "3", "4", "5", "2.5", "2.5\"", "inch", "nand", "tlc", "qlc", "3d", "with", "heatsink", "and",
    "for", "pc", "desktop", "gaming", "-", "|", "/", "(", ")", "series", "the", "new", "m", "key",
    "mb/s", "up", "to", "read", "write", "black", "white", "2.0", "1.4", "x", "storage", "hard", "disk",
    "nvme™", "ps5", "compatible", "edition", "version", "speed", "speeds", "of", "card", "dram", "dramless",
    "cache", "year", "years", "warranty", "ssd,", "ssd)", "(ssd", "w/", "w", "w/heatsink",
}
_CAP = re.compile(r"(?<![a-z0-9.])(\d{2,4}|\d(?:\.\d)?)\s?(gb|tb|g|t)(?![a-z0-9])")


def _capacity(t: str) -> tuple[str, float] | None:
    for m in _CAP.finditer(t):
        n, unit = float(m.group(1)), m.group(2)
        gb = n * 1000 if unit in ("tb", "t") else n
        if unit == "g" and gb < 100:
            continue
        if 100 <= gb <= 16000 and (unit in ("gb", "g") and gb >= 100 or unit in ("tb", "t") and n <= 16):
            label = f"{n:g}TB" if gb >= 1000 and unit in ("tb", "t") else (f"{gb / 1000:g}TB" if gb >= 1000 else f"{int(gb)}GB")
            return label, gb
    return None


# "sataiii", "sata-iii", "gen3x4", "gen4x4", "pcie4.0", "pcie-gen4", "nvme1.4", "m.2-2280"
_INTERFACE = re.compile(r"(sata[-\s]?(?:iii|3|6gb/s)?|gen\d(?:x\d)?|pcie?[-\s]?(?:gen)?\d(?:\.0)?(?:x\d)?|nvme\d(?:\.\d)?|m\.?2[-\s]?\d{4}|\d{4}[-\s]?m\.?2)")


def _part_number(w: str) -> bool:
    """Order codes like MZ-V9P1T0BW, WDS100T3X0E, SNV3S/1000G, CT1000P3PSSD8, as opposed to
    series names like AS2280P4, NV5000-N, XTL-200, NM800PRO or 990, which are kept."""
    if not re.search(r"\d", w):
        return False
    if "/" in w or "#" in w:
        return True
    flat = w.replace("-", "")
    switches = len(re.findall(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", flat))
    return len(flat) >= 10 or switches >= 5


def ssd(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    # "for laptop, desktop" in an SSD's title is fine; a laptop that *has* an SSD is not
    t = re.sub(r"for (?:(?:pc|desktop|gaming|computer|laptops?|notebooks?)[\s,/&]*(?:and|or)?\s?)+", " ", t)
    t = re.sub(r"(?:laptops?|notebooks?)\s?(?:/|,|and|&)\s?(?:desktops?|pc)", " ", t)
    if _blocked(t, base=NOT_AN_SSD_BASE, extra=("external", "portable", "usb", "enclosure", "case", "adapter", "converter", "hdd",
                    "memory card", "microsd", "micro sd", "sd card", "pendrive",
                    "pen drive", "flash drive", "cable", "caddy", "dock", "heatsink only", "cooler", "desktop",
                    "tower", "ram", "core i3", "core i5", "core i7", "core i9", "ryzen", "processor",
                    "windows", "display", "rtx", "geforce")):
        return None
    if not _has(t, "ssd", "nvme", "solid state", "m.2", "m2"):
        return None
    cap = _capacity(t)
    if not cap:
        return None
    cap_label, gb = cap
    brand = None
    brand_end = 0
    for word, label in SSD_BRANDS:
        m = re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", t)
        if m and (brand is None or m.start() < brand[2]):
            brand = (label, word, m.start())
            brand_end = m.end() if word not in ("wd black", "wd blue", "wd green", "wd red") else m.start() + 2
    if not brand:
        return None
    label = brand[0]
    raw = t[brand_end:].split()
    words = []
    for w in raw:
        w = w.strip(",;:()[]{}\"'")
        if not w:
            continue
        if _CAP.fullmatch(w) or re.fullmatch(r"\d{2,4}(gb|tb)", w):
            break
        if w in SSD_FILLER or w in ("wd", "digital", "western", "wd_black") or _INTERFACE.fullmatch(w):
            if words:
                break
            continue
        if _part_number(w):
            break  # part numbers like MZ-V9P1T0BW
        if re.fullmatch(r"\d{5,}", w) or "," in w or "mb/s" in w or w.startswith("#"):
            break
        words.append(w)
        if len(words) == 3:
            break
    if not words:
        # "Kingston 1TB NV3 ..." – series after the size
        m = _CAP.search(t, brand_end)
        for w in (t[m.end():].split() if m else []):
            w = w.strip(",;:()[]{}\"'")
            if not w or w in SSD_FILLER or _INTERFACE.fullmatch(w):
                if words:
                    break
                continue
            if _part_number(w):
                break
            words.append(w)
            if len(words) == 3:
                break
    if label == "WD":
        words = [w for w in words if w not in ("black", "blue", "green", "red", "purple")]
    series = " ".join(_nice(w) for w in words)
    name = " ".join(x for x in (label, series, cap_label) if x)
    return Model(slugify(label, " ".join(words), cap_label), name, "ssd", gb / 100)


UPPER_WORDS = {"evo", "qvo", "pro", "plus", "nv1", "nv2", "nv3", "kc3000", "fury", "xpg"}


def _nice(w: str) -> str:
    if w in ("evo", "qvo", "xpg", "lpx", "rgb") or (len(w) <= 2 and w.isalpha()):
        return w.upper()   # "NH", "XT", "GS" are names, not words
    if re.search(r"\d", w):
        return w.upper()
    return w.capitalize()


# ------------------------------------------------------------------ SSD groups ("any brand")

_ROUND_CAP = {1000: "1TB", 1024: "1TB", 2000: "2TB", 2048: "2TB", 4000: "4TB", 4096: "4TB", 8000: "8TB", 8192: "8TB"}
GROUP_PREFIX = "ssd-any-"


def ssd_group(title: str) -> Model | None:
    """The size-and-type group of an SSD listing, e.g. "1TB NVMe SSD (any brand)".

    The first PC Graph tracked SSDs this way, so its history continues here; every brand's
    listing counts towards its group. The caller makes sure the title is an internal SSD."""
    t = clean(title)
    cap = _capacity(t)
    if not cap:
        return None
    label, gb = cap
    label = _ROUND_CAP.get(int(gb), label)
    if re.search(r"msata|portable|external|usb|flash|pen ?drive", t):
        return None
    # Verbatim's Vi560 is a SATA drive even when a retailer only lists the M.2 form factor.
    if "sata" in t or re.search(r"\bverbatim\b.*\bvi560\b", t):
        kind = "SATA"
    elif re.search(r"nvme|pcie|pci-e|gen ?[345]|m\.?2", t):
        kind = "NVMe"
    else:
        return None
    return Model(f"{GROUP_PREFIX}{kind.lower()}-{label.lower().replace('.', '-')}",
                 f"{label} {kind} SSD (any brand)", "ssd", gb / 100 - 0.01)


def is_group(key: str) -> bool:
    return key.startswith(GROUP_PREFIX)


# ------------------------------------------------------------------ power supplies

PSU_BRANDS = [
    ("1st player", "1st Player"), ("1stplayer", "1st Player"), ("cooler master", "Cooler Master"),
    ("coolermaster", "Cooler Master"), ("be quiet!", "be quiet!"), ("be quiet", "be quiet!"),
    ("super flower", "Super Flower"), ("lian li", "Lian Li"), ("value top", "Value Top"),
    ("value-top", "Value Top"), ("pc power", "PC Power"), ("power train", "Power Train"),
    ("fractal design", "Fractal Design"), ("silverstone", "SilverStone"), ("thermaltake", "Thermaltake"),
    ("seasonic", "Seasonic"), ("corsair", "Corsair"), ("antec", "Antec"), ("asus", "ASUS"), ("msi", "MSI"),
    ("gigabyte", "Gigabyte"), ("aorus", "Gigabyte"), ("nzxt", "NZXT"), ("deepcool", "DeepCool"),
    ("gamerstorm", "DeepCool"), ("cougar", "Cougar"), ("xpg", "XPG"), ("adata", "XPG"), ("fsp", "FSP"),
    ("evga", "EVGA"), ("montech", "Montech"), ("phanteks", "Phanteks"), ("gamdias", "Gamdias"),
    ("xigmatek", "Xigmatek"), ("ocpc", "OCPC"), ("ocypus", "Ocypus"), ("darkflash", "darkFlash"),
    ("aigo", "Aigo"), ("acer", "Acer"), ("revenger", "Revenger"), ("solitine", "Solitine"),
    ("t-wolf", "T-Wolf"), ("xtreme", "Xtreme"), ("maxgreen", "MaxGreen"), ("hi-power", "Hi-Power"),
    ("ovo", "OVO"), ("segotep", "Segotep"), ("huntkey", "Huntkey"), ("golden field", "Golden Field"),
    ("gamemax", "GameMax"), ("aerocool", "Aerocool"), ("raidmax", "Raidmax"), ("zalman", "Zalman"),
    ("chieftec", "Chieftec"), ("enermax", "Enermax"), ("sama", "SAMA"), ("andyson", "Andyson"),
    ("thermalright", "Thermalright"), ("arctic", "Arctic"), ("pccooler", "PCCooler"), ("apevia", "Apevia"),
    ("sharkoon", "Sharkoon"), ("xfx", "XFX"), ("abkoncore", "Abkoncore"), ("great wall", "Great Wall"),
    ("micronics", "Micronics"), ("1st-player", "1st Player"), ("galax", "Galax"), ("colorful", "Colorful"),
    ("vetroo", "Vetroo"), ("kolink", "Kolink"), ("powerspec", "PowerSpec"), ("asrock", "ASRock"),
]
PSU_RATINGS = ("titanium", "platinum", "gold", "silver", "bronze")
_PSU_SIGNAL = ("power supply", "power supplies", "psu", "smps", "power suppl")
NOT_A_PSU = ("adapter", "charger", "laptop", "notebook", "ups", "power bank", "powerbank", "inverter", "tester",
             "extension", "cable kit", "cables kit", "sleeved cable kit", "cablemod", "casing", "case with",
             "combo", "bundle", "offer", "graphics card", "gddr6", "gddr7", "geforce", "radeon", "rtx", "ssd",
             "nvme", "hard drive", "monitor", "processor", "ryzen", "motherboard", "ddr4 ram", "ram",
             "supercomputer", "pico", "dc-dc", "power strip", "surge", "stabilizer", "mining", "server psu",
             "fan only", "replacement fan", "chassis", "cabinet", "power cable", "psu cable", "ribbon", "cable for")
_PSU_FILLER = {
    "80", "plus", "80+", "80plus", "+", "certified", "cybenetics", "power", "supply", "supplies", "suppl", "suppl...",
    "psu", "smps", "atx", "atx3.0", "atx3.1", "3.0", "3.1", "pcie", "pcie5", "pcie5.0", "pcie5.1", "5.0", "5.1",
    "gen5", "gen", "full", "fully", "semi", "non", "modular", "moduler", "series", "edition", "sleeve", "sleeved",
    "cable", "cables", "flat", "slave", "with", "230v", "eu", "standard", "uk", "jp", "us", "real", "gaming",
    "desktop", "watt", "watts", "w", "and", "&", "for", "pc", "black", "white", "new", "certificate",
    "efficiency", "|", "-", "/", "native", "12vhpwr", "12v-2x6", "connector", "ready", "support", "supports",
    "compatible", "years", "year", "warranty", "fan", "fdb", "silent", "quiet", "(", ")", "rev.", "rev",
    "1.0", "2.0", "75+", "85+", "intl", "pg5", "grey", "gray", "rgb-",
}
_WATTS = re.compile(r"(?<![a-z0-9.])(\d{3,4})\s?(?:w|watt|watts)(?![a-z0-9])")


def _psu_watts(t: str) -> int | None:
    found = [int(x) for x in _WATTS.findall(t) if 150 <= int(x) <= 2800]
    if found:
        return max(found)
    # "Corsair RM850e", "CX650", "MWE Gold 750 V2": a model number that is a usual wattage
    for x in re.findall(r"(?<![0-9.])(\d{3,4})(?![0-9.])", t):
        if int(x) in PSU_USUAL_WATTS:
            return int(x)
    return None


PSU_USUAL_WATTS = {200, 230, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 950, 1000,
                   1050, 1100, 1200, 1250, 1300, 1350, 1500, 1600, 1650, 2000, 2200, 2500}


def psu_rating(title: str) -> str | None:
    """80 Plus (or Cybenetics) efficiency rating named in a title: Gold, Bronze, ... or "80 Plus" (white)."""
    t = clean(title)
    for r in PSU_RATINGS:
        if _has(t, r):
            return r.capitalize()
    if re.search(r"80\s?(?:\+|plus)", t):
        return "80 Plus"
    return None


def psu_modular(title: str) -> str | None:
    t = clean(title)
    if re.search(r"non[\s-]?modul", t):
        return "Non-modular"
    if re.search(r"semi[\s-]?modul", t):
        return "Semi-modular"
    if re.search(r"(?:full|fully)[\s-]?modul", t) or re.search(r"(?<![a-z])modular", t):
        return "Fully modular"
    return None


def _psu_brand(t: str) -> tuple[str, int, int] | None:
    best = None
    for word, label in PSU_BRANDS:
        m = re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", t)
        if m and (best is None or m.start() < best[1]):
            best = (label, m.start(), m.end())
    return best


def psu_tokens(title: str) -> tuple[str, list[str], str | None, int] | None:
    """(brand, series words, rating, watts) of a power supply title, or None."""
    t = clean(title)
    t = re.sub(r"\([^)]*\)", " ", t)                     # (MPE-4501-ACABW-BIN), (UK), (Black)
    t = re.sub(r"#\S+", " ", t)                             # "#NGDP-HA-1000BA4" order codes
    t = re.sub(r"wi-?fi", " ", t)
    brand = _psu_brand(t)
    watts = _psu_watts(t)
    if not brand or not watts:
        return None
    label, _, end = brand
    rating = psu_rating(title)
    words: list[str] = []
    for raw in re.split(r"[\s,]+", t[end:]):
        w = raw.strip(",;:[]{}\"'")
        if not w:
            continue
        if w in _PSU_FILLER or w in PSU_RATINGS or re.fullmatch(r"80\+?|\+", w):
            continue
        if re.fullmatch(rf"{watts}\s?(?:w|watt|watts)?", w) or re.fullmatch(r"\d{3,4}w", w):
            continue
        if re.fullmatch(r"\d{3,4}", w) and int(w) == watts:
            continue
        if "..." in w or "…" in w or re.fullmatch(r"\d{1,2}(?:\.\d+)?", w):
            continue                                         # "PCIe 5..." (cut-off titles), "5.0"
        if re.fullmatch(r"[a-z]{2,3}-\d{3,4}-[a-z0-9-]+", w) or re.fullmatch(r"\d{5,}", w):
            continue                                         # order codes
        if w in ("power", "supply") or w.startswith("modul"):
            continue
        # "PS-500AX" -> "ps", "500ax": keep the parts, a dash is not meaningful
        for part in [p for p in re.split(r"-", w) if p]:
            if part in _PSU_FILLER or part in PSU_RATINGS:
                continue
            if re.fullmatch(r"\d{3,4}(?:w|watt)?", part) and int(re.sub(r"\D", "", part)) == watts:
                continue
            if part not in words:
                words.append(part)
        if len(words) >= 5:
            break
    if label == "Gigabyte" and "aorus" in words and words[0] != "aorus":
        words.remove("aorus")
        words.insert(0, "aorus")
    if label == "DeepCool" and words[:1] == ["gamerstorm"]:
        words = words[1:]
    return label, words, rating, watts


PSU_RATING_LABELS = {r.capitalize() for r in PSU_RATINGS}


def _psu_nice(w: str) -> str:
    """Series names are mostly written in capitals (MWE, ROG, TUF, NGDP); longer words are not (Elite, Strix)."""
    if w in ("ii", "iii", "iv") or re.search(r"\d", w) or len(w) <= 4:
        return w.upper()
    return w.capitalize()


def _embeds(w: str, watts: int) -> bool:
    return str(watts) in w and w != str(watts)


def psu(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if _blocked(t, NOT_A_PSU, base=()):
        return None
    if not _has(t, *_PSU_SIGNAL) and not (hinted and _psu_watts(t)):
        return None
    parts = psu_tokens(title)
    if not parts:
        return None
    label, words, rating, watts = parts
    if not words:
        return None    # "Antec 650W Power Supply": not enough to tell which unit it is
    model_word = any(_embeds(w, watts) for w in words)
    if model_word:
        # "Corsair RMe Series RM850e": the model number already says the line and the wattage
        alpha = {re.sub(r"\d", "", w) for w in words if _embeds(w, watts)}
        words = [w for w in words if _embeds(w, watts) or not (w.isalpha() and any(set(w) <= set(a) for a in alpha))]
        shown = " ".join(_psu_nice(w) for w in words)
        name = f"{label} {shown}"
        key = slugify(label, " ".join(words))
        if f"{watts}" not in name:
            name += f" {watts}W"
    else:
        series = [w for w in words if not re.fullmatch(r"v\d|ii|iii|iv|x2|x3|mk\d", w)]
        version = [w for w in words if w not in series]
        bits = series + ([rating] if rating and rating != "80 Plus" else []) + version
        name = " ".join([label, " ".join(w if w in PSU_RATING_LABELS else _psu_nice(w) for w in bits), f"{watts}W"])
        name = re.sub(r"\s+", " ", name)
        key = slugify(label, " ".join(bits), f"{watts}w")
    return Model(key, name, "psu", watts / 100)


# ------------------------------------------------------------------ motherboards

# chipset -> (socket, platform memory)
CHIPSETS = {
    # AMD AM5
    "x870e": ("AM5", "DDR5"), "x870": ("AM5", "DDR5"), "x670e": ("AM5", "DDR5"), "x670": ("AM5", "DDR5"),
    "b850": ("AM5", "DDR5"), "b650e": ("AM5", "DDR5"), "b650": ("AM5", "DDR5"), "b840": ("AM5", "DDR5"),
    "a620": ("AM5", "DDR5"),
    # AMD AM4
    "x570": ("AM4", "DDR4"), "b550": ("AM4", "DDR4"), "a520": ("AM4", "DDR4"), "x470": ("AM4", "DDR4"),
    "b450": ("AM4", "DDR4"), "x370": ("AM4", "DDR4"), "b350": ("AM4", "DDR4"), "a320": ("AM4", "DDR4"),
    # Intel LGA1851
    "z890": ("LGA1851", "DDR5"), "b860": ("LGA1851", "DDR5"), "h810": ("LGA1851", "DDR5"),
    # Intel LGA1700 (DDR4 or DDR5, depending on the board)
    "z790": ("LGA1700", None), "h770": ("LGA1700", None), "b760": ("LGA1700", None), "z690": ("LGA1700", None),
    "h670": ("LGA1700", None), "b660": ("LGA1700", None), "h610": ("LGA1700", None),
    # Intel LGA1200 / LGA1151 and older
    "z590": ("LGA1200", "DDR4"), "b560": ("LGA1200", "DDR4"), "h510": ("LGA1200", "DDR4"),
    "z490": ("LGA1200", "DDR4"), "b460": ("LGA1200", "DDR4"), "h470": ("LGA1200", "DDR4"),
    "h410": ("LGA1200", "DDR4"), "z390": ("LGA1151", "DDR4"), "b365": ("LGA1151", "DDR4"),
    "b360": ("LGA1151", "DDR4"), "h370": ("LGA1151", "DDR4"), "h310": ("LGA1151", "DDR4"),
    "h311": ("LGA1151", "DDR4"), "h110": ("LGA1151", "DDR4"), "b250": ("LGA1151", "DDR4"),
    "h81": ("LGA1150", "DDR3"), "b85": ("LGA1150", "DDR3"), "h61": ("LGA1155", "DDR3"), "b75": ("LGA1155", "DDR3"),
    # workstation
    "x299": ("LGA2066", "DDR4"), "trx50": ("sTR5", "DDR5"), "wrx90": ("sWRX8", "DDR5"),
}
MB_BRANDS = [
    ("asus", "ASUS"), ("msi", "MSI"), ("gigabyte", "Gigabyte"), ("giagbyte", "Gigabyte"), ("aorus", "Gigabyte"),
    ("asrock", "ASRock"), ("biostar", "Biostar"), ("colorful", "Colorful"), ("maxsun", "Maxsun"),
    ("nzxt", "NZXT"), ("arktek", "Arktek"), ("unika", "Unika"), ("xenthra", "Xenthra"), ("atlas", "Atlas"),
    ("evga", "EVGA"), ("intel", None), ("esonic", "ESONIC"), ("jginyue", "JGINYUE"), ("machinist", "Machinist"),
    ("huananzhi", "Huananzhi"), ("onda", "ONDA"), ("soyo", "SOYO"), ("afox", "AFOX"), ("zebronics", "Zebronics"),
]
_CHIPSET = re.compile(r"^(?:[a-z]{2}-)?([abhxzqw](?:rx)?\d{2,3})(e?)([a-z0-9]*)$")
_MB_STOP = {
    "am4", "am5", "lga", "lga1700", "lga1851", "lga1200", "lga1151", "1700", "1851", "1200", "1151", "socket",
    "atx", "matx", "m-atx", "micro", "micro-atx", "mini", "itx", "mini-itx", "e-atx", "eatx", "eeb",
    "motherboard", "motherboards", "motherbard", "mainboard", "amd", "intel", "ryzen", "core", "series",
    "with", "for", "intl", "single", "workstation", "full", "ddr3", "gen", "supports", "support", "desktop",
    "(unofficial)", "unofficial", "|", "chip", "architecture", "cover", "black", "-", "edition", "intel-200",
    "processor", "processors", "ultra", "durable", "and", "&", "pcie", "pcie5.0", "board",
}
_MB_FAMILY_FIRST = {  # written before the chipset in the official names
    "MSI": ("meg", "mpg", "mag", "pro"),
    "ASUS": ("rog", "strix", "crosshair", "maximus", "tuf", "prime", "proart", "pro", "ws", "ex"),
}
_MB_LINE_WORDS = {"aorus", "n7", "n9", "battle", "ax", "challenger", "raven", "terminator", "icraft"}


def _mb_words(t: str) -> list[tuple[str, bool]]:
    """Words of a title with whether each was joined to the previous one by a dash."""
    out = []
    for chunk in t.split():
        parts = chunk.split("-")
        for i, p in enumerate(parts):
            if p:
                out.append((p, i > 0))
    return out


def mb_parts(title: str) -> dict | None:
    """Brand, name words, chipset, socket, form factor, memory and Wi-Fi of a motherboard title."""
    t = clean(title)
    t = re.sub(r"\([^)]*\)", " ", t)
    t = re.sub(r"wi-?fi\s?-?(?:6e|6|7|5)?(?![a-z])", " wifi ", t)
    t = re.sub(r"(?<![a-z0-9])wifi(?:6e|6|7|5)(?![a-z0-9])", " wifi ", t)
    t = re.sub(r"[-/]csm(?![a-z])", " ", t)
    t = re.sub(r"(?<![a-z0-9])(\d{1,2})(?:th|nd|rd|st)(?:\s?/\s?\d{1,2}(?:th|nd|rd|st))*", " ", t)
    t = re.sub(r"(ak|un|xn|ex)\s?-\s?(?=[abhxz]\d)", "", t)    # "AK-H61M", "UN -H311M", "XN-B450M", "EX-B860M"
    t = re.sub(r"(?<![a-z])(?:m-atx|micro[\s-]atx|mini[\s-]itx|e-atx)(?![a-z])", " matx ", t)
    t = re.sub(r"[,;]", " ", t).replace("/m.2", "-m.2").replace("/", " ")
    t = re.sub(r"ver\.?\s?\d+(?:[\s.]\d+)?", " ", t)                      # "Ver. 6 0"
    t = re.sub(r"\d{1,2}(?:th|nd|rd|st)(?![a-z])", " ", t)                   # "10th11th"
    brand = None
    for word, label in MB_BRANDS:
        m = re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", t)
        if m and label and (brand is None or m.start() < brand[1]):
            brand = (label, m.start(), m.end())
    if not brand:
        return None
    words = _mb_words(t[:brand[1]] + " " + t[brand[2]:])
    # find the chipset
    idx = None
    for i, (w, _) in enumerate(words):
        m = _CHIPSET.match(w)
        if m and (m.group(1) + m.group(2)) in CHIPSETS or (m and m.group(1) in CHIPSETS):
            idx = i
            break
    if idx is None:
        return None
    m = _CHIPSET.match(words[idx][0])
    chip = m.group(1) + m.group(2) if (m.group(1) + m.group(2)) in CHIPSETS else m.group(1)
    tail = words[idx][0][len(chip):] if words[idx][0].startswith(chip) else ""
    # words before the chipset: the board line ("MSI MAG", "ASUS ROG STRIX", "NZXT N7", "Colorful BATTLE-AX")
    before = [w for w, _ in words[:idx] if w in _MB_FAMILY_FIRST.get(brand[0], ()) or w in _MB_LINE_WORDS]
    after: list[tuple[str, bool]] = []
    for w, dash in words[idx + 1:]:
        if w in _MB_STOP:
            if after or w not in ("ddr3",):
                break
        if re.fullmatch(r"\d+\.\d+|r\d+(?:\.\d+)?|ver\.?|v\d{2,}(?:\.\d+)?|v\d\.\d+", w):
            continue                                       # board revisions "R2.0", "V14", "V6.0", "3.1"
        if w in ("ddr5", "d5"):
            continue
        after.append(("ddr4" if w == "d4" else w, dash))
        if len(after) >= 7:
            break
    names = [w for w, _ in after]
    if brand[0] == "ASUS":
        names = [w for w in names if w != "gaming"] if ("strix" in before + names or "tuf" in before + names) else names
        before = [w for w in before if w != "gaming"]
    # family words written after the chipset move before it ("B550M PRO-VDH" -> "PRO B550M-VDH")
    fam = _MB_FAMILY_FIRST.get(brand[0], ())
    moved = [w for w in names if w in fam and brand[0] == "MSI"]
    if moved:
        names = [w for w in names if w not in moved]
        before = before + [w for w in moved if w not in before]
    if brand[0] == "Gigabyte" and "aorus" in before:
        before.remove("aorus")
        names = ["aorus"] + [w for w in names if w != "aorus"]
    names = [("white" if w in ("w",) else w) for w in names]
    names = [w for i, w in enumerate(names) if w not in names[:i]]
    if CHIPSETS[chip][1] == "DDR4":
        names = [w for w in names if w != "ddr4"]          # AM4 and older Intel boards are all DDR4
    if not before and not names and not tail.strip("m"):
        return None    # "Asus AMD B650 Micro-ATX Motherboard": which board?
    socket, memory = CHIPSETS[chip]
    raw = clean(title)
    if memory is None:
        memory = "DDR4" if re.search(r"(?<![a-z0-9])(?:d4|ddr4)(?![a-z0-9])", raw) else (
            "DDR5" if re.search(r"(?<![a-z0-9])(?:d5|ddr5)(?![a-z0-9])", raw) else None)
    if re.search(r"(?<![a-z0-9])(?:e-?atx|eeb)(?![a-z0-9])", raw):
        form = "E-ATX"
    elif "i" in tail or re.search(r"mini[\s-]?itx|(?<![a-z])itx", raw):
        form = "Mini-ITX"
    elif tail.startswith("m") or re.search(r"m-?atx|micro[\s-]?atx", raw):
        form = "Micro-ATX"
    elif re.search(r"(?<![a-z])atx", raw):
        form = "ATX"
    else:
        form = None
    wifi = "wifi" in names or "ax" in names or bool(re.search(r"wi-?fi", raw))
    return {"brand": brand[0], "before": before, "chip_word": words[idx][0], "after": after, "names": names,
            "chipset": chip.upper(), "socket": socket, "memory": memory, "form": form, "wifi": wifi}


def motherboard(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if not hinted and not _has(t, "motherboard", "mainboard", "motherbard"):
        return None
    if _has(t, "combo", "bundle", "laptop", "processor with", "with processor", "+ ryzen", "+ core", "used",
            "standoff", "screw", "io shield", "i/o shield", "cpu cooler", "graphics card"):
        return None
    if "+" in t and re.search(r"ryzen|core\s?i\d|core ultra|processor|cpu|ram|ssd", t):
        return None    # "Ryzen 5 7600X + B650 board": a bundle
    p = mb_parts(title)
    if not p:
        return None
    words = p["before"] + [p["chip_word"]] + p["names"]
    key = slugify(p["brand"], " ".join(words))
    shown = [w.upper() for w in p["before"]]
    shown.append(p["chip_word"].upper())
    dashes = {w: d for w, d in p["after"]}
    for w in p["names"]:
        word = "WIFI" if w == "wifi" else ("DDR4" if w == "ddr4" else w.upper())
        if dashes.get(w) and shown:
            shown[-1] = f"{shown[-1]}-{word}"
        else:
            shown.append(word)
    name = f"{p['brand']} {' '.join(shown)}"
    chip = p["chipset"].lower()
    rank = {"x870e": 9, "x670e": 8.8, "z890": 9, "x870": 8.5, "z790": 8.5, "x670": 8.3, "z690": 8, "b850": 7,
            "b650e": 7.2, "b860": 7, "b650": 6.8, "b760": 6.5, "b840": 5.5, "a620": 5, "h810": 5, "h610": 4.8}.get(chip, 3)
    return Model(key, name, "mb", rank)



# ------------------------------------------------------------------ Macs

MAC_LINES = (("macbook neo", "MacBook Neo"), ("macbook air", "MacBook Air"), ("macbook pro", "MacBook Pro"),
             ("mac mini", "Mac mini"), ("mac studio", "Mac Studio"), ("imac", "iMac"))
MAC_RAM = {8, 16, 18, 24, 32, 36, 48, 64, 96, 128, 192, 256, 512}
MAC_STORAGE = {256: "256GB", 512: "512GB", 1000: "1TB", 1024: "1TB", 2000: "2TB", 2048: "2TB", 4000: "4TB",
               4096: "4TB", 8000: "8TB", 8192: "8TB", 16000: "16TB"}
NOT_A_MAC = ("case", "cover", "sleeve", "skin", "protector", "screen guard", "charger", "adapter", "dock", "hub",
             "stand", "bag", "backpack", "cable", "keyboard cover", "for macbook", "for mac", "compatible with",
             "battery for", "replacement", "display assembly", "magsafe", "ssd for", "ram for", "magic mouse",
             "magic trackpad", "tempered glass", "film", "decal", "sticker", "pouch", "cooling pad", "kit")
_MAC_CHIP = re.compile(r"(?<![a-z0-9])m([1-9])(?:\s?-?\s?(pro|max|ultra))?(?![a-z0-9])")
_MAC_SIZE = re.compile(r"(?<![0-9.])(13|14|15|16|24|27)(?:\.\d)?\s?(?:-?\s?inch(?:es)?|in\b|\"|”|″|')")


def _mac_storage(n: int, unit: str) -> str | None:
    gb = n * 1000 if unit.startswith("t") else n
    return MAC_STORAGE.get(gb)


def mac_parts(text: str) -> dict | None:
    """Line, screen size, chip, memory and storage of a Mac named in a title (and its key features)."""
    t = clean(text).replace("mac-mini", "mac mini").replace("macmini", "mac mini")
    line = next(((key, label) for key, label in MAC_LINES if key in t), None)
    if not line:
        return None
    rest = t[t.find(line[0]):]
    chip = None
    if line[1] == "MacBook Neo":
        chip = "A18 Pro"
    else:
        # "MacBook Pro M5 Chip": the first "pro" belongs to the line, not the chip
        m = _MAC_CHIP.search(rest[len(line[0]):]) or _MAC_CHIP.search(t)
        if not m:
            return None
        chip = f"M{m.group(1)}" + (f" {m.group(2).capitalize()}" if m.group(2) else "")
    size = None
    m = _MAC_SIZE.search(t) or re.search(rf"{line[0]}\s(?:\(?20\d\d\)?\s)?(13|14|15|16|24)(?![0-9.])", t)
    if m:
        size = int(m.group(1))
    if line[1] in ("Mac mini", "Mac Studio"):
        size = None
    elif line[1] == "MacBook Neo":
        size = 13
    elif line[1] == "iMac":
        size = 24
    elif size is None and line[1] == "MacBook Pro" and " " not in chip:
        size = 14                       # a plain M-chip MacBook Pro is only made in 14-inch
    elif size is None:
        return None
    if line[1] == "MacBook Air" and size not in (13, 15) or line[1] == "MacBook Pro" and size not in (13, 14, 16):
        return None
    # memory / storage: "16GB/512GB", "16/512GB", "24GB 1TB", "RAM: 16GB ... Storage: 512GB SSD"
    ram = storage = None
    m = re.search(r"(?<![0-9])(\d{1,3})\s?(?:gb)?\s?(?:ram|unified memory|memory)?\s?[/|+,]\s?(\d{1,4})\s?(gb|tb)", t)
    max_ram = 512 if line[1] == "Mac Studio" else 128        # "512GB/1TB" is storage, not memory
    if m and int(m.group(1)) in MAC_RAM and int(m.group(1)) <= max_ram:
        ram, storage = int(m.group(1)), _mac_storage(int(m.group(2)), m.group(3))
    if not (ram and storage):
        # ALL IT writes storage first: "MACBOOK AIR 15-INCH M3 8C10G/512GB/8GB"
        m = re.search(r"(?<![0-9])(\d{1,4})\s?(gb|tb)\s?/\s?(\d{1,3})\s?gb(?![0-9])", t)
        if m and int(m.group(3)) in MAC_RAM and int(m.group(3)) <= max_ram:
            ram, storage = int(m.group(3)), _mac_storage(int(m.group(1)), m.group(2))
    if not (ram and storage):
        r = (re.search(r"(?<![0-9])(\d{1,3})\s?gb\s?(?:ram|unified|memory)", t) or
             re.search(r"(?:ram|memory)\s?:\s?(\d{1,3})\s?gb", t))
        st = (re.search(r"(?:storage|ssd)\s?:?\s?(\d{1,4})\s?(gb|tb)", t) or
              re.search(r"(?<![0-9])(\d{1,4})\s?(gb|tb)\s?(?:ssd|storage)", t))
        if r and st and int(r.group(1)) in MAC_RAM and int(r.group(1)) <= max_ram:
            ram, storage = int(r.group(1)), _mac_storage(int(st.group(1)), st.group(2))
    if not (ram and storage):
        sizes = [(int(n), u) for n, u in re.findall(r"(?<![0-9.])(\d{1,4})\s?(gb|tb)(?![a-z0-9/])", t)]
        rams = [n for n, u in sizes if u == "gb" and n in MAC_RAM and n <= 128]
        stores = [_mac_storage(n, u) for n, u in sizes if _mac_storage(n, u)]
        if rams and stores and len(set(rams)) == 1 and len(set(stores)) == 1:
            ram, storage = rams[0], stores[0]
    if not (ram and storage):
        return None
    return {"line": line[1], "size": size, "chip": chip, "ram": ram, "storage": storage}


def mac_family(p: dict) -> tuple[str, str]:
    """(key, name) of the Mac a configuration belongs to: "macbook-air-13-m5", 'MacBook Air 13" M5'."""
    size = f'{p["size"]}"' if p["size"] else ""
    name = " ".join(x for x in (p["line"], size, p["chip"]) if x)
    return slugify(p["line"], str(p["size"] or ""), p["chip"]), name


def mac(title: str, hinted: bool = False) -> Model | None:
    t = clean(title)
    if _blocked(t, NOT_A_MAC, base=()) or _has(t, "used", "refurbished", "renewed"):
        return None
    p = mac_parts(title)
    if not p:
        return None
    fkey, fname = mac_family(p)
    key = f"{fkey}-{p['ram']}gb-{p['storage'].lower()}"
    gen = int(p["chip"][1]) if p["chip"].startswith("M") else 4.5
    tier = {"": 0, "Pro": 0.3, "Max": 0.6, "Ultra": 0.9}.get(p["chip"].split(" ")[1] if " " in p["chip"] and p["chip"].startswith("M") else "", 0)
    return Model(key, f"{fname} {p['ram']}GB/{p['storage']}", "mac", gen + tier + p["ram"] / 1000)


def mac_warranty(text: str) -> str | None:
    """"official" (Apple warranty in Bangladesh) or "unofficial" (an import), when a listing says."""
    t = clean(text)
    if re.search(r"unofficial|non[- ]official|without warranty|no warranty|(?:us|uk|usa|japan|jp|hk|china|global|"
                 r"international|intl|dubai|uae|singapore) (?:version|variant|model)|imported|"
                 r"(?<![a-z])(?:cn|hk|jp|ll/a|zp/a|ch/a)(?![a-z])", t):
        return "unofficial"
    if re.search(r"official warranty|apple authori[sz]ed|apple warranty in bangladesh|official\b", t):
        return "official"
    return None


# ------------------------------------------------------------------ entry points

BY_CATEGORY = {"gpu": gpu, "cpu": cpu, "ram": ram, "ssd": ssd, "mb": motherboard, "psu": psu, "mac": mac}


# second-hand stock is not the price of the part: refurbished, renewed, used, open-box
_NOT_NEW = re.compile(r"\b(refurbished|refurb|renewed|recertified|pre-?owned|open[- ]box|like new|display unit|demo unit|ex-display|used\s*[-–:(]|^used\b|used\s+(?:item|condition|product))", re.I)


# a whole computer that names its processor is not the processor
# (IT City sells whole PCs as "Comset" / เซทคอมประกอบ, Thai for a
# computer set, with the CPU named and no GPU in the title)
_SYSTEM = re.compile(r"\b(barebone|nuc\d*|mini[- ]?pc|desktop pc|gaming pc|all[- ]in[- ]one|laptop|notebook|comset)\b"
                     r"|เซทคอมประกอบ|คอมประกอบ", re.I)


# how second-hand shops mark condition: "[Pre-owned]", "(Used)", "[New]"
_CONDITION_TAG = re.compile(r"[\[(]\s*(?:pre[- ]?owned|used|second[- ]hand|new|brand new)\s*[\])]|\bpre[- ]?owned\b", re.I)


def is_used(title: str) -> bool:
    """Second-hand, refurbished or open-box, going by the title."""
    return bool(_NOT_NEW.search(title)) or bool(re.search(r"\bpre[- ]owned\b|\bsecond[- ]hand\b|[\[(]\s*used\s*[\])]", title, re.I))


# Signs that a part has had an owner, in a title or a shop's description. "New" at a second-hand shop
# can mean "like new", so a listing counts as new only when none of these appear anywhere.
_USED_SIGNS = re.compile(
    r"pre[- ]?owned|second[- ]?hand|refurb|renewed|recertified|open[- ]?box|like[- ]new|almost new|"
    r"slightly used|\b(?:\d+|few|some)\s*(?:days?|weeks?|months?|years?)\s+used\b|\bused\s+(?:only|item|condition|"
    r"product|card|gpu|for\s+\d)|[\[(]\s*used\s*[\])]|condition\s*[:\-]?\s*(?:pre|used|a\+|excellent|good|fresh|fair|\d+(?:\.\d)?\s*/\s*10)|"
    r"health report|stress test passed|exterior condition|warranty\s+remaining|remaining\s+warranty|shop warranty|"
    r"box,?\s*paper", re.I)
_WARRANTY = re.compile(r"warranty\D{0,15}?(\d+(?:\.\d+)?)\s*(day|week|month|year)s?", re.I)


def used_evidence(title: str, details: str = "") -> str | None:
    """Why a listing looks second-hand ("pre owned", "warranty 1 month", "health report"), or None.
    A warranty of six months or less is a shop's own warranty on a used part; new parts carry years."""
    text = f"{title} \n {details}"
    m = _USED_SIGNS.search(text)
    if m:
        return m.group(0).strip()
    for n, unit in _WARRANTY.findall(text):
        days = float(n) * {"day": 1, "week": 7, "month": 30, "year": 365}[unit.lower()]
        if days <= 185:
            return f"warranty {n} {unit.lower()}{'s' if float(n) != 1 else ''}"
    return None


def strip_condition(title: str) -> str:
    return re.sub(r"\s+", " ", _CONDITION_TAG.sub(" ", title)).strip()


def guess_category(title: str) -> str | None:
    """For shops whose listings carry no category: what kind of part a title most likely names."""
    t = clean(title)
    if _gpu_chip(t) and not _has(t, "laptop", "notebook"):
        return "gpu"
    if re.search(r"ryzen\s?[3579]\s?\d{4}|core\s?i[3579][\s-]?\d{4,5}|core ultra|pentium|celeron|athlon|threadripper", t):
        return "cpu"
    if _has(t, "motherboard", "mainboard") or (mb_parts(title) and not _has(t, "ssd", "ram", "nvme")):
        return "mb"
    if _has(t, "power supply", "psu", "smps") or (_psu_watts(t) and _psu_brand(t) and _has(t, "bronze", "gold",
                                                                                           "platinum", "80 plus", "80+", "modular")):
        return "psu"
    if _has(t, "ssd", "nvme", "solid state", "m.2"):
        return "ssd"
    if re.search(r"ddr[345]|\d{4}\s?(?:mhz|mt/s)", t):
        return "ram"
    return None


# A title naming both a CPU model and a GPU chip is a whole-PC spec list
# (iHAVECPU bundles: "RYZEN 5 5500 / A520 / RTX 5060 8GB / 16GB DDR4 /
# M.2 500GB / 650W"), never a bare component - its price is the whole
# machine's. Macs are exempt: their titles name chip + GPU cores.
_WHOLE_PC_SPEC = (
    re.compile(r"\b(?:ryzen\s?[3579]|core\s?i[3579]|core\s?ultra\s?[3579])\b", re.I),
    re.compile(r"\b(?:rtx|gtx)\s?\d{4}\b|\brx\s?\d{4}\b", re.I),
)


def recognize(title: str, category: str | None = None, allow_used: bool = False) -> Model | None:
    """The model a listing belongs to, or None if it is not a bare GPU, CPU, RAM, SSD, board or PSU.
    Second-hand listings are refused unless allow_used (the used-market shops)."""
    if (_NOT_NEW.search(title) or is_used(title)) and not allow_used:
        return None
    if category != "mac" and all(p.search(title) for p in _WHOLE_PC_SPEC):
        return None
    if category != "mac" and re.search(r"\bcomset\b|เซทคอมประกอบ|คอมประกอบ", title, re.I):
        return None   # a whole computer set (IT City), never a bare part
    if allow_used:
        title = strip_condition(re.sub(r"\b(refurbished|refurb|renewed|recertified|open[- ]box|like new)\b", " ", title, flags=re.I))
    m = None
    if category:
        m = BY_CATEGORY[category](title, hinted=True)
    else:
        for cat in ("mac", "gpu", "cpu", "ssd", "ram", "mb", "psu"):
            m = BY_CATEGORY[cat](title)
            if m:
                break
    if m and m.category == "cpu" and _SYSTEM.search(title):
        return None
    return m


_SLUG_HINT = re.compile(
    r"(rtx|gtx|gt-?\d|rx-?\d|(?:^|-)gv-r\d{4}gaming-|radeon|geforce|arc-?[ab]\d|ryzen|core-?i\d|-i[3579]-|core-?ultra|pentium|celeron|"
    r"athlon|processor|ddr[345]|ssd|nvme|m-?2-|motherboard|mainboard|power-supply|psu|smps|"
    r"(?:^|-)[abhxz]\d{3}e?m?(?:-|$)|\d{3,4}w(?:-|$))"
)


def slug_might_be_part(slug: str) -> bool:
    """Cheap pre-check on a product URL before downloading the page."""
    s = slug.lower()
    if re.search(r"macbook|imac|mac-?mini|mac-?studio", s) and not re.search(r"case|cover|sleeve|charger|adapter|skin|protector|bag|dock|hub|stand|keyboard|cable", s):
        return True
    if any(w in s for w in ("laptop", "notebook", "monitor", "-pc-", "desktop-pc", "external",
                            "portable", "enclosure", "cooler", "keyboard", "mouse", "headphone",
                            "comset")):   # whole computer sets (IT City), never read
        return False
    return bool(_SLUG_HINT.search(s))


# Everything pc-graph tracks: the six component categories plus Macs
# (Jolly, 2026-12-16: Macs are wanted from GIST too, not just Bangladesh).
TRACKED_SITEMAP_CATEGORIES = ("gpu", "cpu", "ram", "ssd", "mb", "psu", "mac")

# SKU-only product URLs (GIST: /product/GV-N5080GAMING-OC-16GD,
# /product/BX8071514400F, /product/KF560C36BBE2K2-32) carry no part word
# for slug_might_be_part, so the six categories are recognised by the
# manufacturers' SKU shapes instead. Each alternative is one category:
#   gpu  RTX/GTX/RX chips, Gigabyte GV-N..., MSI "<chip>-<vram>G-...",
#        Inno3D N<chip>...GD, GT 710/730/1030
#   cpu  Intel BX807/CM807/AT807 boxed/tray SKUs, AMD YD... SKUs
#   ram  Kingston KF/KVR, Corsair CMK/CMG/CMH, G.Skill F4/F5 kits
#   ssd  WD WDS/WDSSD/WDBB, Kingston SKC/SNV/SA400, SanDisk SDSS/SDSP
#   mb   a chipset token (B760M, X870E, TRX50, WRX80, ...) in the SKU
#   psu  Gigabyte GP-, Thermaltake PS-, Corsair RM/CX/HX/SF wattage SKUs
# Deliberately absent: cases (3500X-TG-BK, 5000D-AIRFLOW), monitors
# (27E1N1100D), notebooks (3YM76AA), HDDs (WD10EZEX, ST1000DM), coolers
# and peripherals - none of them serve a tracked model, so a
# tracked-only shop never reads their pages at all.
#   mac  descriptive macbook/imac/mac-mini/mac-studio slugs, and bare
#        Apple part numbers (MGN63TH/A, MC6T4TH/A). GIST prefixes its
#        iPhone/iPad/accessory SKUs (IP-, IPA7-, IPM7-, IPP-, KEY-,
#        CAB-, CASE-, IC-, WB-, PENC-/PENP-, ACC-, ADT-, ATV-, SLEEVE-), so
#        those are refused by prefix; a bare Apple part number that
#        turns out not to be a Mac costs one read, never a wrong price,
#        because recognize() judges the page after reading.
_SKU_COMPONENT = re.compile(
    r"(?:rtx|gtx)[-_ ]?\d{3,4}|rx[-_ ]?\d{4}|gv-n\d{3,4}|gt[-_ ]?(?:710|730|1030)\b"
    r"|^(?:3050|3060|3070|3080|3090|4060|4070|4080|4090|5050|5060|5070|5080|5090"
    r"|6600|6700|6800|6900|7600|7700|7800|7900|9060|9070)(?:ti|xt)?[-_]"
    r"|^n(?:710|730|1030|3050|3060|4060|5060|5070|5080)|ventus|windforce"
    r"|^(?:bx807|cm807|at807)|^yd\d[-_]|^yd\d{4}"
    r"|^(?:kf\d|kvr\d|cm[kgh]\d|f[45]-\d)"
    r"|^(?:wds\d|wdssd|wdbb|skc\d|snv\d|sa400|sdss|sdsp|sdsn|mz-|ct\d{3,4}[a-z])"
    r"|(?:^|[-_])(?:[abhxz]\d{3}[eim]?|trx50|wrx80)(?:[-_]|$)"
    r"|^(?:gp-|ps-|rm\d{3,4}|cx\d{3,4}|hx\d{3,4}|sf\d{3,4}|p\d{3}ss|ud\d{3,4}gm|ae\d{3}pm|tr2s)",
    re.I,
)

_NOT_TRACKED = ("laptop", "notebook", "monitor", "external", "portable",
                "enclosure", "cooler", "keyboard", "mouse", "headphone",
                "headset", "printer", "projector", "airflow", "-tg-",
                "case", "chair", "ups", "router", "switch")

# GIST's own prefixes for the Apple products pc-graph does not track:
# iPhone, iPad, Apple TV and accessories. A Mac SKU carries none of these.
_NOT_MAC_PREFIX = ("ip-", "ipa", "ipm", "ipp", "key-", "cab-", "case-",
                   "ic-", "wb-", "penc-", "penp-", "acc-", "adt-", "atv-", "sleeve-")

_MAC_SLUG = re.compile(r"macbook|imac|mac-?mini|mac-?studio")
_MAC_ACCESSORY = re.compile(
    r"case|cover|sleeve|charger|adapter|skin|protector|bag|dock|hub|stand|keyboard|cable")
# Bare Apple part number with a region suffix: MGN63TH/A, MC6T4TH%2FA.
_APPLE_PART = re.compile(r"^m[a-z0-9]{4}(?:th|zp|za|fe|pa)(?:%2f|[-/])a$")


def slug_is_tracked_product(slug: str) -> bool:
    """True only for a tracked product URL: six components or a Mac.

    Stricter than slug_might_be_part: descriptive part/Mac slugs still
    pass, SKU-only slugs pass by manufacturer SKU shape, and everything
    else is refused before its page is ever downloaded. The page itself
    is still judged by recognize() after reading, so a false positive
    here costs one read, never a wrong price.
    """
    s = slug.lower()
    if _MAC_SLUG.search(s):
        return not _MAC_ACCESSORY.search(s)
    if s.startswith(_NOT_MAC_PREFIX):
        return False
    if _APPLE_PART.match(s):
        return True
    if any(w in s for w in _NOT_TRACKED):
        return False
    if _SKU_COMPONENT.search(s):
        return True
    return bool(_SLUG_HINT.search(s))
