"""Extract literal front and order state from a text-format experiment snapshot."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median


ID = r"\{\s*id=(\d+)\s+type=(\d+)\s*\}"
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\n]*|[{}]', re.DOTALL)
ORDER_STATE = {
    "execute_order", "execute", "execution", "execution_type", "executing",
    "active", "activated", "starting_date", "creation_date", "plan_value", "route_is_ok",
}


def blocks(text, key, level=None):
    indent = rf"\t{{{level}}}" if level is not None else r"\t+"
    opening = re.compile(rf"^({indent}){re.escape(key)}=\{{\s*?\n", re.MULTILINE)
    for match in opening.finditer(text):
        tabs = match[1]
        depth = 1
        for token in TOKEN.finditer(text, match.end()):
            if token[0] == "{":
                depth += 1
            elif token[0] == "}":
                depth -= 1
                if depth == 0:
                    yield match.start(), token.end(), len(tabs), text[match.end():token.start()]
                    break
        else:
            raise ValueError(f"Unclosed {key} block")


def fields(text, level):
    pattern = rf"^\t{{{level}}}(\w+)=([^\n]+)$"
    return dict(re.findall(pattern, text, re.MULTILINE))


def object_id(value):
    if value is None:
        return None
    match = re.fullmatch(ID, value.strip())
    return [int(match[1]), int(match[2])] if match else None


def atoms(text, key, level):
    atom_list = next(blocks(text, key, level), None)
    if atom_list is not None:
        return atom_list[3].split()
    field = fields(text, level).get(key, "")
    two_braces = field.strip().startswith("{") and field.strip().endswith("}")
    return field.strip()[1:-1].split() if two_braces else []


def order_states(theatre, movement=False):
    groups = []
    for kind in ("orders_group", "field_marshal_group"):
        for start, end, depth, data in blocks(theatre, kind):
            groups.append((start, end, fields(data, depth + 1)))
    groups.sort(key=lambda group: group[0])

    orders = []
    for start, _, depth, order in blocks(theatre, "order_instance"):
        entry = fields(order, depth + 1)
        owner = next((group for low, high, group in reversed(groups) if low < start < high), {})
        scheduled = re.findall(rf"^\t{{{depth + 1}}}scheduled_member={ID}", order, re.MULTILINE)
        orders.append({
            "instance": int(entry["instance_id"]) if "instance_id" in entry else None,
            "type": entry.get("type"),
            "group": object_id(owner.get("id")),
            "front": object_id(entry.get("root_front")),
            "root_section": entry.get("root_section"),
            "operation": entry.get("operation", "").strip('"') or None,
            "virtual_creator": int(entry["virtual_creator"]) if "virtual_creator" in entry else None,
            "scheduled_members": [[int(a), int(b)] for a, b in scheduled],
            "state": {key: entry[key] for key in sorted(entry.keys() & ORDER_STATE)},
            "group_state": {key: owner[key] for key in sorted(owner.keys() & ORDER_STATE)},
        })
        if movement:
            orders[-1]["cohesion_type"] = owner.get("cohesion_type")
    by_instance = {order["instance"]: order for order in orders if order["instance"] is not None}
    for order in orders:
        origin = by_instance.get(order["virtual_creator"], {})
        order["front"] = order["front"] or origin.get("front")
    return orders


def movement_summary(units):
    dug_in = [unit["dig_in"] for unit in units if unit["dig_in"] is not None]
    return {
        "division_records": len(units),
        "with_path": sum(unit["has_path"] for unit in units),
        "strategic_redeployment": sum(unit["strategic_redeployment"] for unit in units),
        "retreat": sum(unit["retreat"] for unit in units),
        "dig_in_absent": len(units) - len(dug_in),
        "dig_in_positive": sum(value > 0 for value in dug_in),
        "median_saved_dig_in": median(dug_in) if dug_in else None,
    }


def extract(path, tag, opponents, *, movement=False):
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("HOI4txt\n"):
        raise ValueError("Expected a text-format HOI4 save")
    if not re.search(r'checksum="[0-9a-f]+"\s*$', text[-256:]):
        raise ValueError("Snapshot appears incomplete")
    stamp = re.search(r'^date="([\d.]+)"$', text[:4096], re.MULTILINE)
    version = re.search(r'^version="([^"]+)"$', text[:4096], re.MULTILINE)
    countries = next(blocks(text, "countries", 0), None)
    if countries is None:
        raise ValueError("Snapshot has no top-level countries block")
    country = next(blocks(countries[3], tag, 1), None)
    if country is None:
        raise ValueError(f"Snapshot has no matching country {tag}")
    unit_set = next(blocks(country[3], "units", 2), None)
    locations = {}
    movement_records = {}
    division_count = 0
    if unit_set is not None:
        for _, _, depth, division in blocks(unit_set[3], "division", 3):
            division_count += 1
            unit = fields(division, depth + 1)
            unit_id = object_id(unit.get("id"))
            if unit_id and unit.get("location", "").isdigit():
                locations[tuple(unit_id)] = int(unit["location"])
            if movement and unit_id:
                movement_records[tuple(unit_id)] = {
                    "has_path": bool(atoms(division, "path", depth + 1)) if "path" in unit else False,
                    "strategic_redeployment": unit.get("strategic_redeployment") == "yes",
                    "retreat": unit.get("retreat") == "yes",
                    "dig_in": float(unit["dig_in"]) if "dig_in" in unit else None,
                }
    theatre_set = next(blocks(country[3], "theatres", 2), None)
    front_rows = []
    order_counts = Counter()
    cohesion_counts = Counter()
    if theatre_set is not None:
        for _, _, depth, theatre in blocks(theatre_set[3], "theatre", 3):
            orders = order_states(theatre, movement)
            order_counts.update(order["type"] for order in orders)
            if movement:
                cohesion_counts.update(
                    fields(group, group_depth + 1).get("cohesion_type", "absent")
                    for _, _, group_depth, group in blocks(theatre, "orders_group")
                )
            for _, _, front_depth, front in blocks(theatre, "front", depth + 1):
                front_fields = fields(front, front_depth + 1)
                enemy_tags = [value.strip('"') for value in atoms(front, "enemies", front_depth + 1)]
                if opponents and not opponents.intersection(enemy_tags):
                    continue
                front_id = object_id(front_fields.get("id"))
                related = [order for order in orders if front_id is not None and order["front"] == front_id]
                scheduled = {
                    tuple(member) for order in related for member in order["scheduled_members"]
                }
                provinces = {int(value) for value in atoms(front, "provinces", front_depth + 1)}
                front_rows.append({
                    "theatre": object_id(fields(theatre, depth + 1).get("id")),
                    "front": front_id,
                    "opponents": enemy_tags,
                    "province_count": len(provinces),
                    "distinct_scheduled_members": len(scheduled),
                    "scheduled_members_on_front_provinces": sum(locations.get(member) in provinces for member in scheduled),
                    "orders": related,
                })
                if movement:
                    front_rows[-1]["movement"] = movement_summary([
                        movement_records[member] for member in scheduled if member in movement_records
                    ])
    result = {
        "date": stamp[1] if stamp else None,
        "version": version[1] if version else None,
        "country": tag,
        "division_records": division_count,
        "theatre_order_types": dict(order_counts),
        "fronts": front_rows,
    }
    if movement:
        result["movement"] = movement_summary(list(movement_records.values()))
        result["order_group_cohesion"] = dict(cohesion_counts)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("save", type=Path)
    parser.add_argument("country")
    parser.add_argument("opponents", nargs="*")
    parser.add_argument("--movement", action="store_true", help="Include saved cohesion, routes and entrenchment counts")
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.save, args.country, set(args.opponents), movement=args.movement), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
