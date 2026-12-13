"""Audit a hands-off series. Never interpret targets as proof of orders or training as deployment."""
import argparse
import csv
from collections import Counter
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import control, land_map
from replay import payload
from experiments.annual_events import WAR, aggregate, battles
from experiments.annual_metrics import numeric, region_map, roles, saves, section, stamp
from experiments.scenario_metrics import (data, reserve_template, reserve_training, template_layouts,
                                          training, ai_records, geography)
from experiments.scenario_audit import verify, write_csv


SIDES = ("RUS", "UKR")
VARS = ("phase", "phase_days", "previous", "war_days", "review_in", "strain", "pressure",
        "tempo", "delta", "reserves", "capacity", "active", "stable", "recover", "samples",
        "attacks", "defenses", "units", "losses", "local_cost", "local_memory", "local_status",
        "local_days", "local_bad", "local_exposure", "reserve_cap", "reserve_draws")
FLAGS = ("running", "rest_cooldown", "shortage", "can_train_reserve", "local_brake",
         "local_caution", "pause_south", "pause_east", "pause_north", "training_ready",
         "recent_south", "recent_east", "recent_north")


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def totals(raw):
    out = {}
    for a, b, _, first, second in WAR.findall(raw):
        if {a, b} == {b"RUS", b"UKR"}:
            out = {a.decode(): int(first), b.decode(): int(second)}
    return out


def ordinary_orders(country):
    """A non-default starting_date may be historical. Count it separately from actual attacks."""
    fields = Counter()
    for order in section(country, b"theatres", 2).split(b"\n\t\t\t\t\torder_instance={")[1:]:
        body = order.partition(b"\n\t\t\t\t\t}")[0]
        if not re.search(rb"\n\t{6}type=2\b", body):
            continue
        fields["orders"] += 1
        start = re.search(rb'\n\t{6}starting_date="([\d.]+)"', body)
        if start and start[1] != b"1.1.1.1":
            fields["dated"] += 1
    return fields["orders"], fields["dated"]


def sample(raw, ts, checksum, geo, history, previous, layouts):
    state_of, zones, groups = geo
    land = control(raw, state_of)
    offset = raw.index(b"\ncountries={")
    countries = {tag: section(raw, tag.encode(), 1, offset) for tag in SIDES}
    armies = {tag: data(c) for tag, c in countries.items()}
    ids = {key for u in armies.values() for key in u}
    if not all(armies.values()) or len(ids) != sum(map(len, armies.values())):
        raise ValueError("Missing country or ambiguous division identifier")
    attacks, defends, fresh = roles(raw, ids)
    template = reserve_template(raw)
    current = template_layouts(raw)
    changed = {k for k in layouts.keys() & current.keys() if layouts[k] != current[k]}
    casualties = totals(raw)
    _, records = aggregate(raw, ts, zones, history)
    day = date(*stamp(ts)[:3]).isoformat()
    rows = []
    for tag, c in countries.items():
        army = armies[tag]
        retained = army.keys() & previous.get(tag, {}).keys()
        swapped = {k for k in retained if army[k][1] != previous[tag][k][1]}
        reserve = template.get(tag)
        reservists = {u for u, v in army.items() if reserve and v[1] == reserve}
        new = reservists - previous[tag].keys() if tag in previous else set()
        var, flags = section(c, b"variables", 2), section(c, b"flags", 2)
        targets = [attacks[k] for k in army.keys() & attacks.keys()]
        fought = [r for r in records if r[1] == tag]
        repelled = [r for r in fought if r[4]]
        orders, dated = ordinary_orders(c)
        row = dict(day=day, tag=tag, sha=checksum, army=len(army), land=len(land[tag]),
                   attack=len(targets), defend=len(army.keys() & defends),
                   fresh=len(army.keys() & fresh), orders=orders, dated=dated,
                   south=sum(p in groups["south"] for p in targets),
                   east=sum(p in groups["donbas"] for p in targets),
                   logged=len(fought), repelled=len(repelled), repeat=sum(r[7] for r in repelled),
                   attack_loss=sum(r[5] for r in fought), defense_loss=sum(r[6] for r in fought),
                   failed_loss=sum(r[5] for r in repelled), total=casualties.get(tag),
                   converted=len(swapped), edited=sum(army[u][1] in changed for u in retained - swapped),
                   reserve_active=len(reservists), new_reserve=len(new), converted_reserve=len(reservists & swapped),
                   cap=deployed_cap(raw, reserve),
                   **reserve_training(c, reserve), **training(c), **ai_records(c, groups))
        row.update({key: numeric(var, ("es_ai_" + key).encode()) for key in VARS})
        row.update({key: int(b"\n\t\t\tes_ai_" + key.encode() + b"={" in flags) for key in FLAGS})
        rows.append(row)
    return rows, armies, current


