"""Report actual AI intake, installed kits and line costs from archived East Showdown saves."""
import argparse
import json
from collections import Counter
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import numeric, saves, section
from experiments.local_review import read
from experiments.movement import hour
from experiments.annual import REPO, sha
from experiments.recruitment_stats import children, load
from experiments.scenario_decisions import blocks
from experiments.scenario_audit import verify, write_csv
from experiments.training_models import BATCH, MODELS, identity
from experiments.training_review import SIDES, catalog, queue, trial_overlay
from replay import payload

GEAR = re.compile(rb"id=\{ id=(\d+) type=70 \}\s+amount=([\d.]+)")
KIND = re.compile(rb"(?m)^\t(\w+)=\{\r?\n\t\tid=\{ id=(\d+) type=70 \}")
GROW = re.compile(r"\[([\d.]+)\]: [^\[\n]*?ES-GROW (RUS|UKR) released line=(\d) mobile=(\d) heavy=(\d)")
SUPPLY = re.compile(r"\[([\d.]+)\]: [^\[\n]*?ES-KIT (RUS|UKR) support=([\d.]+)")
TARGETS = {"support_equipment", "apc_chassis", "ifv_sov_chassis", "tank_sov_chassis",
           "imv_chassis", "imv_light_chassis", "artillery_equipment", "ifv_usa_chassis"}


