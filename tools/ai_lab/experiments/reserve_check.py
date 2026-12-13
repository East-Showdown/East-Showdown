"""Check timed reserve points and their removal in a common January campaign."""
import argparse
from collections import Counter
from datetime import date
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import land_map, control
from experiments.annual_events import WAR
from experiments.annual_metrics import numeric, saves, section, stamp, unit_data
from experiments.marker_results import map_objects, orders, read
from experiments.movement import hour
from experiments.scenario_audit import verify, write_csv
from replay import payload


HUBS = {"RUS": {290: 4361}, "UKR": {256: 4059, 159: 635, 105: 11272, 118: 8970, 59: 18262}}


def war_clock(log, final):
    """Use the actual relation in the save. War dates can shift when a game is reloaded."""
    dates = {ts.decode() for a, b, ts, _, _ in WAR.findall(final) if {a, b} == {b"RUS", b"UKR"}}
    if len(dates) != 1:
        raise ValueError("Expected one direct relation at the end of this trial")
    started = dates.pop()
    changes = {tag: [] for tag in HUBS}
    for ts, tag, action in re.findall(r"\[([\d.]+)\]: [^\[\n]*?ES-POINT (RUS|UKR) (active|cleared)", log):
        changes[tag].append((action, ts))
    for tag, entries in changes.items():
        if not entries:
            continue
        if ([item[0] for item in entries] != ["active", "cleared"]
                or not hour(entries[0][1]) < hour(entries[1][1]) <= hour(started)):
            raise ValueError(f"Unsafe marker lifetime for {tag} at {started}: {entries}")
    return started, changes


def audit(folder, initial, geo):
    state_of, neighbors = geo
    report, _ = verify(folder)
    if (report["cadence"] != "daily" or report["gaps"] or report["relevant_errors"] or
            not report["historical"] or report["difficulty"] != "normal"):
        raise ValueError(f"Check run {folder.name}")
    raw, start, digest = payload(initial)
    if digest != report["seed"]:
        raise ValueError("Different reference save")
    errors = [line for line in read(folder / "error.log").splitlines() if "es_reserve_point" in line.lower()]
    if errors:
        raise ValueError(errors[:3])
    targets = set().union(*(v.values() for v in HUBS.values()))
    prev = {}
    rows, detail = [], []
    series = [(start, initial)] + saves(folder)
    war, times = war_clock(read(folder / "game.log"), payload(series[-1][1])[0])
    print(folder.name, "war", war, times, flush=True)
    for index, (ts, file) in enumerate(series):
        raw, actual, sha = payload(file)
        if actual != ts or hour(ts) != hour(start) + index * 24:
            raise ValueError(file)
        day = str(date(*stamp(ts)[:3]))
        places = control(raw, state_of)
        offset = raw.index(b"\ncountries={")
        vps, objects = map_objects(raw)
        placed = {p for p, n in objects["es_reserve_point"].items() if n > 0}
        if placed - targets or any(n > 1 for n in objects["es_reserve_point"].values()):
            raise ValueError(f"Invalid placement at {ts}")
        if placed and hour(ts) >= hour(war):
            raise ValueError(f"Late marker at {ts}")
        for tag, other in [("RUS", "UKR"), ("UKR", "RUS")]:
            country = section(raw, tag.encode(), 1, offset)
            army = unit_data(country)
            if not army:
                raise ValueError("Missing country")
            phase = numeric(section(country, b"variables", 2), b"es_ai_phase", 0)
            flags = section(country, b"flags", 2)
            active = int(b"\n\t\t\tes_reserve_point_active={" in flags)
            group = set(HUBS[tag].values())
            expected = bool(times[tag]) and hour(times[tag][0][1]) < hour(ts) <= hour(times[tag][1][1])
            if active != expected or placed & group != (group if active else set()) or (phase >= 2 and active):
                raise ValueError(f"Check point lifetime for {tag} on {ts}")
            assignments = orders(country, tag)
            reached = set()
            for state, point in HUBS[tag].items():
                if state_of.get(point) != state or point in vps:
                    raise ValueError("Changed map or VP")
                ids = {f"{tag} {k}/{t}" for (k, t), u in army.items() if u[0] == point and not u[1] and not u[3]}
                bound = set().union(*(r[3] for r in assignments[state]))
                reached.update(ids)
                detail.append(dict(day=day, tag=tag, state=state, pin=point, active=active,
                                   stopped=len(ids), assigned_here=len(bound & ids), assigned_state=len(bound),
                                   ids=" ".join(sorted(n.split()[1] for n in ids))))
            positions = Counter(v[0] for v in army.values() if not v[3] and not v[1])
            stationary = sum(n for p, n in positions.items() if state_of.get(p) in HUBS[tag])
            overflow = sum(max(0, n - 1) for p, n in positions.items() if state_of.get(p) in HUBS[tag])
            old = prev.get(tag, {})
            common = army.keys() & old.keys()
            line = {p for p in places[tag] if neighbors[p] & places[other]}
            coverage = len(line & {v[0] for v in army.values() if not v[3]})
            rows.append(dict(day=day, tag=tag, sha=sha, active=active, phase=int(phase),
                             pins=len(placed & group), hubs=len(positions.keys() & group), stopped_at_hubs=len(reached),
                             stationary_in_states=stationary, stacked=overflow,
                             stopped_vps=sum(n for p, n in positions.items() if p in vps and state_of.get(p) in HUBS[tag]),
                             paths=sum(u[1] for u in army.values()), moves=sum(army[k][0] != old[k][0] for k in common),
                             rail=sum(u[4] for u in army.values()), divisions=len(army),
                             org=round(sum(u[7] for u in army.values()) / len(army), 3),
                             line=len(line), covered=coverage, land=len(places[tag])))
            prev[tag] = army
    write_csv(folder / "reserve.csv", rows)
    write_csv(folder / "nodes.csv", detail)
    for tag in HUBS:
        days = [v for v in rows if v["tag"] == tag]
        print(folder.name, tag, "point days", sum(v["active"] for v in days), "peak hubs",
              max(v["hubs"] for v in days), "markers at end", days[-1]["pins"], flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("seed", type=Path)
    parser.add_argument("labels", nargs="+")
    args = parser.parse_args()
    geo = land_map()
    ref = None
    for label in args.labels:
        if not label.isalnum():
            raise ValueError(label)
        r = audit(args.root / label, args.seed, geo)
        identity = tuple(r[k] for k in ("seed", "exe", "snapshot", "start", "end", "count"))
        if ref and ref != identity:
            raise ValueError("Incompatible reserve trials")
        ref = identity
