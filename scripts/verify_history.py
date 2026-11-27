"""Reject lost product, retailer or price-day records before publishing scraper output."""
import json
import sys
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(baseline, candidate):
    before = read(baseline / "catalog.json")
    if not before or not before.keys() <= read(candidate / "catalog.json").keys():
        raise ValueError("Missing catalog or historical product IDs")
    for name, key in [("status.json", "shops"), ("fx.json", None)]:
        old, new = read(baseline / name), read(candidate / name)
        if key:
            old, new = old[key], new[key]
        if not old.keys() <= new.keys():
            raise ValueError(f"Lost records in {name}")
    files = list((baseline / "history").glob("*.json"))
    if not files:
        raise ValueError("Missing history baseline")
    run_day = read(candidate / "status.json")["run_at"][:10]
    for file in files:
        old_days = read(file)["days"]
        new_days = read(candidate / "history" / file.name)["days"]
        for day, shops in old_days.items():
            if day not in new_days or not shops.keys() <= new_days[day].keys():
                raise ValueError(f"Lost dated observations in {file.name} on {day}")
            if day < run_day and any(new_days[day][k] != v for k, v in shops.items()):
                raise ValueError(f"Changed an earlier observation in {file.name} on {day}")
    print(f"Verified retained observations in {len(files)} existing history files.")


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]))
