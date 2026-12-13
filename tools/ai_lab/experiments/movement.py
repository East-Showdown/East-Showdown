"""Compare uninterrupted hourly AI Lab replays on a shared time interval."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path


def hour(stamp):
    year, month, day, value = map(int, stamp.split("."))
    return date(year, month, day).toordinal() * 24 + value


def load_run(folder, step_hours=1, *, allow_gaps=False):
    receipt = json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig"))
    source = (folder / "replay.html").read_text(encoding="utf-8-sig")
    body = source.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0]
    frames = json.loads(body)["frames"]
    if not frames or receipt["status"] != "captured" or frames[-1]["sha256"] != receipt["snapshot_sha256"]:
        raise ValueError(f"Unverified final frame in {folder}")
    for a, b in zip(frames, frames[1:]):
        elapsed = hour(b["date"]) - hour(a["date"])
        if elapsed <= 0 or elapsed % step_hours or (not allow_gaps and elapsed != step_hours):
            raise ValueError(f"Expected {step_hours} h between snapshots in {folder}")
    return receipt, {hour(f["date"]): f for f in frames}


def assignment(unit):
    return frozenset((o["theatre"], tuple(o["front"]), o["section"], o["order"])
                     for o in unit["orders"] if o["front"])


def movement_type(unit):
    if unit.get("retreat") == "yes":
        return "retreat"
    if unit.get("battles"):
        return "battle"
    if unit.get("strategic_redeployment") == "yes":
        return "rail"
    return "other"


def summarize(frames, tag, front, stable_line=None):
    counts = Counter()
    last = {}
    visited = {}
    stops = {}
    moved = set()
    retained = set()
    dug = {key for key, unit in frames[0]["units"].items()
           if unit["tag"] == tag and float(unit.get("dig_in", 0)) > 0}
    counts["initial_positive"] = len(dug)
    vacant = Counter()
    stable_line = stable_line or set()
    counts["stable_line_tiles"] = len(stable_line)
    for frame in frames:
        units = {key: u for key, u in frame["units"].items() if u["tag"] == tag}
        line = set(frame["fronts"].get(f"{tag} {front}", []))
        if not line:
            counts["missing_line_frames"] += 1
        counts["line_tiles"] += len(line)
        occupied = {u["pos"] for u in units.values()}
        counts["occupied_tiles"] += len(line & occupied)
        for province in stable_line:
            if province in occupied:
                vacant[province] = 0
                counts["stable_occupied"] += 1
            else:
                vacant[province] += 1
                if vacant[province] == 6:
                    counts["six_empty_snapshots"] += 1
        for key, unit in units.items():
            counts["unit_hours"] += 1
            if key in dug and "dig_in" not in unit:
                dug.remove(key)
                reason = movement_type(unit)
                if reason == "other" and unit.get("move_priority") == "front_order":
                    reason = "front_order"
                counts["first_absent_" + reason] += 1
            if unit["pos"] in line:
                counts["on_line"] += 1
                if float(unit.get("dig_in", 0)) > 0:
                    counts["positive_on_line"] += 1
            if unit["path"]:
                kind = movement_type(unit)
                counts["path_" + kind] += 1
                if kind == "other" and unit.get("move_priority") == "front_order":
                    counts["path_quiet_front"] += 1
            prev = last.get(key)
            if not prev:
                visited[key] = {unit["pos"]}
                stops[key] = [] if unit["path"] else [unit["pos"]]
                continue
            current = assignment(unit)
            same_order = bool(current) and current == assignment(prev)
            same = same_order and movement_type(unit) == movement_type(prev) == "other"
            if (same_order and prev["path"] and unit["path"] and
                    prev["path"][-1] != unit["path"][-1] and unit.get("move_priority") == "front_order"):
                counts["new_destination"] += 1
            if not same:
                visited[key] = {unit["pos"]}
                stops[key] = [] if unit["path"] else [unit["pos"]]
            elif not unit["path"] and stops[key][-1:] != [unit["pos"]]:
                # A stop requires an empty path. Passing back through A en route
                # to a third province is a revisit, but not a completed A-B-A.
                if len(stops[key]) == 2 and stops[key][0] == unit["pos"]:
                    counts["stop_returns"] += 1
                stops[key] = stops[key][-1:] + [unit["pos"]]
            changed = prev["pos"] != unit["pos"]
            if changed or prev["path"] or unit["path"]:
                moved.add(key)
            if changed:
                counts["changed"] += 1
                if same:
                    counts["same_order_changes"] += 1
                    if unit["pos"] in visited[key]:
                        counts["returns"] += 1
                    visited[key].add(unit["pos"])
            if (same and not prev["path"] and unit["path"] and
                    unit.get("move_priority") == "front_order"):
                counts["quiet_starts"] += 1
                if not changed and float(prev.get("dig_in", 0)) > 0:
                    counts["dug_path_starts"] += 1
                    if "dig_in" not in unit:
                        counts["dug_disappeared"] += 1
        if not last:
            retained = set(units)
        retained.intersection_update(units)
        dug.intersection_update(units)
        last = units
    counts["dig_in_always_recorded"] = len(dug)
    counts["present_throughout"] = len(retained)
    counts["stationary"] = len(retained - moved)
    counts["stationary_gain"] = sum(
        float(last[k]["dig_in"]) > float(frames[0]["units"][k]["dig_in"])
        for k in retained - moved if "dig_in" in last[k] and "dig_in" in frames[0]["units"][k]
    )
    counts["final_units"] = len(last)
    counts["final_positive"] = sum(float(u.get("dig_in", 0)) > 0 for u in last.values())
    counts["final_absent"] = sum("dig_in" not in u for u in last.values())
    counts["final_sum_recorded"] = round(sum(float(u["dig_in"]) for u in last.values() if "dig_in" in u), 2)
    return dict(counts)


def shared_line(samples, line):
    provinces = (set(frame["fronts"].get(line, [])) for sample in samples for frame in sample)
    return set.intersection(*provinces)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--start", type=hour)
    parser.add_argument("--end", type=hour)
    parser.add_argument("--line", nargs="+", default=["RUS:209/66", "UKR:309/66"])
    args = parser.parse_args()
    runs = [load_run(folder) for folder in args.folders]
    identity = {(r["executable_sha256"], r["probe"].get("seed_sha256")) for r, _ in runs}
    if len(identity) != 1 or not runs[0][0]["probe"].get("seed_sha256"):
        parser.error("Choose runs from one executable and one saved game.")
    first = max(min(frames) for _, frames in runs)
    last = min(max(frames) for _, frames in runs)
    start, end = args.start or first, args.end or last
    if not first <= start < end <= last:
        parser.error("The requested interval must be covered by all recordings.")
    samples = [[frames[t] for t in range(start, end + 1)] for _, frames in runs]
    shared = {line: shared_line(samples, line.replace(":", " ")) for line in args.line}
    for folder, sample in zip(args.folders, samples):
        print(folder, sample[0]["date"], sample[-1]["date"])
        for line in args.line:
            tag, front = line.split(":")
            print(line, json.dumps(summarize(sample, tag, front, shared[line]), sort_keys=True))


if __name__ == "__main__":
    main()
