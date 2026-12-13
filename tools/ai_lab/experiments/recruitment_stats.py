"""Compare East Showdown game templates on a fixed inventory; this is not combat simulation."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import section
from experiments.scenario_decisions import blocks, read
from experiments.scenario_audit import write_csv
from replay import payload

ROOT = Path(__file__).resolve().parents[3] / "common/units"
STATS = ("soft_attack", "hard_attack", "defense", "breakthrough", "hardness", "build_cost_ic")
LINE = ("infantry", "apc", "ifv_sov", "tank_sov", "towed_art", "sp_art")
SUPPORT = ("engineer", "field_hospital", "logistics_company", "signal_company", "artillery")
REGIMENT = ("mortar", "atgm", "sniper")


def children(body):
    return {name: child for name, _, _, child in blocks(body)}


def scalars(body):
    bits = list(body)
    for _, a, b, _ in blocks(body):
        # Leave a delimiter after the opening assignment. Otherwise
        # categories = { ... } swallows the following combat_width token.
        bits[a:b+1] = "{" + " " * (b - a)
    return dict(re.findall(r"\b(\w+)\s*=\s*([-.\w]+)", "".join(bits)))


def definitions(folder, key):
    out = {}
    for path in sorted(folder.glob("*.txt")):
        for name, _, _, body in blocks(read(path)):
            if name == key:
                out.update(children(body))
    return out


def stat_map(record):
    return Counter({k: float(v) for k, v in record.items() if k in STATS and re.fullmatch(r"[-.\d]+", v)})


def load():
    units = definitions(ROOT, "sub_units")
    battalions = {k: (scalars(v), Counter({key: int(n) for key, n in
                  re.findall(r"(\w+)\s*=\s*(\d+)", children(v).get("need", ""))}))
                  for k, v in units.items() if k in (*LINE, *SUPPORT, *REGIMENT, "maintenance_company")}
    gear = {k: scalars(v) for k, v in definitions(ROOT / "equipment", "equipments").items()}
    modules = {}
    for name, body in definitions(ROOT / "equipment/modules", "equipment_modules").items():
        values = children(body)
        modules[name] = tuple(stat_map(scalars(values.get(key, ""))) for key in ("add_stats", "multiply_stats"))
    return battalions, gear, modules


def inventory(raw, tag, gear, modules):
    country = section(raw, tag.encode(), 1, raw.index(b"\ncountries={"))
    stock = {int(i): float(v) for i, v in re.findall(rb"id=\{ id=(\d+) type=70 \}\s+amount=([\d.]+)",
                                                      section(country, b"equipments", 3))}
    weights, sums = Counter(), defaultdict(Counter)
    for m in re.finditer(rb"(?ms)^\t(\w+)=\{\r?\n\t\tid=\{ id=(\d+) type=70 \}(.*?)^\t\}",
                         section(raw, b"equipments", 0)):
        name, amount = m[1].decode(), stock.get(int(m[2]), 0)
        if not amount or name not in gear:
            continue
        archetype = gear[name].get("archetype", name)
        values = stat_map(gear.get(archetype, {}))
        values = Counter({**values, **stat_map(gear[name])})
        multipliers = Counter()
        for module in re.findall(rb"\w+=(\w+)", section(m[3], b"modules", 2)):
            if module.decode() in modules:
                add, multiply = modules[module.decode()]
                values.update(add)
                multipliers.update(multiply)
        weights[archetype] += amount
        for key in STATS:
            sums[archetype][key] += amount * values[key] * (1 + multipliers[key])
    return weights, {k: Counter({s: v / weights[k] for s, v in row.items()}) for k, row in sums.items()}


def evaluate(layout, support, battalions, weights, equipment):
    needs, score = Counter(), Counter()
    for battalion in (*layout, *support):
        stats, required = battalions[battalion]
        needs.update(required)
        for k in ("max_strength", "max_organisation", "combat_width", "manpower"):
            score[k] += float(stats.get(k, 0))
        for k in STATS[:5]:
            if k == "hardness" and battalion not in layout:
                continue
            value = sum(equipment[what][k] for what in required)
            score[k] += value * (1 + float(stats.get(k, 0)))
    score["max_organisation"] /= len(layout) + len(support)
    score["hardness"] /= len(layout)
    score["ic"] = sum(n * equipment[k]["build_cost_ic"] for k, n in needs.items())
    score["sets"] = min(int(weights[k] / n) for k, n in needs.items())
    return {key: round(value, 3) for key, value in score.items()}


def compare(seed, out):
    raw, _, _ = payload(seed)
    battalions, gear, mods = load()
    rows = []
    for tag in ("RUS", "UKR"):
        weights, equipment = inventory(raw, tag, gear, mods)
        for first, second in combinations(LINE, 2):
            for a, b in ((first, second), (second, first)):
                layout = (a,) * 3 + (b,) * 2
                for maintenance in (False, True):
                    support = SUPPORT + REGIMENT + (("maintenance_company",) if maintenance else ())
                    result = evaluate(layout, support, battalions, weights, equipment)
                    rows.append(dict(tag=tag, main=a, secondary=b, maintenance=int(maintenance), **result))
        for label, layout, support in [
            ("reserve", ("infantry",) * 3, SUPPORT[:3]),
            ("standard", ("infantry",) * 5, SUPPORT + REGIMENT + ("maintenance_company",)),
        ]:
            rows.append(dict(tag=tag, main=label, secondary="", maintenance=int(label == "standard"),
                             **evaluate(layout, support, battalions, weights, equipment)))
    write_csv(out, rows)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    print(len(compare(args.seed, args.out)), "candidate rows, including reference layouts")
