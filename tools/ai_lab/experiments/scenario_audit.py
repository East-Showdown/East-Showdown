"""Verify a private scenario run and write summaries without profile or account data."""
import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import analyze, land_map, map_tags
from experiments.annual_metrics import payload, saves, section, stamp
from experiments.scenario_metrics import data, geography, summarize

RELEVANT = re.compile(
    r"zz_es_formation_test|zz_annual_counters|zz_es_lab|ammo_scripted_effects.txt|create_unit -- division string was not parsed correctly|"
    r"Not a valid compare token.*common/decisions/UKR_decisions\.txt.*11776|"
    r"RUS_historical_strategy_plan|ES_ai_|ES_adaptive_ai|ES_training_ai|es_reserve|ES_bz_breakthrough_scripted_effects|ai_templates/(?:RUS|UKR)\.txt|"
    r"ES_assault_recruitment|zz_ES_recruitment|es_train_(?:line|mobile|heavy)|"
    r"ai_strategy/(?:RUS|WGN|UKR)\.txt|BZ_raid_decisions|WGN_conquest_missions_decisions|zz_es_test",
    re.IGNORECASE)
TRACE = re.compile(r"ES-(?:PLAN|WGN|BZ|RESERVE|IND|AI |COST|LESSON|TRAIN|GROW|CHOICE|KIT|OBS|TEST|FORM)|bz_initiate_breakthrough|"
                   r"rus\.91\.a executed|WGN_kproject|Decision RUS_SMO_zeki_zakon|Decision UKR_(?:Form_49|disband_49|Form_11[678]|Form_47_mekhanizovana)\b|"
                   r"Focus RUS_(?:Reorganize_BARS|Start_covert_mobilization|forced_measures|amendments_to_the_Law_on_Mobilization|begin_partial_mobilization|general_mobilization|mobilize_MVD)|"
                   r"Decision (?:RUS_gp_SMO|RUS_(?:leftt?|right)bank_Dnieper|"
                   r"WGN_prisoner_recruitment_decision_|WGN_\w+_conquest_|SMO_\w+_timeout)|rus\.(?:11|157|158)\.[ab] executed")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sample_gaps(days, cadence, expected_start=None):
    if not days or days != sorted(set(days)):
        raise ValueError("Missing, repeated or out-of-order samples")
    if cadence == "monthly":
        if any(d.day != 1 for d in days):
            raise ValueError("Expected autosaves on month boundaries")
        return (days[-1].year - days[0].year) * 12 + days[-1].month - days[0].month + 1 - len(days)
    start = expected_start or days[0]
    if start > days[0]:
        raise ValueError("Unexpected observation before opening")
    return (days[-1] - start).days + 1 - len(days)