def elapsed(receipt):
    start, end = (datetime.fromisoformat(receipt[k]) for k in ("started_at", "finished_at"))
    return round((end - start).total_seconds(), 2)


def observed_days(log, start, end):
    """A monthly save can validate a roster, but cannot resolve individual daily battles."""
    first = date(*stamp(start)[:3])
    rows = []
    for day, tag, fields in re.findall(r"\[([\d.]+)\]: ES-OBS (RUS|UKR) ([^\n]+)", log):
        current = date(*stamp(day)[:3])
        if first <= current < end:
            values = dict(re.findall(r"(\w+)=(-?[\d.]+)", fields))
            if not {"off", "def", "all", "phase", "loss", "mp", "divs", "queue"} <= values.keys():
                raise ValueError(f"Invalid daily counters at {day} {tag}: {fields}")
            rows.append(dict(day=str(current), tag=tag, hour=stamp(day)[3], **values))
    for tag in SIDES:
        pulses = [r for r in rows if r["tag"] == tag]
        if not pulses:
            raise ValueError(f"Missing daily counters for {tag}")
        dates = [date.fromisoformat(r["day"]) for r in pulses]
        # The June bookmark starts at noon, after the first Russian daily pulse.
        expected = first + timedelta(days=int(stamp(start)[3] >= pulses[0]["hour"]))
        if dates[0] != expected:
            raise ValueError(f"Unexpected initial pulse for {tag}")
        if dates != [dates[0] + timedelta(days=i) for i in range((end - dates[0]).days)]:
            raise ValueError(f"Missing or duplicate counter for {tag}")
    return rows


def training_weeks(log):
    """Reconstruct the numerical gates separately from the flags set by the actual mod."""
    required = {"wanted", "divs", "mp", "spare", "support", "phase", "brake", "watch", "ready"}
    result, dates = [], {tag: [] for tag in SIDES}
    for line in log.splitlines():
        m = re.search(r"\[([\d.]+)\]: [^\[]*?ES-TRAIN (RUS|UKR) audit=1 (.*)", line)
        if not m:
            continue
        day, tag = date(*stamp(m[1])[:3]), m[2]
        values = {k: float(v) for k, v in re.findall(r"(\w+)=(-?[\d.]+)", m[3])}
        if values.keys() != required:
            raise ValueError(f"Invalid training counters at {day}: {line}")
        demand = values["wanted"] - values["divs"]
        gates = {"demand": demand > 7, "people": values["mp"] > 80, "spare": values["spare"] > 20000,
                 "support": values["support"] > 4000, "phase": 1 < values["phase"] < 5, "brake": not values["brake"]}
        result.append(dict(day=str(day), tag=tag, **values, demand=demand,
                           blocked=" ".join(k for k, allowed in gates.items() if not allowed)))
        if dates[tag] and day != dates[tag][-1] + timedelta(days=7):
            raise ValueError(f"Missing or duplicate training week for {tag} at {day}")
        dates[tag].append(day)
    if dates["RUS"] != dates["UKR"]:
        raise ValueError("Missing weekly counters for one country")
    return result


def review_start(log):
    """Compare scripted posture to scenario time. Do not infer order execution here."""
    initial = re.findall(r"Start-date:\s*([\d.]+)", log)
    if not initial:
        raise ValueError("Missing scenario clock")
    clock = stamp(initial[-1])
    entries = re.findall(r"\[([\d.]+)\]: [^\n\[]*ES-AI (RUS|UKR) startup phase=(\d+)", log)
    if len({tag for _, tag, _ in entries}) != len(entries):
        raise ValueError("Unexpected duplicate startup")
    return initial[-1], entries, {tag: stamp(at) == clock for at, tag, _ in entries}


def check_posture(log, rows):
    """Validate the opening from the game clock and cross-check the first observations independently."""
    start, entries, immediate = review_start(log)
    first = date(*stamp(start)[:3])
    stable = {date(2022, 4, 15): "UKR", date(2022, 9, 6): "RUS", date(2023, 6, 1): "RUS"}.get(first)
    expected = {tag: (3 if tag == stable else 4) for tag in SIDES}
    phases = {tag: int(phase) for _, tag, phase in entries}
    if not stable or phases != expected or not all(immediate.values()):
        raise ValueError(f"Wrong or late opening at {start}: {entries}")
    samples = [r for r in rows if r["tag"] == stable]
    count = 7
    if first.year == 2023 and samples:
        count = max(count, (min(date.fromisoformat(samples[-1]["day"]), date(2023, 9, 30)) - first).days)
    observed = samples[:count]
    if ([r["day"] for r in observed] != [str(first + timedelta(days=i + 1)) for i in range(count)]
            or any(float(r["phase"]) != 3 for r in observed)):
        raise ValueError(f"Missing stabilization for {stable} in {count} observations after {first}")
    dated = sum(int(r["dated"]) for r in observed[:7]) if "dated" in observed[0] else None
    if dated:
        raise ValueError(f"Check dated type-2 orders for {stable} in the first week")
    return dict(clock=start, phases=phases, stable=stable, checked=count, dated=dated,
                first_week=[int(r.get("attack", r.get("off"))) for r in observed[:7]])


