"""Compare identical snapshots by unit identity. Never use net army size as the training count."""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import saves, section, stamp, numeric
from experiments.local_review import read
from experiments.movement import hour
from experiments.scenario_audit import verify
from experiments.scenario_metrics import template_layouts
from experiments.training_review import SIDES, catalog, events, field, other_tags, queue
from replay import payload


ROLES = ("es_train_line", "es_train_mobile", "es_train_heavy")


def family(role):
    if not role:
        return ""
    return next((r for r in ROLES if role == r or role.startswith(r + "_")), role)


def snapshot(raw, clock, queued_names):
    templates = catalog(raw)
    frame = {"date": date(*stamp(clock)[:3]).isoformat()}
    start = raw.index(b"\ncountries={")
    for tag in SIDES:
        c = section(raw, tag.encode(), 1, start)
        soldiers = field(c, queued_names[tag])
        queued = queue(c, queued_names[tag])
        ai = section(c, b"ai", 2)
        deployed = Counter(u["tid"] for u in soldiers.values())
        pending = Counter(tid for tid, _, _ in queued)
        models = [dict(name=t["name"], role=family(t["role"]), field=deployed[tid], queue=pending[tid], cap=t["cap"])
                  for tid, t in templates.items() if t["owner"] == tag and family(t["role"]) in ROLES]
        models.sort(key=lambda item: (ROLES.index(item["role"]), item["name"]))

        def group_totals(key):
            return [sum(item[key] for item in models if item["role"] == role) for role in ROLES]

        frame[tag] = dict(
            field=len(soldiers), target=int(numeric(ai, b"num_wanted_divisions")),
            roles=group_totals("field"), queued=len(queued), lines=group_totals("queue"),
            cap=group_totals("cap"), models=models, units=soldiers)
    frame["others"] = {r["tag"]: r["lines"] for r in other_tags(raw, clock)}
    return frame, templates, template_layouts(raw)


def arrived(current, known, previous, templates, changed):
    new = current.keys() - known
    retained = current.keys() & previous.keys()
    types = Counter(family(templates.get(current[k]["tid"], {}).get("role", "")) for k in new)
    numbered = sum(not current[k]["scripted"] and current[k]["numbered"] for k in new)
    scripted = sum(current[k]["scripted"] for k in new)
    return dict(lab=[types[role] for role in ROLES], scripted=scripted, numbered=numbered,
                other=len(new) - scripted - numbered,
                transfers=sum(previous[k]["tid"] != current[k]["tid"] for k in retained),
                edits=sum(current[k]["tid"] in changed for k in retained))


def summarize(root, name, seed, keys):
    folder = root / name
    report, _ = verify(folder)
    initial, ts0, checksum = payload(seed)
    if (report["seed"] != checksum or not report["historical"] or report["difficulty"] != "normal"
            or report["gaps"] or report["relevant_errors"]):
        raise ValueError(f"Bad inputs: {name}")
    paths = dict(saves(folder))
    series = []
    known, previous, layouts = {tag: set() for tag in SIDES}, {}, {}
    queued_names = {tag: set() for tag in SIDES}
    for key in (ts0, *keys):
        raw, actual, digest = (initial, ts0, checksum) if key == ts0 else payload(paths[key])
        if key != actual:
            raise ValueError(key)
        shot, templates, now = snapshot(raw, key, queued_names)
        changed = {k for k in layouts.keys() & now.keys() if layouts[k] != now[k]}
        for tag in SIDES:
            current = shot[tag].pop("units")
            if key == ts0:
                known[tag].update(current)
            shot[tag].update(arrived(current, known[tag], previous.get(tag, {}), templates, changed))
            known[tag].update(current)
            previous[tag] = current
        series.append(shot)
        layouts = now
    if digest != report["final"]:
        raise ValueError("Final save is not shared")
    log = read(folder / "game.log")
    pulses = [row for row in events(log) if hour(ts0) < hour(row["clock"]) <= hour(keys[-1])]
    counters = {}
    for tag in SIDES:
        rows = [row for row in pulses if row["tag"] == tag]
        days = [date(*stamp(row["clock"])[:3]) for row in rows]
        first, end = date(*stamp(ts0)[:3]), date(*stamp(keys[-1])[:3])
        if [d.toordinal() for d in days] != list(range(first.toordinal(), end.toordinal())):
            raise ValueError(f"Daily counter gap: {name}/{tag}")
        targets = [int(r["target"]) for r in rows]
        counters[tag] = dict(samples=len(rows), hits=targets.count(3000), low=min(targets[3:]), high=max(targets[3:]),
                             peak=max(int(r["queue"]) for r in rows),
                             empty=sum(int(r["queue"]) == 0 for r in rows),
                             mp_min=round(min(float(r["mp"]) for r in rows)*1000),
                             intake=sum(hour(ts0) < hour(ts) <= hour(keys[-1]) for ts in re.findall(
                                 r"\[([\d.]+)\]: [^\[\n]*?ES-GROW " + tag + " released", log)))
    return dict(name=name, days=series, counters=counters, exe=report["exe"], seed=checksum,
                bonus={tag: sum(map(int, re.findall(r"LAB-POOL " + tag + r" added=(\d+)", log))) for tag in SIDES})


def compare(root, seed, left, right):
    if not all(re.fullmatch(r"[A-Za-z0-9_]+", k) for k in (left, right)):
        raise ValueError("Invalid run name")
    settings = [json.loads(read(root / name / "settings.json")) for name in (left, right)]
    for key in ("bookmark_sha256", "seed_sha256", "speed", "graphics_sha256", "overlay"):
        if settings[0].get(key) != settings[1].get(key):
            raise ValueError(f"Unmatched trial settings: {key}")
    keys = sorted(set(dict(saves(root / left))) & set(dict(saves(root / right))), key=stamp)
    if not keys:
        raise ValueError("No shared saves")
    a, b = (summarize(root, n, seed, keys) for n in [left, right])
    if a["exe"] != b["exe"] or a["bonus"] != b["bonus"]:
        raise ValueError("Unmatched game build or manpower bonus")
    return [a, b]


def render(results, dest):
    text = json.dumps(results, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = read(Path(__file__).with_suffix(".html"))
    if page.count("<!--DATA-->") != 1:
        raise ValueError("Missing report data slot")
    dest.write_bytes(page.replace("<!--DATA-->", text).encode("utf8"))
    print(dest.name, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("seed", type=Path)
    parser.add_argument("--pair", action="append", nargs=2, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    results = [compare(args.root, args.seed, *pair) for pair in args.pair]
    if args.out:
        render(results, args.out)
    for pair in results:
        for item in pair:
            for tag in SIDES:
                rows = [sample[tag] for sample in item["days"]]
                print(item["name"], tag, "numbered", sum(r["numbered"] for r in rows),
                      "other", sum(r["other"] for r in rows),
                      "mix", [sum(r["lab"][i] for r in rows) for i in range(3)],
                      "end queue", rows[-1]["lines"], item["counters"][tag])