def verify(folder):
    settings = json.loads((folder / "settings.json").read_text(encoding="utf-8-sig"))
    receipt = json.loads((folder / "receipt.json").read_text(encoding="utf-8-sig"))
    series = saves(folder)
    if (not series or receipt["status"] != "captured" or not receipt["isolated_system_log"]
            or series[-1][0] != receipt["observed_date"] or
            receipt["observed_date"].rsplit(".", 1)[0] != settings["end"] or
            receipt["probe"].get("seed_sha256") != settings.get("seed_sha256")):
        raise ValueError(f"Unverified run {folder.name}")
    raw, ts, checksum = payload(series[-1][1])
    if checksum != receipt["snapshot_sha256"] or ts != receipt["observed_date"]:
        raise ValueError(f"Final snapshot changed in {folder.name}")
    source = folder.parent / "builds" / (settings["variant"] + ".json")
    if digest(source) != settings["snapshot"]:
        raise ValueError(f"Changed base manifest in {folder.name}")
    for rel, expected in settings.get("overlay", {}).items():
        if digest(folder / "overlay" / rel) != expected:
            raise ValueError(f"Changed overlay in {folder.name}: {rel}")
    if settings.get("preset") == "lite_monthly" and digest(folder / "counters.txt") != settings["counters_sha256"]:
        raise ValueError(f"Changed daily observation script in {folder.name}")
    header = raw[:8192]
    days = [date(*stamp(ts)[:3]) for ts, _ in series]
    cadence = "monthly" if settings.get("preset") in ("monthly", "sparse", "lite_monthly") else "daily"
    # A fast January run may miss the very first autosaves. Check the
    # bookmark to distinguish this from a resumption or a later scenario.
    expected_start = None
    if cadence == "daily" and not settings.get("seed_sha256") and days[-1] == date(2023, 1, 1):
        january = source.with_suffix("") / "common/bookmarks/EAST_SHOWDOWN_2022_01_01.txt"
        if january.is_file() and digest(january) == settings.get("bookmark_sha256"):
            expected_start = date(2022, 1, 2)
    gap_count = sample_gaps(days, cadence, expected_start)
    game = (folder / "game.log").read_text(encoding="utf-8-sig", errors="replace")
    errors = (folder / "error.log").read_text(encoding="utf-8-sig", errors="replace")
    lines = [line for line in game.splitlines() if TRACE.search(line)]
    flags = [line for line in errors.splitlines() if RELEVANT.search(line)]
    plan = re.search(r"ES-PLAN RUS selected=(\d+)", game)
    result = dict(name=folder.name, start=str(days[0]), end=str(days[-1]), count=len(series),
                  cadence=cadence, gaps=gap_count, seed=settings.get("seed_sha256"), exe=receipt["executable_sha256"],
                  snapshot=settings["snapshot"], final=checksum, overlay=settings.get("overlay", {}),
                  historical=bool(re.search(rb"\bhistorical=1\b", header)),
                  difficulty=re.search(rb'difficulty="([^"]+)"', header)[1].decode(),
                  plan=int(plan[1]) if plan else None, relevant_errors=flags)
    return result, lines


def write_csv(path, rows):
    if not rows:
        raise ValueError(f"No samples for {path}")
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def weekly_trace(lines):
    """Record diagnostics separately from monthly save samples and scripted events."""
    seen = set()
    keys = "permitted eligible busy shortage cooldown late west east six seven phase days ready mp pressure strain delta cp".split()
    for line in lines:
        record = re.search(r"ES-TEST weekly (RUS|UKR) (.*)", line)
        if not record:
            continue
        dates = re.findall(r"\[(\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,2})\]", line[:record.start()])
        if not dates:
            raise ValueError("Missing observation date")
        when = date(*stamp(dates[-1])[:3])
        tag = record[1]
        values = dict(re.findall(r"(\w+)=(-?\d+(?:\.\d+)?)", record[2]))
        if set(values) != set(keys) or (when, tag) in seen:
            raise ValueError(f"Invalid weekly diagnostics {line}")
        seen.add((when, tag))
        yield dict(day=when.isoformat(), tag=tag, **{k: values[k] for k in keys})


def city_trace(folder, groups):
    """Separate administration of the state, control of its centre and physical occupation."""
    if groups["centre"] != {5220} or not groups["centre"] < groups["city"]:
        raise ValueError("Unexpected central province")
    north, entered, reached = {}, set(), set()
    for ts, path in saves(folder):
        day = date(*stamp(ts)[:3])
        if not date(2022, 2, 24) <= day <= date(2022, 4, 8):
            continue
        raw, actual, sha = payload(path)
        if ts != actual:
            raise ValueError(path)
        offset = raw.index(b"\ncountries={")
        owner = map_tags(raw, b"states", b"owner")[94]
        state = map_tags(raw, b"states", b"controller").get(94, owner)
        provinces = map_tags(raw, b"provinces", b"controller")
        row = dict(day=day.isoformat(), sha=sha, owner=owner, state=state, centre=provinces.get(5220, owner))
        for side in ("RUS", "UKR"):
            country = section(raw, side.encode(), 1, offset)
            divisions = data(country)
            row[side + "_centre"] = sum(q[0] == 5220 for q in divisions.values())
            row[side + "_city"] = sum(q[0] in groups["city"] for q in divisions.values())
            row[side + "_control"] = sum(provinces.get(p, owner) == side for p in groups["city"])
            flags = section(country, b"flags", 2)
            if side == "RUS":
                if day == date(2022, 2, 24):
                    north = {key: d[0] for key, d in divisions.items() if d[0] in groups["north_start"]}
                if not north:
                    raise ValueError("Missing February 24 northern deployment")
                original = north.keys() & divisions.keys()
                by_area = {k: {uid for uid in original if divisions[uid][0] in groups[k]}
                           for k in ("approach", "city", "centre", "west")}
                entered.update(by_area["city"])
                reached.update(by_area["centre"])
                row["north_initial"] = len(north)
                row["north_retained"] = len(original)
                for key, members in by_area.items():
                    row["north_" + key] = len(members)
                row["north_ever_city"] = len(entered)
                row["north_ever_centre"] = len(reached)
                for area in ("city", "centre"):
                    row["north_" + area + "_ids"] = " ".join(
                        f"{a}/{b}@{north[a, b]}" for a, b in sorted(by_area[area]))
                for label in ("RUS_failure_of_SMO", "RUS_retreated_from_Kyiv"):
                    row[label] = int(b"\n\t\t\t" + label.encode() + b"={" in flags)
        yield row