def prepare_experiments(root, version):
    """Create throwaway price and scarcity experiments outside the mod."""
    root = root.resolve()
    if root.is_relative_to(REPO) or not re.fullmatch(r"[A-Za-z0-9_-]+", version):
        raise ValueError("Use an external lab directory and a frozen build name")
    source = root / "builds" / version
    events_file = Path("common/on_actions/zz_es_lab_train.txt")
    idea_file = Path("common/ideas/ES_ai_recruitment.txt")
    effect_file = Path("common/scripted_effects/ES_ai_recruitment.txt")
    effect = read(source / effect_file)
    pick = "\t\tes_ai_pick_models = yes"
    if effect.count(pick) != 1:
        raise ValueError("Unknown selection script")
    # Lower readings only, without deleting actual gear or editing the campaign save.
    adjustment = """        if = {
            limit = { date < 2023.4.1 }
            set_temp_variable = { es_budget_arv_chassis = 0 }
            set_temp_variable = { es_budget_sp_aa_chassis = 0 }
            clamp_temp_variable = { var = es_budget_ifv_sov_chassis max = 150 }
            clamp_temp_variable = { var = es_budget_apc_chassis max = 375 }
            log = "LAB-LEVEL [This.GetTag] reduced=1"
        }
        else_if = {
            limit = { date < 2023.5.1 }
            set_temp_variable = { es_budget_arv_chassis = 0 }
            set_temp_variable = { es_budget_afv_sov_chassis = 0 }
            set_temp_variable = { es_budget_imv_chassis = 0 }
            log = "LAB-LEVEL [This.GetTag] reduced=2"
        }
"""
    industry = ("effect = { if = { limit = { is_ai = yes NOT = { has_idea = es_ai_training_industry } } "
                "add_ideas = es_ai_training_industry }")
    output = {
        ("cost", events_file): trial_overlay().replace("effect = {", industry).encode(),
        ("cost", idea_file): (source / idea_file).read_bytes(),
        ("switch" + version, events_file): trial_overlay(True).encode(),
        ("switch" + version, effect_file): effect.replace(pick, adjustment + pick).encode(),
    }
    for (label, name), content in output.items():
        target = root / "fixtures" / label / name
        if not target.resolve().is_relative_to(root) or target.resolve().is_relative_to(REPO):
            raise ValueError(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(content)


def gear_catalog(raw, types):
    result = {}
    for name, idx in KIND.findall(section(raw, b"equipments", 0)):
        model = name.decode()
        result[idx] = (model, types.get(model, {}).get("archetype", model))
    return result


def issued(body, depth, models):
    total = Counter()
    for idx, amount in GEAR.findall(section(body, b"equipment", depth)):
        total[models[idx][1]] += float(amount)
    return total


def active_lines(country, models):
    for item in section(country, b"production", 2).split(b"\n\t\t\tmilitary_lines={")[1:]:
        body = item.partition(b"\n\t\t\t}")[0]
        match = re.search(rb"equipment_variant_index=\{ id=(\d+) type=70", body)
        if not match:
            continue
        model, category = models[match[1]]
        active = int(numeric(body, b"active_factories", 0))
        if active and category in TARGETS:
            yield dict(category=category, model=model, variant=match[1].decode(), factories=active,
                       cost=numeric(body, b"cost", 0), speed=numeric(body, b"speed", 0))


def expected_models(folder):
    """Read the exact role definitions tested by this trial, including older variants."""
    label = "common/ai_templates/ES_ai_recruitment.txt"
    settings = json.loads(read(folder / "settings.json"))
    root = folder.parent / "builds" / settings["variant"]
    if label in settings.get("overlay", {}):
        source = folder / "overlay" / label
    else:
        source = root / label
        if sha(source) != json.loads(read(root.with_suffix(".json")))["files"][label]:
            raise ValueError("Changed role definitions")
    expected = {}
    for name, _, _, group in blocks(read(source)):
        if not (name.startswith("es_train_") and name.endswith("_group")):
            continue
        key = name[len("es_train_"):-len("_group")]
        model = children(group)[f"es_train_{key}_model"]
        body = children(children(model)["target_template"])
        expected[key] = {
            part: Counter({k: int(q) for k, q in re.findall(r"(\w+)\s*=\s*(\d+)", body[part])})
            for part in ("regiments", "support", "regimental_support")
        }
    return expected


def saved_models(raw, info, expected):
    """A same-named player design does not prove the AI actually commissioned it."""
    keys = {}
    for record in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        tid = re.search(rb"\n\t\tid=(\{ id=\d+ type=\d+ \})", record)[1]
        if tid not in info or not info[tid]["role"].startswith("es_train_"):
            continue
        key = info[tid]["role"].removeprefix("es_train_")
        if key not in MODELS or key not in expected or info[tid]["owner"] not in identity(key)[1]:
            raise ValueError(f"Unrecognized or foreign role {key}")
        for group, exp in expected[key].items():
            actual = re.findall(rb"\n\t\t\t(\w+)=\{ x=", section(record, group.encode(), 2))
            if Counter(u.decode() for u in actual) != Counter(exp):
                raise ValueError(f"Unexpected saved layout {key}/{group}")
        keys[tid] = key
    return keys


def sample(country, tag, models, keys, info):
    counts = Counter()
    gear = Counter()
    inherited_us = 0
    for unit in section(country, b"units", 2).split(b"\n\t\t\tdivision={")[1:]:
        uid = re.search(rb"\n\t{4}division_template_id=(\{ id=\d+ type=\d+ \})", unit)
        if not uid:
            continue
        tid = uid[1]
        if tid not in keys:
            if tag == "UKR":
                inherited_us += issued(unit, 4, models)["ifv_usa_chassis"]
            continue
        if numeric(unit, b"script_id", -1) != -1:
            raise ValueError("Scripted formation changed role")
        counts[tid] += 1
        gear.update(issued(unit, 4, models))
    queued = Counter(tid for tid, _, _ in queue(country))
    inspected = Counter()
    for conveyor in section(country, b"deployment", 2).split(b"\n\t\t\tmilitary_deployment_conveyor={")[1:]:
        uid = re.search(rb"\n\t{4}division_template_id=(\{ id=\d+ type=\d+ \})", conveyor)
        if not uid or uid[1] not in keys:
            continue
        for line in conveyor.split(b"\n\t\t\t\tmilitary_deployment_line={")[1:]:
            inspected[uid[1]] += 1
            gear.update(issued(line, 6, models))
    if any(inspected[tid] != queued[tid] for tid in keys):
        raise ValueError("Incomplete deployment records")
    if tag == "UKR" and gear["ifv_usa_chassis"]:
        raise ValueError("US IFVs found in a new Ukrainian role")
    used = []
    for tid, key in keys.items():
        if info[tid]["owner"] != tag:
            continue
        family, _, tier, name = identity(key)
        limit = info[tid]["cap"]
        if info[tid]["name"] != name or limit <= 0 or counts[tid]+queued[tid] > limit:
            raise ValueError(f"Incorrect cap or name for {key}")
        used.append(dict(name=name, family=family, tier=tier, field=counts[tid], queue=queued[tid], cap=limit))
    for family, size in BATCH.items():
        if sum(r["cap"] for r in used if r["family"] == family) > size*150:
            raise ValueError("Per-family limit exceeded")
    return used, gear, inherited_us


def analyze(folder):
    report, _ = verify(folder)
    if report["gaps"] or report["relevant_errors"] or report["difficulty"] != "normal" or not report["historical"]:
        raise ValueError(f"Unverified run {folder.name}")
    raw_types = load()[1]
    expected = expected_models(folder)
    pictures, units, costs, intakes = [], [], [], []
    last_clock = saves(folder)[-1][0]
    log = read(folder / "game.log")
    for match in GROW.finditer(log):
        ts, tag, *levels = match.groups()
        if hour(ts) <= hour(last_clock):
            intakes.append(dict(clock=ts, tag=tag, **dict(zip(BATCH, map(int, levels)))))
    for tag in SIDES:
        issues = [float(amt) for ts, t, amt in SUPPLY.findall(log) if t == tag and hour(ts) <= hour(last_clock)]
        if len(issues) > 1 or sum(issues) > 4500:
            raise ValueError(f"Excess support equipment for {tag}")
    for ts, path in saves(folder):
        raw, actual, digest = payload(path)
        if actual != ts:
            raise ValueError("Wrong date")
        models = gear_catalog(raw, raw_types)
        info = catalog(raw)
        keys = saved_models(raw, info, expected)
        for tag in SIDES:
            country = section(raw, tag.encode(), 1, raw.index(b"\ncountries={"))
            meta = dict(clock=ts, tag=tag)
            used, gear, prior = sample(country, tag, models, keys, info)
            units.extend(dict(**meta, **r) for r in used)
            costs.extend(dict(**meta, **r) for r in active_lines(country, models))
            received = sum(float(v) for tick, t, v in SUPPLY.findall(log) if tag == t and hour(tick) <= hour(ts))
            pictures.append(dict(**meta, field=sum(r["field"] for r in used), queue=sum(r["queue"] for r in used),
                                 allocated=sum(r["cap"] for r in used), bonus=int(b"es_ai_training_industry" in country),
                                 draw=received, support=gear["support_equipment"], received_equipment=sum(gear.values()),
                                 us_ifv_new=gear["ifv_usa_chassis"], us_ifv_other=prior, sha256=digest))
    if digest != report["final"]:
        raise ValueError("Final frame mismatch")
    for key, rows in (("checks", pictures), ("variants", units), ("cost", costs), ("waves", intakes)):
        if rows:
            write_csv(folder / ("models-" + key + ".csv"), rows)
    print(folder.name, report["count"], "frames", len(intakes), "waves", "end", [
        (r["tag"], r["field"], r["queue"], r["draw"], r["us_ifv_new"], r["us_ifv_other"]) for r in pictures[-2:]
    ], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("names", nargs="*")
    cli.add_argument("--prepare", metavar="BUILD")
    args = cli.parse_args()
    if args.prepare and not args.names:
        prepare_experiments(args.root, args.prepare)
    elif not args.names or args.prepare:
        cli.error("Choose either --prepare BUILD or one or more run names")
    for name in args.names:
        if not name.isalnum():
            cli.error("Invalid run name")
        analyze(args.root / name)
