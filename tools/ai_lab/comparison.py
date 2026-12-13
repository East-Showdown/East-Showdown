"""Compare saved HOI4 positions at common timestamps, without running the game."""
from collections import defaultdict
import json
import math

from series_web import RUN_ID, SERIES_ID, defaults, directory, read_status

REPLAY_DATA = '<script id="data" type="application/json">'


def available_runs():
    output = directory(defaults(), "output")
    for folder in sorted(output.glob("*"), reverse=True):
        if not SERIES_ID.fullmatch(folder.name):
            continue
        try:
            rows = read_status(folder)
        except (OSError, ValueError):
            continue
        for row in rows:
            key = row["id"]
            active = row["status"] == "Идёт прогон"
            partial = row.get("partial", False)
            usable = active or partial or row["status"] == "Готово"
            if not usable or key == "run000" or not RUN_ID.fullmatch(key):
                continue
            path = folder / key
            has_positions = any((path / "positions").glob("*.json"))
            replay = path / ("live.html" if has_positions else "replay.html")
            if replay.is_file() and replay.resolve().is_relative_to(output):
                yield {"id": f"{folder.name}/{key}", "name": row["settings"]["name"],
                       "repeat": row.get("repeat"), "series": folder.name, "count": row["count"],
                       "date": row["date"], "active": active, "continuous": row.get("continuous", False),
                       "cadence": row.get("cadence", "daily"), "partial": partial}, replay
    demo = output.parent / "east-showdown-cohesion-20261210"
    for arm, setting in (("A", 2000), ("B", 20)):
        replay = demo / f"replay-{arm}.html"
        if replay.is_file():
            yield {"id": f"cohesion/{arm}", "name": f"Сплочённость {setting}",
                   "series": "Апрельский A/B", "count": 5, "date": "2022.4.21.2"}, replay


def position_frames(replay):
    source = replay.read_text(encoding="utf-8-sig")
    opening = source.find(REPLAY_DATA)
    if opening == -1:
        raise ValueError("Данные карты прогона отсутствуют.")
    first = opening + len(REPLAY_DATA)
    closing = source.find("</script>", first)
    data = json.loads(source[first:closing])
    if replay.name == "live.html":
        frames = {tuple(map(int, frame.stem.split("."))): json.loads(frame.read_text(encoding="utf-8"))
                  for frame in (replay.parent / "positions").glob("*.json")}
        return data["map"], data["tags"], frames
    return data["map"], data["tags"], {
        tuple(map(int, frame["date"].split("."))): frame["units"] for frame in data["frames"]
    }


def summarize(frames, dates, tags):
    """Count crossed province boundaries and observed entrenchment by tag and province."""
    movement = defaultdict(lambda: [0, 0])
    previous = {}
    timeline = []
    for stamp in dates:
        units = frames[stamp]
        for key, old in previous.items():
            if key not in units or old["tag"] not in tags:
                continue
            counter = movement[old["tag"], old["pos"]]
            counter[0] += units[key]["pos"] != old["pos"]
            counter[1] += 1
        # Fields are divisions, positive dig_in, recorded dig_in, sum, departures, comparisons.
        snapshot = {tag: {} for tag in tags}
        for unit in units.values():
            tag, province = unit["tag"], unit["pos"]
            if tag not in tags:
                continue
            entry = snapshot[tag].setdefault(province, [0, 0, 0, 0, 0, 0])
            entry[0] += 1
            if "dig_in" in unit:
                value = float(unit["dig_in"])
                if math.isfinite(value):
                    entry[1] += value > 0
                    entry[2] += 1
                    entry[3] += value
        for (tag, province), counts in movement.items():
            snapshot[tag].setdefault(province, [0, 0, 0, 0, 0, 0])[4:] = counts
        timeline.append(snapshot)
        previous = units
    return timeline


def division_tracks(frames, dates, tags):
    tracks = {tag: {} for tag in tags}
    for index, stamp in enumerate(dates):
        for key, unit in frames[stamp].items():
            tag = unit["tag"]
            if tag in tracks:
                track = tracks[tag].get(key)
                if track is None:
                    track = tracks[tag][key] = {"name": unit.get("name", ""), "at": [None] * len(dates)}
                track["at"][index] = unit["pos"]
                upcoming = unit.get("next")
                if upcoming is None and unit.get("path"):
                    upcoming = unit["path"][0]
                if upcoming is not None:
                    track.setdefault("next", {})[index] = upcoming
    return tracks


def compare(left, right, include_map=True):
    if left == right:
        raise ValueError("Выберите два разных прогона.")
    runs = {entry["id"]: (entry, path) for entry, path in available_runs()}
    if left not in runs or right not in runs:
        raise ValueError("Один из выбранных прогонов недоступен.")
    left_run, left_file = runs[left]
    right_run, right_file = runs[right]
    left_map, left_tags, left_frames = position_frames(left_file)
    right_map, right_tags, right_frames = position_frames(right_file)
    if left_map != right_map:
        raise ValueError("В этих прогонах используются разные версии карты.")
    tags = [tag for tag in left_tags if tag in right_tags]
    if not tags:
        raise ValueError("У прогонов нет общих стран.")
    dates = sorted(left_frames.keys() & right_frames.keys())
    return {"map": left_map if include_map else None, "tags": tags, "dates": [".".join(map(str, stamp)) for stamp in dates],
            "runs": [{**run, "timeline": summarize(frames, dates, tags),
                      "tracks": division_tracks(frames, dates, tags)}
                     for run, frames in ((left_run, left_frames), (right_run, right_frames))]}
