"""Audit the RUS mobilization path and observe the mod's initial cohort by script ID."""
import argparse
import json
from datetime import date, timedelta
from pathlib import Path
import re

if __package__:
    from .annual_metrics import numeric, payload, saves, section, stamp
    from .scenario_audit import verify, write_csv
else:
    from annual_metrics import numeric, payload, saves, section, stamp
    from scenario_audit import verify, write_csv

FOCUSES = dict(covert="RUS_Start_covert_mobilization", forced="RUS_forced_measures",
               law="RUS_amendments_to_the_Law_on_Mobilization", partial="RUS_begin_partial_mobilization",
               general="RUS_general_mobilization")
FIRST = Path("history/units/RUS_first_mobiks.txt")
IDS = re.compile(rb"(?m)^\s*id\s*=\s*(\d+)\s*$")
FIELD_VALUES = re.compile(rb"\n\t{5}army_manpower_(value|need)=\{(.*?)\n\t{5}\}", re.S)


def focus_date(log, key):
    for line in log.splitlines():
        if not re.search(r"\bFocus " + re.escape(key) + r"\b", line):
            continue
        # A single log line can start with the previous hour's timestamp.
        stamps = re.findall(r"\[(\d{4})\.(\d{1,2})\.(\d{1,2})\.\d{1,2}\]", line)
        if not stamps:
            raise ValueError(f"Missing timestamp for {key}")
        return date(*map(int, stamps[-1])).isoformat()
    return None


def event_window(lines):
    when = focus_date("\n".join(lines), FOCUSES["partial"])
    if not when:
        return set()
    return {date.fromisoformat(when) + timedelta(days=d) for d in (-1, 0, 1, 7, 28)}


def first_cohort(mod):
    definition = (mod / FIRST).read_bytes()
    ids = {int(n) for n in IDS.findall(definition)}
    if not ids or len(ids) != len(re.findall(rb"(?m)^\s*create_unit\s*=\s*\{", definition)):
        raise ValueError("Initial mobilization IDs do not match the scenario file")
    return ids


def army_counts(country, cohort):
    divisions = section(country, b"units", 2).split(b"\n\t\t\tdivision={")[1:]
    active = set()
    field = need = shortfall = first = 0
    for division in divisions:
        record = division.partition(b"\n\t\t\t}")[0]
        sid = re.search(rb"\n\t{4}script_id=(\d+)", record)
        values = {k: sum(map(int, re.findall(rb"\bvalue=(\d+)", value)))
                  for k, value in FIELD_VALUES.findall(record)}
        people, target = values.get(b"value", 0), values.get(b"need", 0)
        field += people
        need += target
        shortfall += max(0, target - people)
        if sid and int(sid[1]) in cohort:
            if int(sid[1]) in active:
                raise ValueError("Duplicate mobilized ID")
            active.add(int(sid[1]))
            first += people
    return dict(units=len(divisions), deployed=field, target=need, missing=shortfall,
                first_units=len(active), first_people=first)


def sample(raw, ts, cohort):
    country = section(raw, b"RUS", 1, raw.index(b"\ncountries={"))
    focus = section(country, b"focus", 2)
    completed = set(re.findall(rb'\n\t{3}completed="([^"]+)"', focus))
    current = re.search(rb'\n\t{3}current="([^"]+)"', focus)
    variables = section(country, b"variables", 2)
    flags = section(country, b"flags", 2)
    result = dict(day=date(*stamp(ts)[:3]).isoformat(), current=current[1].decode() if current else "",
                  **{k: int(token.encode() in completed) for k, token in FOCUSES.items()})
    result["failed"] = int(b"\n\t\t\tRUS_failure_SMO={" in flags)
    result["partial_flag"] = int(b"\n\t\t\tRussian_partial_mobilization={" in flags)
    result["amended"] = int(b"\n\t\t\tRUS_amendments_to_the_Law_on_Mobilization_cf={" in flags)
    # es_ai_reserves is the last review, not a real-time manpower balance.
    for k in ("es_ai_reserves", "es_ai_pressure", "es_ai_tempo", "es_ai_phase",
              "total_irrecoverable_loses_k", "rus_vcrf_conscription_factor"):
        result[k] = numeric(variables, k.encode())
    result.update(army_counts(country, cohort))
    return result


def observations(lines):
    for line in lines:
        if "ES-TEST RUS-MOB " not in line:
            continue
        stamps = re.findall(r"\[(\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,2})\]", line)
        values = dict(re.findall(r"(\w+)=(-?\d+(?:\.\d+)?)", line.partition("ES-TEST RUS-MOB ")[2]))
        if not stamps or set(values) != set("free deployed queued losses mod phase tempo pressure strain".split()):
            raise ValueError(f"Incomplete mobilization record: {line}")
        yield dict(day=date(*stamp(stamps[-1])[:3]).isoformat(), **values)


def analyze(root, name, daily=False):
    folder = root / name
    details, lines = verify(folder)
    files = saves(folder)
    config = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    cohort = first_cohort(root / "builds" / config["variant"])
    rows, arrivals = [], []
    highlight = event_window(lines) if details["cadence"] == "daily" else set()
    for i, (ts, path) in enumerate(files):
        day = date(*stamp(ts)[:3])
        regular = daily or day.day == 1 or i in (0, len(files) - 1)
        if not regular and day not in highlight:
            continue
        raw, when, digest = payload(path)
        if when != ts:
            raise ValueError(path)
        record = dict(sha=digest, **sample(raw, ts, cohort))
        if regular:
            rows.append(record)
        if day in highlight:
            arrivals.append(record)
    if rows[-1]["sha"] != details["final"]:
        raise ValueError("Non-matching final save")
    write_csv(root / "metrics" / (name + "-mobilization.csv"), rows)
    if arrivals:
        write_csv(root / "metrics" / (name + "-mob-entry.csv"), arrivals)
    weekly = list(observations(lines))
    if weekly:
        write_csv(root / "metrics" / (name + "-mob-weekly.csv"), weekly)
    print(name, len(rows), "samples", len(weekly), "weekly checks",
          "first cohort peak", max(r["first_units"] for r in rows), flush=True)
    for line in lines:
        if "Focus RUS_" in line:
            print(line.split("]: ")[-1].strip(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--daily", action="store_true")
    args = parser.parse_args()
    for name in args.names:
        analyze(args.root, name, args.daily)