def border_trace(folders, groups):
    # Carry the same cohort across a verified restart. Check province overrides,
    # since the state controller may not change when only part of it is occupied.
    area = groups["kursk_bz"] | groups["kursk_adjacent"]
    vicinity = area | groups["sumy_adjacent"]
    first = {}
    previous = None
    for folder in folders:
        summary, _ = verify(folder)
        if previous is not None and previous != summary["seed"]:
            raise ValueError(f"Unrelated branch {folder}")
        for ts, path in saves(folder):
            raw, actual, _ = payload(path)
            if actual != ts:
                raise ValueError(path)
            offset = raw.index(b"\ncountries={")
            overrides = map_tags(raw, b"provinces", b"controller")
            owners = map_tags(raw, b"states", b"owner")
            # These four states have either RUS or RBZ as owner in these tests.
            if any(owners[s] not in ("RUS", "RBZ") for s in (625, 628, 588, 609)):
                raise ValueError(f"Unexpected owner in {path}")
            row = dict(day=date(*stamp(ts)[:3]).isoformat(), run=folder.name,
                       occupied=sum(overrides.get(p) == "UKR" for p in area))
            for tag in ("RUS", "UKR"):
                country = section(raw, tag.encode(), 1, offset)
                units = data(country)
                first.setdefault(tag, set(units))
                old = first[tag] & units.keys()
                row[tag + "_preexisting"] = sum(units[k][0] in vicinity for k in old)
                row[tag + "_inside"] = sum(v[0] in area for v in units.values())
                row[tag + "_guards"] = section(country, b"units", 2).count(b'override="Border Guards"')
                flags = section(country, b"flags", 2)
                for name in ("managed", "defending", "watch", "reclaim"):
                    row[tag + "_" + name] = int(b"\n\t\t\tes_ai_bz_" + name.encode() + b"={" in flags)
            yield row
        previous = summary["final"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("runs", nargs="+")
    p.add_argument("--motion", action="store_true")
    p.add_argument("--city", action="store_true", help="Record control near the capital, February 24 to April 8")
    p.add_argument("--border", help="CSV name for successive branches in the same campaign")
    p.add_argument("--only-verify", action="store_true")
    a = p.parse_args()
    out = a.root / "metrics"
    out.mkdir(exist_ok=True)
    groups = geography()
    geo = land_map() if a.motion else None
    folders = [a.root / name for name in a.runs]
    for folder in folders:
        report, lines = verify(folder)
        label = folder.name
        (out / (label + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / (label + ".log")).write_text("\n".join(lines) + "\n", encoding="utf-8")
        weekly = list(weekly_trace(lines))
        if weekly:
            write_csv(out / (label + "-weekly.csv"), weekly)
        if not a.only_verify:
            rows = list(summarize(folder, groups, date.min, date.max))
            write_csv(out / (label + ".csv"), rows)
        if a.city:
            write_csv(out / (label + "-city.csv"), list(city_trace(folder, groups)))
        if a.motion:
            result = analyze(folder, *geo, raw=True)
            (folder / "movement.json").write_text(json.dumps({label: result}, indent=2), encoding="utf-8")
        print(label, report["end"], "snapshots", report["count"], "gaps", report["gaps"],
              "matching log warnings", len(report["relevant_errors"]), flush=True)
    if a.border:
        write_csv(out / (a.border + ".csv"), list(border_trace(folders, groups)))


if __name__ == "__main__":
    main()
