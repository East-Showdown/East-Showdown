"""Classify newly observed long routes by the saved order before and after the move."""
import argparse
from collections import Counter
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import payload, roles, saves, section, stamp, unit_data
from experiments.scenario_metrics import data, LONG
from experiments.scenario_audit import write_csv, verify


def change(before, after):
    """Return the highest common level of the two observed assignments."""
    if not before and not after:
        return "no_front"
    if not before:
        return "assigned"
    if not after:
        return "released"
    if before == after:
        return "same"
    for n, label in [(3, "order"), (2, "section"), (1, "front")]:
        if {v[:n] for v in before} & {v[:n] for v in after}:
            return label
    return "theatre"


def route_changes(folder):
    verify(folder)
    prev, prev_date, prev_busy = {}, None, set()
    for ts, path in saves(folder):
        raw, actual, _ = payload(path)
        day = date(*stamp(ts)[:3])
        if ts != actual:
            raise ValueError(path)
        if prev_date is not None and (day - prev_date).days != 1:
            prev = {}
        offset = raw.index(b"\ncountries={")
        now = {}
        for tag in ("RUS", "UKR"):
            country = section(raw, tag.encode(), 1, offset)
            units = unit_data(country)
            paths = data(country)
            if units.keys() != paths.keys():
                raise ValueError(f"Identity mismatch in {path}")
            for key, unit in units.items():
                now[key] = (tag, unit, paths[key][4])
        attack, defense, _ = roles(raw, now)
        busy = attack.keys() | defense
        for uid, (tag, unit, length) in now.items():
            last = prev.get(uid)
            if not last or last[0] != tag or last[2] >= LONG or length < LONG or unit[3] or uid in busy:
                continue
            old = last[1]
            new_combat = uid in prev_busy or old[3] or old[5] != unit[5]
            yield dict(date=str(day), tag=tag, unit=f"{uid[0]}/{uid[1]}",
                       before=old[0], after=unit[0], steps=length, rail=int(unit[4]),
                       dug=int(old[2] > 0), recent_combat=int(new_combat),
                       change=change(old[6], unit[6]),
                       previous=repr(sorted(old[6])), current=repr(sorted(unit[6])))
        prev, prev_date, prev_busy = now, day, busy


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("runs", nargs="+")
    args = parser.parse_args()
    for name in args.runs:
        rows = list(route_changes(args.root / name))
        if rows:
            write_csv(args.root / "metrics" / f"{name}-routes.csv", rows)
        quiet = Counter(r["change"] for r in rows if not r["recent_combat"])
        print(name, len(rows), "long route entries", dict(quiet), flush=True)
