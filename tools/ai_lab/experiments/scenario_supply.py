"""Read deployed inventory and outstanding reinforcement requests in monthly saves.

The request queue is not the establishment. Do not use it to estimate immediate
stock availability or count requested upgrades as missing equipment.
"""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re

if __package__:
    from .annual_metrics import payload, saves, section, stamp
    from .scenario_audit import verify, write_csv
    from .scenario_decisions import SCRIPT_ID, blocks, read
    from .scenario_mobilization import first_cohort
else:
    from annual_metrics import payload, saves, section, stamp
    from scenario_audit import verify, write_csv
    from scenario_decisions import SCRIPT_ID, blocks, read
    from scenario_mobilization import first_cohort

CATEGORIES = ("infantry_equipment", "uniform_equipment", "body_armor_equipment", "support_equipment")
VARIANT = re.compile(rb"\n\t([\w.-]+)=\{\r?\n\t\tid=\{ id=(\d+) type=70 \}")
AMOUNT = re.compile(rb"\n\t{6}id=\{ id=(\d+) type=70 \}\r?\n\t{6}amount=(\d+)")
NEED = re.compile(rb"\n\t{8}(\w+)=(\d+)")


def definitions(mod):
    mapping = {k.encode(): k for k in CATEGORIES}
    for filename in (mod / "common/units/equipment").glob("*.txt"):
        for top, _, _, group in blocks(read(filename)):
            if top != "equipments":
                continue
            for name, _, _, body in blocks(group):
                kind = re.search(r'\barchetype\s*=\s*"?(\w+)', body)
                if kind and kind[1] in CATEGORIES:
                    mapping[name.encode()] = kind[1]
    if any(len([k for k in mapping.values() if k == kind]) < 2 for kind in CATEGORIES):
        raise ValueError("No definitions for a requested inventory class")
    return mapping


def classify(raw, mapping):
    types = section(raw, b"equipments", 0)
    variants = {uid: mapping.get(name) for name, uid in VARIANT.findall(types)}
    if not variants or len(variants) != types.count(b"\n\t\tid={ id="):
        raise ValueError("Unrecognized equipment registry")
    return variants


def inventory(division, variants):
    field, requests = Counter(), Counter()
    inv = section(division, b"equipment", 4)
    amounts = AMOUNT.findall(inv)
    if len(amounts) != inv.count(b"\n\t\t\t\t\t\tamount="):
        raise ValueError("Unexpected field inventory")
    for uid, amount in amounts:
        family = variants[uid]
        if family:
            field[family] += int(amount)
    pending = section(section(division, b"requests", 4), b"reinforcement", 5)
    for key, number in NEED.findall(pending):
        name = key.decode()
        if name in CATEGORIES:
            requests[name] += int(number)
    return field, requests


def statistics(country, variants, cohort):
    counters = {"all": Counter()}
    for entry in section(country, b"units", 2).split(b"\n\t\t\tdivision={")[1:]:
        division = entry.partition(b"\n\t\t\t}")[0]
        sid = SCRIPT_ID.search(division)
        groups = ["all"]
        if cohort:
            groups.append("wave" if sid and int(sid[1]) in cohort else "rest")
        field, requests = inventory(division, variants)
        for group in groups:
            row = counters.setdefault(group, Counter())
            row["units"] += 1
            for family in CATEGORIES:
                row[family + "_present"] += field[family]
                row[family + "_requested"] += requests[family]
                row[family + "_waiting"] += int(requests[family] > 0)
    if not counters["all"]["units"]:
        raise ValueError("Missing field forces")
    return counters


def run(root, label):
    folder = root / label
    report, _ = verify(folder)
    mod = root / "builds" / json.loads((folder / "settings.json").read_text(encoding="utf8"))["variant"]
    mapping, cohort = definitions(mod), first_cohort(mod)
    rows = []
    for ts, path in saves(folder):
        when = date(*stamp(ts)[:3])
        if when.day != 1:
            continue
        raw, actual, digest = payload(path)
        if actual != ts:
            raise ValueError(path)
        variants = classify(raw, mapping)
        pos = raw.index(b"\ncountries={")
        for tag in ("RUS", "UKR"):
            country = section(raw, tag.encode(), 1, pos)
            result = statistics(country, variants, cohort if tag == "RUS" else None)
            for kind, values in result.items():
                if kind == "rest" and "wave" not in result:
                    continue
                rows.append(dict(day=when.isoformat(), sha=digest, tag=tag, group=kind, **values))
    if not rows or rows[-1]["sha"] != report["final"]:
        raise ValueError(f"Missing final monthly snapshot for {label}")
    write_csv(root / "metrics" / (label + "-supply.csv"), rows)
    print(label, len(rows), "rows", rows[-1]["day"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("runs", nargs="+")
    settings = cli.parse_args()
    for name in settings.runs:
        run(settings.root, name)
