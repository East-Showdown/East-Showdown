"""Measure the locations and actual combat of units in text saves, including WGN."""
import argparse
from collections import Counter
import csv
from datetime import date
from pathlib import Path
import re

if __package__:
    from .annual_metrics import numeric, payload, roles, saves, section, stamp, unit_data
    from .annual_events import battles
else:
    from annual_metrics import numeric, payload, roles, saves, section, stamp, unit_data
    from annual_events import battles

ROOT = Path(__file__).resolve().parents[3]
TAGS = ("RUS", "UKR", "WGN")
# These groups overlap deliberately. City province, state and approaches are separate.
GROUPS = {
    "gomel": (398, 399, 400, 402), "north_start": (399, 400),
    "approach": (73, 86), "city": (94,), "east_bank": (83, 87, 95, 98),
    "korosten": (67,), "west": (67, 81, 88, 114), "crimea_start": (704, 705, 706),
    "first": (145, 978), "second": (165, 911),
    "kursk_bz": (628, 625), "belgorod_bz": (120, 621),
    "sumy_adjacent": (939, 944), "kursk_adjacent": (588, 609),
    "belgorod_adjacent": (573, 559), "kharkiv_adjacent": (922,),
    "west_start": (401, 549, 550, 551, 552, 1060, 1061, 1062, 1063, 1064, 1065, 1066, 1067),
}
REGIONS = {
    "crimea": (28, 113, 114, 115), "donbas": (31, 63, 116, 117, 118, 119, 120),
    "kharkiv": (44, 121, 122), "south": (27, 56, 57, 106, 107, 108, 109, 110, 111, 112),
    "central": (23, 147), "sumy": (65, 150), "kursk": (76, 125, 126, 127),
    "belgorod": (37, 123, 124), "bryansk": (77, 128, 129),
    "northwest": (69, 70), "lower_right": (56, 112, 61, 153),
    "lower_left": (27, 57, 107, 106, 109, 108, 62, 152),
}
PARTS = re.compile(rb"\n\t{4}(id|location|division_template_id|organisation|strategic_redeployment)=([^\n\r]+)")
IDENTITY = re.compile(rb"\{ id=(\d+) type=(\d+) \}")
PATH = re.compile(rb"\n\t{4}path=\{([^}]*)\}")
LONG = 12


def geography():
    groups = {"centre": {5220}}
    for subfolder, index in [("history/states", GROUPS), ("map/strategicregions", REGIONS)]:
        records = {}
        for p in (ROOT / subfolder).glob("*.txt"):
            text = re.sub(r"#.*", "", p.read_text(encoding="utf-8-sig", errors="replace"))
            m = re.search(r"\bprovinces\s*=\s*\{([^}]+)\}", text)
            if m:
                number = int(re.search(r"\bid\s*=\s*(\d+)", text)[1])
                records[number] = set(map(int, re.findall(r"\d+", m[1])))
        for group, numbers in index.items():
            groups[group] = set.union(*(records[n] for n in numbers))
    return groups


def data(block):
    result = {}
    for unit in section(block, b"units", 2).split(b"\n\t\t\tdivision={")[1:]:
        body = unit.partition(b"\n\t\t\t}")[0]
        values = dict(PARTS.findall(body))
        uid = IDENTITY.fullmatch(values.get(b"id", b""))
        if uid and b"location" in values:
            path = PATH.search(body)
            result[int(uid[1]), int(uid[2])] = (int(values[b"location"]), values.get(b"division_template_id"),
                                                float(values.get(b"organisation", 0)),
                                                values.get(b"strategic_redeployment") == b"yes",
                                                len(path[1].split()) if path else 0,
                                                b"\n\t\t\t\tretreat=yes" in body)
    return result


def factory_use(block):
    """Read line-level assigned factories and resource amounts, not requested priorities."""
    counts = Counter()
    for item in section(block, b"production", 2).split(b"\n\t\t\tmilitary_lines={")[1:]:
        line = item.partition(b"\n\t\t\t}")[0]
        active = int(numeric(line, b"active_factories", 0))
        counts["mil_active"] += active
        resource = re.search(rb"resource=electronic\s+amount=([\d.]+)\s+need=([\d.]+)", line)
        if resource:
            counts["el_factories"] += active
            counts["el_used"] += float(resource[1])
            counts["el_missing"] += float(resource[2])
    return {key: counts[key] for key in ("mil_active", "el_factories", "el_used", "el_missing")}


def template_layouts(raw):
    """Exclude counters, practice, labels, stock and obsolete status from layout changes."""
    result = {}
    for template in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        key = re.search(rb"\n\t\tid=(\{ id=\d+ type=\d+ \})", template)
        if key:
            result[key[1]] = tuple(section(template, field, 2).strip()
                                   for field in (b"regiments", b"regimental_support", b"support"))
    return result


