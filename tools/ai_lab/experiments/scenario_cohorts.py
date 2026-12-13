"""Verify named units on the map separately from the game's list of retired names."""
import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
import re

if __package__:
    from .annual_metrics import payload, saves, section, stamp
    from .scenario_audit import verify, write_csv
    from .scenario_decisions import unit_keys
else:
    from annual_metrics import payload, saves, section, stamp
    from scenario_audit import verify, write_csv
    from scenario_decisions import unit_keys

NAMES = {
    "DPR": "Batalion narodnogo opolcheniya",
    "LPR": "Narodnoya Militsia LPR",
    "RUS": "Udarnoy russkoy",
}
POST = re.compile(rb'\n\t{3}post_mortem=\{(.*?)\n\t{3}\}', re.S)


def count(country, title):
    active = [(f"{uid[0]}/{uid[1]}", str(sid)) for uid, sid, name in unit_keys(country) if title in name]
    past = POST.findall(section(country, b"division_names_tracker", 2))
    return dict(active=len(active), engine_ids=" ".join(k for k, _ in active),
                script_ids=" ".join(k for _, k in active),
                retired_names=sum(title.encode() in row for row in past))


def samples(root, name, tag, targets=None, *, title=None):
    run = root / name
    receipt, _ = verify(run)
    hashes = {}
    if (run / "days.csv").exists():
        with (run / "days.csv").open(encoding="utf8") as stream:
            hashes = {r["date"]: r["sha"] for r in csv.DictReader(stream)}
    if (run / "frames.sha256").exists():
        for line in (run / "frames.sha256").read_text(encoding="utf8").splitlines():
            h, filename = line.split()
            day = date(*stamp(filename.split(".hoi4")[0])[:3]).isoformat()
            if hashes.setdefault(day, h) != h:
                raise ValueError(f"Conflicting frame hashes on {day}")
    frames = saves(run)
    for ts, path in frames:
        when = date(*stamp(ts)[:3])
        if targets and when not in targets:
            continue
        raw, actual, digest = payload(path)
        if ts != actual or (hashes and hashes.get(str(when)) != digest):
            raise ValueError(path)
        if ts == frames[-1][0] and receipt["final"] != digest:
            raise ValueError("Mismatched last save")
        country = section(raw, tag.encode(), 1, raw.index(b"\ncountries={"))
        if not country:
            raise ValueError(f"No country {tag} in {path}")
        yield dict(run=name, day=when.isoformat(), sha=digest, tag=tag, name_fragment=title or NAMES[tag],
                   **count(country, title or NAMES[tag]))


def compare(root, name, tag, parent=None, bars=False):
    meta, _ = verify(root / name)
    result = []
    if bars:
        if not parent or tag != "RUS":
            raise ValueError("This check needs the original monthly series")
        seed_day = date.fromisoformat(meta["start"]) - timedelta(days=1)
        result = list(samples(root, parent, tag, {seed_day}, title="Batalion BARS"))
        if len(result) != 1 or result[0]["sha"] != meta["seed"]:
            raise ValueError("Unexpected event seed")
    elif parent:
        start = date.fromisoformat(meta["start"])
        last = date.fromisoformat(meta["end"])
        # The original series can end before a longer follow-up in the branch.
        # Compare all overlapping dates starting from the exact seed and
        # require the first post-reward snapshot in each series.
        info, _ = verify(root / parent)
        last = min(last, date.fromisoformat(info["end"]))
        check = {start + timedelta(days=i) for i in range(-1, (last - start).days + 1)}
        result = list(samples(root, parent, tag, check))
        if len(result) < 2 or len(result) != len(check) or result[0]["sha"] != meta["seed"]:
            raise ValueError(f"Unrelated continuation: {name}")
    targets = None
    if tag == "DPR":
        with (root / "metrics" / (name + "-decision-events.csv")).open(encoding="utf8") as stream:
            events = [date.fromisoformat(row["day"]) for row in csv.DictReader(stream)
                      if row["decision"] == "DPR_mobilization_decision" and row["state"] == "taken"]
        if len(events) != 1:
            raise ValueError("Expected one DPR mobilization initiated from the focus")
        targets = {events[0] + timedelta(days=i) for i in (-1, 0, 1, 3, 7)}
    rows = list(samples(root, name, tag, targets, title="Batalion BARS" if bars else None))
    if targets and len(rows) != len(targets):
        raise ValueError("Missing mobilization dates")
    result.extend(rows)
    write_csv(root / "metrics" / (name + "-cohort.csv"), result)
    print(name, tag, [(row["day"], row["active"], row["retired_names"]) for row in rows], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("tag", choices=NAMES)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--parent", help="Year or bookmark series that supplied the verified seed")
    parser.add_argument("--bars", action="store_true", help="Follow the late RUS event from a monthly seed")
    args = parser.parse_args()
    for label in args.names:
        compare(args.root, label, args.tag, args.parent, args.bars)
