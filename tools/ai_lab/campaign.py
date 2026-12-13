"""Compare daily entrenchment and responses to changes of control in East Showdown."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from experiments.movement import assignment, hour, load_run, movement_type
from replay import HERE, frame, payload, province_grid


def land_map():
    state_of = {}
    for path in (HERE.parents[1] / "history/states").glob("*.txt"):
        text = re.sub(r"#.*", "", path.read_text(encoding="utf-8-sig", errors="replace"))
        provinces = re.search(r"\bprovinces\s*=\s*\{([^}]+)\}", text)
        if not provinces:
            continue
        state = int(re.search(r"\bid\s*=\s*(\d+)", text)[1])
        for province in map(int, re.findall(r"\d+", provinces[1])):
            if province in state_of:
                raise ValueError(f"Multiple states for {province}")
            state_of[province] = state
    grid, _ = province_grid()
    neighbors = defaultdict(set)
    for a, b in ((grid[1:], grid[:-1]), (grid[:, 1:], grid[:, :-1])):
        boundary = a != b
        pairs = (a[boundary].astype(np.uint32) << 16) | b[boundary]
        for code in np.unique(pairs).tolist():
            p, q = code >> 16, code & 65535
            if p in state_of and q in state_of:
                neighbors[p].add(q)
                neighbors[q].add(p)
    return state_of, neighbors


def map_tags(raw, section, key):
    start = raw.index(b"\n" + section + b"={") + 1
    end = raw.index(b"\n}", start)
    field = re.compile(rb'^\t\t' + key + rb'="(\w+)"', re.M)
    records = re.finditer(rb"^\t(\d+)=\{\r?\n(.*?)^\t\}", raw[start:end], re.S | re.M)
    return {int(m[1]): item[1].decode() for m in records if (item := field.search(m[2]))}


def control(raw, state_of):
    owners = map_tags(raw, b"states", b"owner")
    overrides = map_tags(raw, b"provinces", b"controller")
    # Individual provinces inherit the owner, even in a partially occupied state.
    by_side = {"RUS": set(), "UKR": set()}
    for province, state in state_of.items():
        tag = overrides.get(province, owners[state])
        if tag in ("DPR", "LPR"):
            tag = "RUS"
        if tag in by_side:
            by_side[tag].add(province)
    return by_side


def clusters(provinces, neighbors):
    remaining = set(provinces)
    while remaining:
        pending = {min(remaining)}
        group = set()
        while pending:
            group.update(pending)
            remaining.difference_update(pending)
            pending = set().union(*(neighbors[p] for p in pending)) & remaining
        yield group


def local_units(frame, tag, zone):
    return {key for key, u in frame["units"].items()
            if u["tag"] == tag and u["pos"] in zone and u.get("retreat") != "yes"}


def arriving_units(frames, t, tag, zone):
    # Keep the perimeter fixed across follow-up days. Count observed arrivals,
    # not through traffic, newly created units or a retreat into the area.
    outside = {k for k, u in frames[t]["units"].items() if u["tag"] == tag
               and u["pos"] not in zone and u.get("retreat") != "yes"}
    inbound = set()
    for key in outside:
        path = frames[t]["units"][key]["path"]
        if path and path[-1] in zone:
            inbound.add(key)
    arrivals = []
    for lag in (1, 2):
        frame = frames[t+lag]
        arrived = set()
        for key in outside & local_units(frame, tag, zone):
            unit = frame["units"][key]
            if not unit["path"] or unit["path"][-1] in zone or unit.get("battles"):
                arrived.add(key)
        arrivals.append(sorted(arrived))
        outside -= arrived
    return arrivals, sorted(inbound)


def penetrations(frames, territory, neighbors, tag, enemy):
    """Observe a two-step loss, then follow the same fixed area for two days."""
    events = []
    seen = {}
    for t in range(2, len(frames) - 2):
        before, yesterday, now = territory[t-2:t+1]
        lost = before[tag] & now[enemy]
        for group in clusters(lost, neighbors):
            if len(group) < 2:
                continue
            edge = {p for p in group if neighbors[p] & before[enemy]}
            deep = group - edge
            if not edge or not (deep & yesterday[tag]):
                continue
            if any(seen.get(p, -1) >= t for p in group):
                continue
            rim = set().union(*(neighbors[p] for p in group)) & now[tag]
            zone = group | rim
            if not rim or not local_units(frames[t], enemy, group):
                continue
            if not local_units(frames[t-2], tag, zone):
                continue
            for p in zone:
                seen[p] = t + 2
            arrivals, inbound = arriving_units(frames, t, tag, zone)
            previously_local = {k for f in frames[t-2:t] for k, u in f["units"].items()
                                if u["tag"] == tag and u["pos"] in zone}
            fresh = [sorted(set(ids) - previously_local) for ids in arrivals]
            rear = {p for p in rim & before[tag] if not neighbors[p] & (before[enemy] | edge)}
            events.append(dict(date=frames[t]["date"], lost=sorted(group), deep=sorted(deep),
                               rim=sorted(rim), present=len(local_units(frames[t], tag, zone)),
                               arrivals=arrivals, fresh=fresh, inbound=inbound, rear=sorted(rear),
                               rear_lost=[sorted(rear & territory[t+i][enemy]) for i in (1, 2)],
                               more=[sorted(rim & territory[t+i][enemy]) for i in (1, 2)],
                               regained=sorted(group & territory[t+2][tag])))
    return events


def exposed_tiles(frames, territory, lines, neighbors, tag, enemy):
    # A new contact can also appear after an advance. Restrict this measure
    # to previously held terrain exposed by losing an adjacent province.
    positions = [{u["pos"] for u in f["units"].values() if u["tag"] == tag and
                  u.get("retreat") != "yes"} for f in frames]
    events = []
    for t in range(1, len(frames) - 2):
        new = (lines[t] - lines[t-1]) & territory[t-1][tag]
        lost = territory[t-1][tag] & territory[t][enemy]
        for p in sorted(new):
            if not neighbors[p] & lost:
                continue
            states = []
            for i in range(t, t + 3):
                if p in territory[i][enemy]:
                    state = "lost"
                elif p not in territory[i][tag]:
                    state = "other"
                elif p in positions[i]:
                    state = "covered"
                elif p not in lines[i]:
                    state = "behind"
                else:
                    state = "open"
                states.append(state)
            events.append(dict(date=frames[t]["date"], province=p, states=states))
    return events


def daily_metrics(frame, sides, tag, line):
    units = [u for u in frame["units"].values() if u["tag"] == tag]
    on_line = [u for u in units if u["pos"] in line]
    return dict(date=frame["date"], units=len(units), land=len(sides[tag]),
                positive=sum(float(u.get("dig_in", 0)) > 0 for u in units),
                absent=sum("dig_in" not in u for u in units),
                positions=len(line), held=len({u["pos"] for u in on_line}),
                on_line=len(on_line), line_positive=sum(float(u.get("dig_in", 0)) > 0 for u in on_line),
                line_absent=sum("dig_in" not in u for u in on_line),
                line_sum=sum(float(u["dig_in"]) for u in on_line if "dig_in" in u),
                paths=sum(bool(u["path"]) for u in units))


def position_changes(frames, lines, tag):
    """Compare successive observations on the unchanged part of a frontline."""
    results = []
    previous = {}
    previous_line = set()
    prior_positions = {}
    for frame, line in zip(frames, lines):
        current = {key: u for key, u in frame["units"].items() if u["tag"] == tag}
        stable = line & previous_line
        pairs = {}
        moves = returns = dug = left = 0
        for key, unit in current.items():
            old = previous.get(key)
            if not old or old["pos"] not in stable or unit["pos"] not in stable:
                continue
            if movement_type(old) != "other" or movement_type(unit) != "other":
                continue
            order = assignment(old)
            if not order or order != assignment(unit) or old.get("last_combat_date") != unit.get("last_combat_date"):
                continue
            pairs[key] = old["pos"]
            changed = old["pos"] != unit["pos"]
            moves += changed
            returns += changed and prior_positions.get(key) == unit["pos"]
            if float(old.get("dig_in", 0)) > 0:
                dug += 1
                left += changed
        results.append(dict(stable_pairs=len(pairs), stable_moves=moves, stable_returns=returns,
                            stable_dug=dug, stable_left=left))
        previous, previous_line, prior_positions = current, line, pairs
    return results


def daily_segments(timeline, shared):
    segment = []
    previous = None
    for stamp, frame in timeline.items():
        if shared is not None and stamp not in shared:
            continue
        if previous is not None and stamp != previous + 24:
            yield segment
            segment = []
        segment.append(frame)
        previous = stamp
    if segment:
        yield segment


def analyze_segment(folder, frames, state_of, neighbors):
    territory = []
    for frame in frames:
        path = folder / "saves" / (frame["date"] + ".hoi4")
        if path.is_file():
            raw = path.read_bytes()
            checksum = hashlib.sha256(raw).hexdigest()
        else:
            raw, stamp, checksum = payload(path.with_suffix(".hoi4.gz"))
            if stamp != frame["date"]:
                raise ValueError(f"Snapshot date mismatch at {path}")
        if checksum != frame["sha256"]:
            raise ValueError(f"Snapshot mismatch at {frame['date']}")
        territory.append(control(raw, state_of))
    result = {}
    for tag, enemy in (("RUS", "UKR"), ("UKR", "RUS")):
        lines = [{p for p in sides[tag] if neighbors[p] & sides[enemy]} for sides in territory]
        days = [daily_metrics(f, sides, tag, line) for f, sides, line in zip(frames, territory, lines)]
        for day, changes in zip(days, position_changes(frames, lines, tag)):
            day.update(changes)
        for previous, current, day in zip(territory, territory[1:], days[1:]):
            day["lost"] = len(previous[tag] & current[enemy])
            day["gained"] = len(current[tag] & previous[enemy])
        result[tag] = dict(days=days,
                           exposed=exposed_tiles(frames, territory, lines, neighbors, tag, enemy),
                           events=penetrations(frames, territory, neighbors, tag, enemy))
    return result


def snapshot_paths(folder):
    files = {}
    for pattern in ("*.hoi4.gz", "*.hoi4"):
        for path in (folder / "saves").glob(pattern):
            files[path.name.split(".hoi4")[0]] = path
    return files


def raw_timeline(folder, allow_gaps):
    """Read daily campaign archives without requiring an intermediate map export."""
    receipt = json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig"))
    timeline = {}
    previous = None
    for expected, path in sorted(snapshot_paths(folder).items(), key=lambda item: hour(item[0])):
        raw, stamp, digest = payload(path)
        key = hour(stamp)
        if stamp != expected or (previous is not None and
                ((key - previous) % 24 or (not allow_gaps and key - previous != 24))):
            raise ValueError(f"Unexpected daily snapshot: {path}")
        timeline[key] = frame(raw, stamp, digest, ("RUS", "UKR"))
        previous = key
    if (not timeline or receipt["status"] != "captured" or
            timeline[previous]["sha256"] != receipt["snapshot_sha256"]):
        raise ValueError(f"Unverified final snapshot in {folder}")
    return receipt, timeline


def analyze(folder, state_of, neighbors, shared=None, *, raw=False):
    if raw:
        receipt, timeline = raw_timeline(folder, shared is not None)
    else:
        receipt, timeline = load_run(folder, step_hours=24, allow_gaps=shared is not None)
    result = {"defines": receipt["probe"].get("defines", {}), "seed": receipt["probe"]["seed_sha256"],
              "build": receipt["executable_sha256"]}
    if shared is not None and (not shared or not shared.issubset(timeline)):
        raise ValueError(f"Shared snapshots missing from replay in {folder}")
    for frames in daily_segments(timeline, shared):
        for tag, section in analyze_segment(folder, frames, state_of, neighbors).items():
            by_tag = result.setdefault(tag, {})
            for field, values in section.items():
                by_tag.setdefault(field, []).extend(values)
        if shared is not None:
            result.setdefault("segments", []).append([frames[0]["date"], frames[-1]["date"]])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--common-days", action="store_true",
                        help="Use shared daily saves and restart all comparisons after each gap")
    parser.add_argument("--raw", action="store_true", help="Read text saves directly without building replay.html")
    args = parser.parse_args()
    shared = None
    if args.common_days:
        shared = set.intersection(*({hour(ts) for ts in snapshot_paths(folder)}
                                    for folder in args.runs))
    state_of, neighbors = land_map()
    results = {}
    for folder in args.runs:
        run = analyze(folder, state_of, neighbors, shared, raw=args.raw)
        results[folder.parent.name + "/" + folder.name] = run
        for tag in ("RUS", "UKR"):
            days = run[tag]["days"]
            print(folder.name, tag, days[0]["date"], days[-1]["date"], len(run[tag]["events"]))
    samples = {(r["seed"], r["build"], tuple(day["date"] for day in r["UKR"]["days"]))
               for r in results.values()}
    if len(samples) != 1 or not all(item["seed"] for item in results.values()):
        parser.error("Runs must share a seed, build and timeline.")
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