def training(block):
    queue = section(block, b"deployment", 2).split(b"\n\t\t\tmilitary_deployment_conveyor={")[1:]
    names = []
    lines = 0
    for item in queue:
        item = item.partition(b"\n\t\t\t}")[0]
        name = re.search(rb'\n\t\t\t\tname="([^"]*)"', item)
        if name:
            names.append(name[1].decode("utf-8", "replace"))
        lines += item.count(b"\n\t\t\t\tmilitary_deployment_line={")
    return dict(queues=len(queue), training_lines=lines, training_names=" | ".join(sorted(set(names))))


def reserve_template(raw):
    """Identify the tested reserve template in each country's own namespace."""
    templates = {}
    for item in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        if not re.search(rb'\n\t\tname="(?:Rezervny[yi] batalion|AI Lab reserve (?:RUS|UKR))"', item):
            continue
        nation = re.search(rb'\n\t\tcountry="(RUS|UKR)"', item)
        key = re.search(rb"\n\t\tid=(\{ id=\d+ type=\d+ \})", item)
        if nation and key:
            templates[nation[1].decode()] = key[1]
    return templates


def reserve_training(block, template):
    """Read progress only inside conveyors for the exact template ID."""
    ids, progress = [], []
    if template:
        for entry in section(block, b"deployment", 2).split(b"\n\t\t\tmilitary_deployment_conveyor={")[1:]:
            item = entry.partition(b"\n\t\t\t}")[0]
            if b"\n\t\t\t\tdivision_template_id=" + template not in item:
                continue
            for line in item.split(b"\n\t\t\t\tmilitary_deployment_line={")[1:]:
                key = re.search(rb"\n\t{5}id=\{ id=(\d+) type=(\d+) \}", line)
                ids.append((key[1] + b"/" + key[2]).decode() if key else "?")
                progress.append(numeric(line, b"training", 0))
    return dict(reserve_lines=len(ids), reserve_queue_ids=" ".join(ids),
                reserve_max_progress=max(progress, default=0))


def ai_records(country, groups):
    """The engine can keep a concentration target while ordinary orders attack elsewhere."""
    ai = section(country, b"ai", 2)
    targets = []
    for entry in ai.split(b"\n\t\t\tforce_concentration_target={")[1:]:
        target = numeric(entry.partition(b"\n\t\t\t}")[0], b"target")
        if target and target > 0:
            targets.append(int(target))
    row = dict(wanted_divisions=numeric(ai, b"num_wanted_divisions"),
               edit_desire=numeric(ai, b"desire_update_land_template"),
               fc_targets=len(targets), fc_target_ids=" ".join(map(str, targets)))
    for k in ("centre", "city", "approach", "west", "donbas", "south", "kharkiv", "sumy"):
        row["fc_" + k] = sum(target in groups[k] for target in targets)
    return row


