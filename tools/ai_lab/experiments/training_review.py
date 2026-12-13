"""Separate the normal HOI4 training queue, field template changes and scripted formations."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import numeric, saves, section
from experiments.annual import REPO
from experiments.local_review import read
from experiments.movement import hour
from experiments.scenario_audit import verify, write_csv
from experiments.scenario_metrics import data, template_layouts
from replay import payload

SIDES = ("RUS", "UKR")
IDENTITY = re.compile(rb"\n\t+id=(\{ id=\d+ type=\d+ \})")
NAME = re.compile(rb'\n\t\tname="((?:[^"\\]|\\.)*)"')


def trial_overlay(bonus=False):
    """Log ordinary daily counters. The optional one-shot endowment is strictly a lab input."""
    change = """if = {
 limit = { is_ai = yes NOT = { has_country_flag = es_lab_pool } }
 set_country_flag = es_lab_pool
 add_manpower = 300000
 log = "LAB-POOL [This.GetTag] added=300000"
}""" if bonus else ""
    lines = ["on_actions = {"]
    for tag in SIDES:
        lines += [f" on_daily_{tag} = {{ effect = {{", "  " + change,
                  f'  log = "LAB-TRAIN {tag} target=[?ai_wants_divisions] field=[?num_divisions] mp=[?manpower_k] '
                  'deployed=[?deployed_army_manpower_k] queue=[?amount_manpower_in_deployment_queue] '
                  'bonus=[?modifier@ai_desired_divisions_factor] inf=[?num_equipment@infantry_equipment] '
                  'support=[?num_equipment@support_equipment]"', ' } }']
    return "\n".join(lines + ["}", ""])


def prepare(root):
    if root.resolve().is_relative_to(REPO):
        raise ValueError("Use an isolated lab root outside the mod")
    for name, bonus in (("measure", False), ("poolold", True)):
        path = root / "fixtures" / name / "common/on_actions/zz_es_lab_train.txt"
        if path.resolve().is_relative_to(REPO) or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Invalid fixture path: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(trial_overlay(bonus).encode("utf8"))


def catalog(raw):
    templates = {}
    for item in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        owner = re.search(rb'\n\t\tcountry="(RUS|UKR)"', item)
        if not owner:
            continue
        name = NAME.search(item)
        role = re.search(rb'\n\t\trole="(\w+)"', item)
        templates[IDENTITY.search(item)[1]] = dict(
            owner=owner[1].decode(),
            name=name[1].decode("utf8", "replace") if name else "?",
            role=role[1].decode() if role else "",
            obsolete=int(b"\n\t\tobsolete=yes" in item),
            cap=int(numeric(item, b"division_cap", 0)))
    return templates


def assigned_name(text):
    """Some templates use a generated override in place of a name_order."""
    if b"override_set_programmatically=yes" not in text:
        return None
    match = re.search(rb'\n\t+override="((?:[^"\\]|\\.)*)"', text)
    return match[1] if match else None


def queue(country, remember=None):
    """Remember only programmatic names actually observed in a training line."""
    items = []
    for block in section(country, b"deployment", 2).split(b"\n\t\t\tmilitary_deployment_conveyor={")[1:]:
        text = block.partition(b"\n\t\t\t}")[0]
        tid = re.search(rb"\n\t{4}division_template_id=(\{ id=\d+ type=\d+ \})", text)
        if not tid:
            continue
        for line in text.split(b"\n\t\t\t\tmilitary_deployment_line={")[1:]:
            identity = IDENTITY.search(line)
            items.append((tid[1], identity[1].decode() if identity else "?", numeric(line, b"training", 0)))
            name = assigned_name(line)
            if remember is not None and name:
                remember.add((tid[1], name))
    return items


def field(country, queued_names=frozenset()):
    result = {}
    for item in section(country, b"units", 2).split(b"\n\t\t\tdivision={")[1:]:
        text = item.partition(b"\n\t\t\t}")[0]
        uid = re.search(rb"\n\t{4}id=\{ id=(\d+) type=(\d+) \}", text)
        template = re.search(rb"\n\t{4}division_template_id=(\{ id=\d+ type=\d+ \})", text)
        if uid and template:
            k = int(uid[1]), int(uid[2])
            matched = (template[1], assigned_name(text)) in queued_names
            result[k] = dict(tid=template[1], scripted=numeric(text, b"script_id", -1) != -1,
                             numbered=b"name_order=" in text or matched, strength=numeric(text, b"strength", 0),
                             organisation=numeric(text, b"organisation", 0))
    if not result or len(result) != len(data(country)):
        raise ValueError("Missing field identities")
    return result


def events(log):
    result = []
    for line in log.splitlines():
        m = re.search(r"\[([\d.]+)\]: [^\[]*?LAB-TRAIN (RUS|UKR) (.*)", line)
        if not m:
            continue
        values = dict(re.findall(r"(\w+)=(-?[\d.]+)", m[3]))
        if not {"target", "field", "mp", "deployed", "queue"} <= values.keys():
            raise ValueError(line)
        result.append(dict(clock=m[1], tag=m[2], **values))
    return result


def other_tags(raw, ts):
    """The supply divisor is a global define. Observe every other army and queue."""
    offset = raw.index(b"\ncountries={")
    for m in re.finditer(rb"\n\t([A-Z0-9]{3})=\{\r?\n\t\tinstances_counter=", raw[offset:]):
        tag = m[1].decode()
        if tag in SIDES:
            continue
        c = section(raw, m[1], 1, offset + m.start())
        count = section(c, b"units", 2).count(b"\n\t\t\tdivision={")
        lines = len(queue(c))
        if b"es_ai_demand_adjustment=" in c or b"role=es_train_" in c:
            raise ValueError(f"Recruitment escaped to {tag}")
        if count or lines:
            yield dict(clock=ts, tag=tag, field=count, lines=lines,
                       target=numeric(section(c, b"ai", 2), b"num_wanted_divisions"))


def audit(folder, seed=None):
    report, _ = verify(folder)
    if report["gaps"] or report["relevant_errors"] or not report["historical"] or report["difficulty"] != "normal":
        raise ValueError(f"Invalid run: {report}")
    files = saves(folder)
    if seed:
        _, clock, digest = payload(seed)
        if digest != report["seed"]:
            raise ValueError("Wrong starting position")
        files = [(clock, seed)] + files
    elif report["seed"]:
        raise ValueError("Supply the source save for continuations")
    log = read(folder / "game.log")
    rows, points, changes, queues, others = [], [], [], [], []
    known, previous, layouts = {t: set() for t in SIDES}, {}, {}
    queued_names = {t: set() for t in SIDES}
    for n, (ts, f) in enumerate(files):
        raw, actual, digest = payload(f)
        if ts != actual or not ts.endswith(".2") or numeric(raw[:8192], b"speed") != 4:
            raise ValueError(f"Unexpected frame {ts}")
        if n and report["cadence"] == "daily" and hour(ts) - hour(files[n-1][0]) != 24:
            raise ValueError(f"Daily gap at {ts}")
        others.extend(other_tags(raw, ts))
        info, current = catalog(raw), template_layouts(raw)
        edited = {key for key in current.keys() & layouts.keys() if layouts[key] != current[key]}
        offset = raw.index(b"\ncountries={")
        for tag in SIDES:
            c = section(raw, tag.encode(), 1, offset)
            units = field(c, queued_names[tag])
            before = previous.get(tag, {})
            retained = before.keys() & units.keys()
            switched = [uid for uid in retained if units[uid]["tid"] != before[uid]["tid"]]
            rebuilt = [uid for uid in retained if units[uid]["tid"] in edited]
            new = units.keys() - known[tag] if n else set()
            mask = dict(clock=ts, tag=tag)
            counts = Counter(u["tid"] for u in units.values())
            waiting = queue(c, queued_names[tag])
            planned = Counter(tid for tid, _, _ in waiting)
            ai = section(c, b"ai", 2)
            requests = {role.decode(): int(val) for role, val in re.findall(
                rb"ai_strategy=\{ type=9 id=(\w+) value=(-?\d+)", ai)}
            for tid, identifier, progress in waiting:
                queues.append(dict(**mask, name=info.get(tid, {}).get("name", "?"), tid=tid.decode(),
                                   line=identifier, progress=progress))
            for tid, item in info.items():
                role = item["role"]
                if not (role.startswith("es_train_") or role == "es_reserve"):
                    continue
                if item["owner"] != tag:
                    continue
                points.append(dict(**mask, **item, tid=tid.decode(), field=counts[tid], lines=planned[tid],
                                   request=requests.get(role, 0)))
            for uid in sorted(new):
                u = units[uid]
                t = info.get(u["tid"], {})
                if u["scripted"] and t.get("role", "").startswith("es_train_"):
                    raise ValueError(f"Scripted unit using training template: {tag} {uid}")
                changes.append(dict(**mask, id=f"{uid[0]}/{uid[1]}", name=t.get("name", "?"),
                                    role=t.get("role", ""), scripted=int(u["scripted"]),
                                    numbered=int(u["numbered"]), strength=u["strength"], org=u["organisation"]))
            known[tag].update(units)
            rows.append(dict(**mask, sha=digest, target=numeric(ai, b"num_wanted_divisions"),
                             field=len(units), lines=len(waiting), added=len(new), switched=len(switched),
                             edited=len(rebuilt), phase=numeric(section(c, b"variables", 2), b"es_ai_phase", 0)))
            previous[tag] = units
        layouts = current
    signals = [row for row in events(log) if hour(row["clock"]) <= hour(files[-1][0])]
    if rows[-1]["sha"] != report["final"]:
        raise ValueError("Last digest mismatch")
    for key, group in (("roster", rows), ("training", points), ("appeared", changes), ("others", others),
                       ("queue", queues), ("signals", signals)):
        if group:
            write_csv(folder / ("recruit-" + key + ".csv"), group)
    for tag in SIDES:
        new = [r for r in changes if r["tag"] == tag]
        field_rows = [r for r in rows if r["tag"] == tag]
        targets = [int(s["target"]) for s in signals if s["tag"] == tag]
        print(folder.name, tag, "target", Counter(targets).most_common(3), "end", field_rows[-1]["target"],
              "peak lines", max(r["lines"] for r in field_rows),
              "switch/edit", sum(r["switched"] for r in field_rows), sum(r["edited"] for r in field_rows),
              "new roles", dict(Counter(r["role"] for r in new if r["role"].startswith("es_train_"))),
              "numbered", dict(Counter(r["name"] for r in new if not r["scripted"] and r["numbered"])), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--prepare", action="store_true", help="Create fresh private control and surplus profiles")
    args = parser.parse_args()
    if args.prepare:
        if args.names or args.seed:
            parser.error("Use --prepare separately, before launching trials")
        prepare(args.root)
    elif not args.names:
        parser.error("Choose at least one run to check")
    for name in args.names:
        if not name.isalnum():
            raise ValueError("Unknown run name")
        audit(args.root / name, args.seed)