def check_start(folder):
    report, _ = verify(folder)
    if report["seed"] or report["relevant_errors"] or report["gaps"]:
        raise ValueError("Expected an uninterrupted new campaign")
    log = read(folder / "game.log")
    if report["cadence"] == "monthly":
        rows = observed_days(log, review_start(log)[0], date.fromisoformat(report["end"]))
    else:
        with (folder / "local.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != report["count"] * 2 or rows[-1]["sha"] != report["final"]:
            raise ValueError("Rebuild the daily observations first")
    print(folder.name, check_posture(log, rows), flush=True)


def deployed_cap(raw, identity):
    if identity is None:
        return None
    for item in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        if b"\n\t\tid=" + identity in item:
            return numeric(item, b"division_cap")
    raise ValueError("Reserve template not in registry")


def monthly(folder):
    report, _ = verify(folder)
    log = read(folder / "game.log")
    receipt = json.loads(read(folder / "receipt.json"))
    start, entries, immediate = review_start(log)
    if report["cadence"] != "monthly" or report["gaps"]:
        raise ValueError("Incomplete monthly series")
    daily = observed_days(log, start, date.fromisoformat(report["end"]))
    weeks = training_weeks(log)
    if (not weeks and (date.fromisoformat(report["end"]) - date(*stamp(start)[:3])).days > 7
            and (folder / "counters.txt").exists() and "audit=1" in read(folder / "counters.txt")):
        raise ValueError("Missing weekly counters")
    roster = []
    for ts, path in saves(folder):
        raw, actual, checksum = payload(path)
        if ts != actual or stamp(ts)[3] != 2:
            raise ValueError(f"Invalid save: {ts}")
        offset = raw.index(b"\ncountries={")
        reserve = reserve_template(raw)
        for tag in SIDES:
            c = section(raw, tag.encode(), 1, offset)
            var = section(c, b"variables", 2)
            units = data(c)
            tid = reserve.get(tag)
            ids = sorted(k for k, v in units.items() if tid and v[1] == tid)
            roster.append(dict(day=str(date(*stamp(ts)[:3])), tag=tag, sha=checksum, army=len(units),
                               reserve_active=len(ids), reserve_ids=" ".join(f"{a}/{b}" for a,b in ids),
                               cap=deployed_cap(raw, tid), phase=numeric(var, b"es_ai_phase"),
                               total=totals(raw).get(tag), **reserve_training(c, tid), **training(c)))
    report.update(start_clock=start, startup=entries, immediate=immediate, seconds=elapsed(receipt))
    (folder / "local.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    write_csv(folder / "pulse.csv", daily)
    write_csv(folder / "roster.csv", roster)
    if weeks:
        write_csv(folder / "training.csv", weeks)
    print(folder.name, "pulses", len(daily), "monthly reserves",
          {t: [r["reserve_active"] for r in roster if r["tag"] == t] for t in SIDES}, flush=True)


def audit(folder, geo):
    report, _ = verify(folder)
    if report["cadence"] != "daily" or report["gaps"]:
        raise ValueError("Use a continuous daily run for local losses")
    settings = json.loads(read(folder / "settings.json"))
    receipt = json.loads(read(folder / "receipt.json"))
    log = read(folder / "game.log")
    start, entries, immediate = review_start(log)
    if not report["historical"] or report["difficulty"] != "normal":
        raise ValueError("Unexpected game settings")
    prior_day = date(*stamp(start)[:3])
    rows, history, armies, layouts = [], {}, {}, {}
    for ts, p in saves(folder):
        day = date(*stamp(ts)[:3])
        raw, actual, checksum = payload(p)
        if (ts != actual or stamp(ts)[3] != 2 or numeric(raw[:8192], b"speed") != settings["speed"]
                or day != prior_day + timedelta(days=1)):
            raise ValueError(f"Non-contiguous or invalid observation at {ts} after {prior_day}")
        current, armies, layouts = sample(raw, ts, checksum, geo, history, armies, layouts)
        rows.extend(current)
        prior_day = day
    write_csv(folder / "local.csv", rows)
    report.update(start_clock=start, preset=settings["preset"], seconds=elapsed(receipt),
                  game_seed=numeric(raw[:8192], b"game_unique_seed"),
                  startup=entries, immediate=immediate)
    (folder / "local.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    return rows


def summarize(rows, tag):
    days = [r for r in rows if r["tag"] == tag]
    sums = {k: sum(int(d[k]) for d in days) for k in ("attack", "fresh", "logged", "repelled", "repeat",
            "attack_loss", "failed_loss", "new_reserve", "converted", "edited")}
    return dict(days=len(days), **sums, land=int(days[-1]["land"]) - int(days[0]["land"]),
                total=int(days[-1]["total"] or 0), peak_queue=max(int(d["reserve_lines"]) for d in days),
                reserve=int(days[-1]["reserve_active"]), first_week=[int(d["attack"]) for d in days[:7]])


def target_buckets(opening, events):
    """A date and a province do not identify a battle. Group by target, not by assumed start time."""
    counts = {(tag, old): Counter() for tag in SIDES for old in (True, False)}
    for _, tag, province, held, lost, _ in events:
        c = counts[tag, province in opening[tag]]
        c["logged"] += 1
        c["repelled"] += held
        c["attack_loss"] += lost
        c["failed_loss"] += lost * held
    return [dict(tag=tag, active_at_cut=int(active), **{k: c[k] for k in
                 ("logged", "repelled", "attack_loss", "failed_loss")})
            for (tag, active), c in counts.items()]


def split_at(folder, cut):
    """Recheck daily snapshots against local.csv. Only completions after the 02:00 cut are counted."""
    report, _ = verify(folder)
    if report["cadence"] != "daily" or report["gaps"] or report["relevant_errors"]:
        raise ValueError(f"Needs a verified daily series: {folder.name}")
    with (folder / "local.csv").open(encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    index = {(r["tag"], r["day"]): r for r in rows}
    if len(index) != len(rows) or len(rows) != 2 * report["count"]:
        raise ValueError("Mismatched daily summaries")
    opening, events = {}, []
    for ts, path in saves(folder):
        day = date(*stamp(ts)[:3])
        if day < cut:
            continue
        raw, actual, checksum = payload(path)
        if actual != ts or stamp(ts)[3] != 2 or any(index[tag, str(day)]["sha"] != checksum for tag in SIDES):
            raise ValueError(f"Unverified observation: {ts}")
        if day == cut:
            offset = raw.index(b"\ncountries={")
            for tag in SIDES:
                army = data(section(raw, tag.encode(), 1, offset))
                attacks = roles(raw, army)[0]
                if not army or len(attacks) != int(index[tag, str(day)]["attack"]):
                    raise ValueError(f"Inconsistent initial targets: {tag} {ts}")
                opening[tag] = set(attacks.values())
        else:
            events.extend(battles(raw, ts))
    if not opening or str(cut) >= report["end"]:
        raise ValueError("Choose a 02:00 observation followed by at least one daily sample")
    result = target_buckets(opening, events)
    for item in result:
        item.update(cut=str(cut), end=report["end"], initial_targets=len(opening[item["tag"]]))
    for tag in SIDES:
        for field in ("logged", "repelled", "attack_loss", "failed_loss"):
            grouped = sum(r[field] for r in result if r["tag"] == tag)
            daily = sum(int(r[field]) for r in rows if r["tag"] == tag and r["day"] > str(cut))
            if grouped != daily:
                raise ValueError(f"Unreconciled {tag} {field}: {grouped} != {daily}")
    write_csv(folder / f"targets-{cut}.csv", result)
    for row in result:
        print(folder.name, row, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("runs", nargs="+")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--read-only", action="store_true", help="Show previously extracted daily data")
    mode.add_argument("--monthly", action="store_true", help="Check lite_monthly counters and monthly reserve IDs")
    mode.add_argument("--check-start", action="store_true", help="Check the start hour and wartime stabilization")
    mode.add_argument("--split-at", type=date.fromisoformat, metavar="YYYY-MM-DD",
                      help="Split subsequent battle results by targets already under attack at 02:00")
    args = parser.parse_args()
    if args.check_start:
        for label in args.runs:
            check_start(args.root / label)
        return
    if args.split_at:
        for label in args.runs:
            split_at(args.root / label, args.split_at)
        return
    if args.monthly:
        for label in args.runs:
            monthly(args.root / label)
        return
    if not args.read_only:
        geo = land_map()[0], region_map(args.root / "builds/v1"), geography()
    for label in args.runs:
        folder = args.root / label
        if args.read_only:
            with (folder / "local.csv").open(encoding="utf8") as f:
                rows = list(csv.DictReader(f))
        else:
            rows = audit(folder, geo)
        for tag in SIDES:
            print(label, tag, summarize(rows, tag), flush=True)


if __name__ == "__main__":
    main()
