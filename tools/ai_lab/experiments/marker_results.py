"""Audit isolated marker trials against a common save and the exact generated script inputs."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import (control, daily_metrics, exposed_tiles, land_map, penetrations, position_changes)
from experiments.annual_metrics import numeric, saves, section
from experiments.marker_trial import SITES, overlay
from experiments.movement import hour
from experiments.scenario_audit import verify, write_csv
from replay import frame, payload


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def orders(country, tag):
    """Type 5. The per-state tuples are stored as type, id, unlike scheduled_member."""
    result = defaultdict(list)
    for block in section(country, b"theatres", 2).split(b"\n\t\t\t\t\torder_instance={")[1:]:
        item = block.partition(b"\n\t\t\t\t\t}")[0]
        if not re.search(rb"\n\t{6}type=5\b", item):
            continue
        states = set(map(int, re.search(rb"\n\t{6}states=\{([^}]*)\}", item)[1].split()))
        mask = int(numeric(item, b"area_defense_settings", 0))
        members = {f"{tag} {int(uid)}/{int(typ)}" for uid, typ in
                   re.findall(rb"scheduled_member=\{ id=(\d+) type=(\d+)", item)}
        attached = defaultdict(set)
        for fields in re.findall(rb"area_defense_state_assignment=\{([^}]+)\}", item):
            state, *pairs = map(int, fields.split())
            if len(pairs) % 2:
                raise ValueError("Incomplete state assignment")
            attached[state].update(f"{tag} {uid}/{typ}" for typ, uid in zip(pairs[::2], pairs[1::2]))
        for state in states:
            result[state].append((mask, len(states), members, attached[state]))
    return result


def map_objects(raw):
    vp, markers = set(), defaultdict(dict)
    for match in re.finditer(rb"^\t(\d+)=\{\r?\n(.*?)^\t\}", section(raw, b"provinces", 0), re.M | re.S):
        province, fields = int(match[1]), match[2]
        if re.search(rb"\bvictory_points=[1-9]", fields):
            vp.add(province)
        for building, level in re.findall(rb"\t{3}(es_lab_pin|es_reserve_point|bunker|coastal_bunker)=\{\r?\n\t{4}level=(\d+)", fields):
            markers[building.decode()][province] = int(level)
    return vp, markers


def measure(units, state_of, vp, records, state, pin, alternate):
    enabled = {mask for mask, _, _, _ in records}
    scheduled = set().union(*(members for _, size, members, _ in records if size == 1))
    assigned = set().union(*(group for _, _, _, group in records))
    local = {k for k, u in units.items() if state_of.get(u["pos"]) == state}
    resting = {k for k in local if not units[k]["path"] and units[k].get("retreat") != "yes"}
    exact = {k for k in resting if units[k]["pos"] == pin}
    travelling = {k for k, u in units.items() if u["path"] and u.get("retreat") != "yes"}
    planned = {k for k in travelling if units[k]["path"][-1] == pin}
    return dict(masks=" ".join(map(str, sorted(enabled))), fort_order=int(any(m & 32 for m in enabled)),
                dedicated=int(any(size == 1 for _, size, _, _ in records)),
                scheduled=len(scheduled), assigned=len(assigned), local=len(local),
                stopped=len(resting), stopped_assigned=len(resting & assigned), exact=len(exact),
                exact_assigned=len(exact & assigned), moving_to=len(planned),
                passing=sum(units[k]["pos"] == pin for k in local & travelling),
                alternate=sum(units[k]["pos"] == alternate for k in resting),
                at_vp=sum(units[k]["pos"] in vp for k in resting),
                exact_ids=" ".join(sorted(k.split()[1] for k in exact)),
                assigned_ids=" ".join(sorted(k.split()[1] for k in assigned)))


def case(folder, fixture, seed, terrain):
    report, _ = verify(folder)
    if (report["cadence"] != "daily" or report["gaps"] or report["relevant_errors"]
            or report["difficulty"] != "normal" or not report["historical"]):
        raise ValueError(f"Unusable trial: {folder.name} {report['relevant_errors'][:3]}")
    args = json.loads(read(folder.parent / "fixtures" / fixture / "settings.json"))
    expected = {rel: hashlib.sha256(text.encode("utf8")).hexdigest() for rel, text in overlay(**args).items()}
    if report["overlay"] != expected:
        raise ValueError(f"Unexpected inputs for {folder.name}")
    initial, start, digest = payload(seed)
    if digest != report["seed"]:
        raise ValueError(f"Initial save mismatch for {folder.name}")
    state_of, neighbors = terrain
    sites = args.get("sites", SITES)
    game = read(folder / "game.log")
    for tag in sites:
        if game.count("ES-PIN " + tag + " ") != 1:
            raise ValueError(f"Expected one activation for {tag}")
    kind = args["marker"]
    building = {"land": "bunker", "coastal": "coastal_bunker"}.get(kind, "es_lab_pin")
    pins = {row[2 if args.get("alternate") else 1] for group in sites.values() for row in group}
    base_vp, base_objects = map_objects(initial)
    if pins & (base_vp | set().union(*base_objects.values())):
        raise ValueError("Test point already has a VP or fort")
    start_frame = frame(initial, start, digest, tuple(sites))
    if any(u["pos"] in pins for u in start_frame["units"].values()):
        raise ValueError("Test point is occupied at the start")
    frames = [start_frame]
    territory = [control(initial, state_of)]
    rows = []
    for i, (ts, path) in enumerate(saves(folder), 1):
        raw, actual, checksum = payload(path)
        if (actual != ts or hour(ts) != hour(start) + i * 24 or numeric(raw[:8192], b"speed") != 4):
            raise ValueError(f"Sample mismatch at {path}")
        shot = frame(raw, ts, checksum, tuple(sites))
        frames.append(shot)
        sides = control(raw, state_of)
        territory.append(sides)
        vp, objects = map_objects(raw)
        placed = {p for p, level in objects[building].items() if level == 1}
        if (kind != "none" and not pins <= placed) or (kind == "none" and placed):
            raise ValueError(f"Check actual marker levels at {ts}: missing {pins - placed}")
        if building == "es_lab_pin" and placed - pins:
            raise ValueError("Unexpected marker outside the sample")
        offset = raw.index(b"\ncountries={")
        for tag, group in sites.items():
            by_state = orders(section(raw, tag.encode(), 1, offset), tag)
            army = {k: u for k, u in shot["units"].items() if u["tag"] == tag}
            for state, pin, other in group:
                if args.get("alternate"):
                    pin, other = other, pin
                if state_of[pin] != state or pin not in sides[tag] or pin in vp:
                    raise ValueError(f"Invalid reference position {state}/{pin} on {ts}")
                rows.append(dict(run=folder.name, day=ts, tag=tag, state=state, pin=pin, sha=checksum,
                                 built=int(pin in placed),
                                 **measure(army, state_of, vp, by_state[state], state, pin, other)))
    result = dict(verified=report, conditions=args, tags={})
    for tag, enemy in (("RUS", "UKR"), ("UKR", "RUS")):
        lines = [{p for p in sides[tag] if neighbors[p] & sides[enemy]} for sides in territory]
        days = [daily_metrics(shot, sides, tag, line) for shot, sides, line in zip(frames, territory, lines)]
        for day, changes in zip(days, position_changes(frames, lines, tag)):
            day.update(changes)
        exposed = exposed_tiles(frames, territory, lines, neighbors, tag, enemy)
        breaches = penetrations(frames, territory, neighbors, tag, enemy)
        group = [row for row in rows if row["tag"] == tag]
        last = [row for row in group if row["day"] == frames[-1]["date"]]
        result["tags"][tag] = dict(days=days, exposed=exposed, breaches=breaches,
            end={k: sum(r[k] for r in last) for k in
                 ("built", "dedicated", "scheduled", "assigned", "stopped", "stopped_assigned", "exact", "at_vp")},
            observations={k: sum(r[k] for r in group) for k in
                          ("moving_to", "exact", "exact_assigned", "passing", "alternate", "fort_order")},
            distinct_pins=len({r["pin"] for r in group if r["exact"]}),
            stable_moves=sum(day["stable_moves"] for day in days),
            stable_pairs=sum(day["stable_pairs"] for day in days),
            paths=sum(day["paths"] for day in days[1:]),
            covered_in_two=sum(v["states"][-1] == "covered" for v in exposed))
        print(folder.name, tag, result["tags"][tag]["end"], result["tags"][tag]["observations"], flush=True)
    write_csv(folder / "marker.csv", rows)
    (folder / "marker.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("seed", type=Path)
    parser.add_argument("runs", nargs="+", help="Run:fixture pairs, for example D:d C:c")
    args = parser.parse_args()
    terrain = land_map()
    reference = None
    for entry in args.runs:
        name, key = entry.split(":")
        if not (name.isalnum() and key.isalnum()):
            raise ValueError("Invalid case label")
        report = case(args.root / name, key, args.seed, terrain)
        identity = tuple(report[k] for k in ("seed", "exe", "snapshot", "start", "end", "count"))
        if reference is not None and identity != reference:
            raise ValueError("Trials use different clocks or builds")
        reference = identity
