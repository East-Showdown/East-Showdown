"""Generate isolated, paired province-marker probes. No gameplay files are edited."""
import argparse
from pathlib import Path
import json


# (state, target, alternate). Empty inland provinces without VP/buildings
# in the July 1, 2023 reference save. Alternates test location specificity.
SITES = {
    "RUS": [(344, 9306, 7052), (558, 15093, 9192), (574, 9790, 14386),
            (592, 16755, 3119), (696, 10449, 12346), (698, 13469, 2261)],
    "UKR": [(66, 5197, 259), (135, 8157, 15640), (150, 1744, 7525),
            (170, 15663, 9157), (109, 4755, 2272), (147, 15555, 7524)],
}


def overlay(marker, buffers, forts, alternate=False, ratio=0.005, sites=SITES):
    if marker not in ("none", "pin", "land", "coastal", "inert", "full"):
        raise ValueError(marker)
    if not 0 < ratio <= 0.03:
        raise ValueError(ratio)
    building = {"land": "bunker", "coastal": "coastal_bunker"}.get(marker, "es_lab_pin")
    field = {"inert": "", "full": "naval_fort = 1"}.get(marker, "naval_fort = 0.01")
    # Keep the custom type registered in all arms to avoid changing the registry mid-series.
    files = {
        "common/buildings/zz_es_lab_marker.txt": f"""buildings = {{
    es_lab_pin = {{
        base_cost = 0
        per_level_extra_cost = 0
        show_on_map = 0
        hide_if_missing_tech = yes
        icon_frame = 8
        damage_factor = 0
        value = 1
        {field}
        level_cap = {{ province_max = 1 }}
    }}
}}
""",
        "common/technologies/zz_es_lab_marker.txt": """technologies = {
    es_lab_enable = {
        research_cost = 1
        allow = { always = no }
        enable_building = { building = es_lab_pin level = 1 }
    }
}
""",
        "common/defines/zz_es_lab_marker.lua":
            f"NDefines.NAI.AREA_DEFENSE_SETTING_FORTS = {str(forts).lower()}\n",
    }
    actions = ["on_actions = {"]
    policies = []
    for tag, rows in sites.items():
        actions.append(f"""    on_daily_{tag} = {{
        effect = {{
            if = {{
                limit = {{ is_ai = yes NOT = {{ has_country_flag = es_lab_started }} }}
                set_country_flag = es_lab_started
                set_technology = {{ es_lab_enable = 1 }}
                log = "ES-PIN {tag} mode={marker} buffers={int(buffers)} forts={int(forts)}"
""")
        for index, (state, pin, other) in enumerate(rows):
            target = other if alternate else pin
            if marker != "none":
                actions.append(f"""                {state} = {{
                    add_building_construction = {{
                        type = {building}
                        level = 1
                        province = {target}
                        instant_build = yes
                    }}
                }}""")
            if buffers:
                policies.append(f"""es_lab_order_{tag}_{state} = {{
    allowed = {{ original_tag = {tag} }}
    enable = {{ is_ai = yes has_country_flag = es_lab_started }}
    abort_when_not_enabled = yes
    ai_strategy = {{
        type = put_unit_buffers
        order_id = {81 + index}
        ratio = {ratio}
        states = {{ {state} }}
        subtract_invasions_from_need = no
        subtract_fronts_from_need = yes
    }}
}}""")
        actions.extend(["            }", "        }", "    }"])
    actions.append("}")
    files["common/on_actions/zz_es_lab_marker.txt"] = "\n".join(actions) + "\n"
    if policies:
        files["common/ai_strategy/zz_es_lab_marker.txt"] = "\n".join(policies) + "\n"
    return files


def prepare(root, label, **kwargs):
    if not label.isalnum():
        raise ValueError(label)
    dest = root.resolve() / "fixtures" / label
    if dest.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
        raise ValueError("Use an isolated profile directory outside the mod")
    files = overlay(**kwargs)
    dest.mkdir(exist_ok=False, parents=True)
    for rel, text in files.items():
        path = dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf8"))
    (dest / "settings.json").write_text(json.dumps(kwargs, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("label")
    parser.add_argument("--marker", default="none")
    parser.add_argument("--buffers", action="store_true")
    parser.add_argument("--forts", action="store_true")
    parser.add_argument("--alternate", action="store_true")
    parser.add_argument("--ratio", type=float, default=0.005)
    prepare(**vars(parser.parse_args()))