def summarize(folder, groups, start, stop):
    last_day, prev, initial = None, {}, None
    old_layouts = {}
    seen_ids = set()
    for ts, path in saves(folder):
        day = date(*stamp(ts)[:3])
        if day < start or day > stop:
            continue
        if last_day is None or (day - last_day).days != 1:
            prev = {}
            old_layouts = {}
        raw, actual, _ = payload(path)
        if stamp(actual) != stamp(ts):
            raise ValueError(f"Save date mismatch: {path}")
        offset = raw.index(b"\ncountries={")
        layouts = template_layouts(raw)
        reserve_ids = reserve_template(raw)
        changed = {key for key in layouts.keys() & old_layouts.keys() if layouts[key] != old_layouts[key]}
        countries = {t: section(raw, t.encode(), 1, offset) for t in TAGS}
        armies = {t: data(block) for t, block in countries.items()}
        if initial is None:
            initial = {t: set(army) for t, army in armies.items()}
        by_id = {uid: t for t, army in armies.items() for uid in army}
        attacks, defends, _ = roles(raw, by_id)
        logged = Counter((side, pos) for _, side, pos, *_ in battles(raw, ts))
        for t, units in armies.items():
            block = countries[t]
            variables = section(block, b"variables", 2)
            flags = section(block, b"flags", 2)
            row = dict(day=day.isoformat(), tag=t, units=len(units),
                       phase=numeric(variables, b"es_ai_phase", 0),
                       plan=numeric(variables, b"es_ai_plan", 0),
                       stage=numeric(variables, b"es_ai_wgn_stage", 0),
                       templates=block.count(b"\n\t\tdivision_template_id="),
                       org_zero=sum(info[2] == 0 for info in units.values()),
                       rail=sum(info[3] for info in units.values()))
            for flag in ("es_ai_wgn_active", "es_ai_kyiv_heavy", "es_ai_electronics_tight",
                         "es_ai_bz_managed", "es_ai_bz_defending", "es_ai_bz_reinforced", "es_ai_bz_watch"):
                row[flag] = int(b"\n\t\t\t" + flag.encode() + b"={" in flags)
            row.update(factory_use(block))
            row.update(training(block))
            row.update(ai_records(block, groups))
            row["wgn_assigned"] = None
            row["wgn_front_orders"] = None
            if t == "WGN":
                wgn = unit_data(block)
                if wgn.keys() != units.keys():
                    raise ValueError(f"Cannot match WGN assignments in {path}")
                row["wgn_assigned"] = sum(bool(unit[6]) for unit in wgn.values())
                row["wgn_front_orders"] = len({order for u in wgn.values() for order in u[6]})
            for variable in ("es_ai_electronic", "es_ai_reserve_draws", "es_ai_issued_infantry",
                             "es_ai_issued_support", "es_ai_issued_protection", "es_ai_issued_uniform",
                             "es_ai_bz_zone", "es_ai_bz_sector", "es_ai_bz_rating"):
                row[variable] = numeric(variables, variable.encode(), 0)
            prior = prev.get(t, {})
            retained = units.keys() & prior.keys()
            row["retained"] = len(retained)
            converted = {k for k in retained if units[k][1] != prior[k][1]}
            row["converted"] = len(converted)
            row["layout_changed"] = sum(units[k][1] in changed for k in retained - converted)
            row["converted_to_zero"] = sum(units[k][2] == 0 < prior[k][2] for k in converted)
            row["converted_org_drop"] = sum(units[k][2] < prior[k][2] / 2 for k in converted)
            reserve = reserve_ids.get(t, b"")
            uses_reserve = {k for k, v in units.items() if v[1] == reserve}
            row["reserve_present"] = int(bool(reserve))
            row["reserve_active"] = len(uses_reserve)
            row["reserve_conversions"] = len(uses_reserve & converted)
            row["reserve_initial"] = len(uses_reserve & initial[t])
            row["reserve_ids"] = " ".join(f"{a}/{b}" for a, b in sorted(uses_reserve))
            # A first sighting after a gap cannot be tied to a queue event.
            new = uses_reserve - seen_ids if prev else set()
            row["reserve_first_ids"] = " ".join(f"{a}/{b}" for a, b in sorted(new))
            row.update(reserve_training(block, reserve))
            # Long routes are a proxy for transfers. They include legitimate responses.
            free = units.keys() - attacks.keys() - defends
            free = {k for k in free if not units[k][5]}
            long_paths = {k for k in free if units[k][4] >= LONG}
            row["out_of_combat"] = len(free)
            row["long_paths"] = len(long_paths)
            row["long_rail"] = sum(units[k][3] for k in long_paths)
            row["long_entries"] = sum(prior[k][4] < LONG for k in long_paths & retained)
            locations = Counter(info[0] for info in units.values())
            original = Counter(units[k][0] for k in units.keys() & initial[t])
            targets = Counter(attacks[k] for k in units.keys() & attacks.keys())
            row["attack"] = sum(targets.values())
            row["defend"] = len(units.keys() & defends)
            for name, group in groups.items():
                row[name] = sum(locations[p] for p in group)
                row["att_" + name] = sum(targets[p] for p in group)
                if name in ("centre", "city", "approach", "west", "donbas", "south", "kursk_bz", "belgorod_bz"):
                    row["logged_" + name] = (sum(logged[t, p] for p in group) if t != "WGN" else "")
                if name in ("sumy_adjacent", "kursk_adjacent", "kursk_bz", "belgorod_adjacent",
                            "kharkiv_adjacent", "belgorod_bz"):
                    row["initial_" + name] = sum(original[p] for p in group)
            yield row
        seen_ids.update(by_id)
        prev = armies
        old_layouts = layouts
        last_day = day


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folders", type=Path, nargs="+")
    p.add_argument("--start", type=date.fromisoformat, default=date.min)
    p.add_argument("--stop", type=date.fromisoformat, default=date.max)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    groups = geography()
    for folder in args.folders:
        rows = list(summarize(folder, groups, args.start, args.stop))
        if not rows:
            raise ValueError(f"No saves in {folder}")
        dest = args.out / f"{folder.name}.csv" if args.out else folder / "scenario.csv"
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("w", newline="", encoding="utf-8") as stream:
            w = csv.DictWriter(stream, fieldnames=rows[0])
            w.writeheader()
            w.writerows(rows)
        r = [row for row in rows if row["tag"] == "RUS"]
        print(folder.name, len(r), {k: sum(row[k] for row in r)
              for k in ("approach", "city", "west", "att_city", "att_centre", "att_west")}, flush=True)


if __name__ == "__main__":
    main()
