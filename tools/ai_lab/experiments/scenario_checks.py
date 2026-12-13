"""Test fixtures for isolated AI Lab overlays. Never install in the playable mod."""
from pathlib import Path
import argparse
import re

ROOT = Path(__file__).resolve().parents[3]


def reserve_checks():
    cases = [
        ("enough", 10000, 10000, 0, 700, 0),
        ("covered", 10000, 8000, 2500, 700, 0),
        ("small", 10000, 9800, 0, 100, 0),
        ("net", 10000, 9500, 150, 700, 52),
        ("cap", 10000, 0, 0, 4000, 100),
        ("empty", 10000, 8000, 0, 0, 0),
        ("pool", 10000, 3000, 0, 80.71, 80),
        ("round", 10000, 3000, 0, 80, 80),
    ]
    return "\n".join(f"""set_temp_variable = {{ es_required = {need} }}
set_temp_variable = {{ es_field = {field} }}
set_temp_variable = {{ es_stock = {stock} }}
set_temp_variable = {{ es_pool = {pool} }}
es_ai_reserve_amount = yes
log = "ES-TEST {label} got=[?es_issue] expected={answer}" """
                     for label, need, field, stock, pool, answer in cases)


def observer():
    blocks = []
    for tag in ("RUS", "UKR"):
        lines = [f"on_daily_{tag} = {{ effect = {{",
                 'log = "ES-SAMPLE [This.GetTag] el=[?resource@electronic] needed=[?resource_consumed@electronic] '
                 'made=[?resource_produced@electronic] imp=[?resource_imported@electronic] '
                 'exp=[?resource_exported@electronic] mk=[?num_of_military_factories] training=[?amount_manpower_in_deployment_queue]"']
        for item in ("infantry", "uniform", "body_armor", "support"):
            lines.append(f'log = "ES-STOCK [This.GetTag] {item} stock=[?num_equipment@{item}_equipment] '
                         f'target=[?num_target_equipment_in_armies@{item}_equipment] field=[?num_equipment_in_armies@{item}_equipment]"')
        blocks.extend(lines + ["} }"])
    return "\n".join(blocks)


def wgn_fixture():
    """Exercise the real stage selector in a disposable save with synthetic control changes."""
    scope = (ROOT / "common/scripted_triggers/ES_ai_wgn.txt").read_text(encoding="utf-8-sig")
    lists = re.findall(r"\bstates\s*=\s*\{([\d\s]+)\}", scope)
    states = max((s.split() for s in lists), key=len)
    if len(set(states)) != 66:
        raise ValueError("Check the WGN state list against this map")
    clear = "\n".join(f"{s} = {{ if = {{ limit = {{ is_controlled_by = UKR }} set_state_controller_to = RUS }} }}"
                      for s in states)
    first = "RUS = { set_province_controller = 18667 set_province_controller = 17648 }"
    second = "RUS = { set_province_controller = 6711 set_province_controller = 18294 }"
    # A September continuation may already have cleared both second-stage
    # provinces. Establish each positive control before asking for its stage.
    second_open = "UKR = { set_province_controller = 18294 }"
    cases = ((1, "UKR = { set_province_controller = 17648 }"), (2, first + "\n" + second_open),
             (3, first + "\n" + second), (0, clear + "\n" + first + "\n" + second),
             (1, "UKR = { set_province_controller = 17648 }"))
    out = ["on_daily_WGN = { effect = {",
           "add_to_variable = { es_ai_lab_step = 1 }"]
    for step, (expected, effects) in enumerate(cases, 1):
        out.append(f"""if = {{
            limit = {{ check_variable = {{ es_ai_lab_step = {step} }} }}
            {effects}
            es_ai_wgn_tick = yes
            if = {{
                limit = {{ es_ai_wgn_in_war = yes check_variable = {{ es_ai_wgn_stage = {expected} }} }}
                log = "ES-TEST PASS wgn step={step} stage=[?es_ai_wgn_stage]"
            }}
            else = {{ log = "ES-TEST FAIL wgn step={step} expected={expected} stage=[?es_ai_wgn_stage]" }}
        }}""")
    return "\n".join(out + ["} }"])


def border_fixture(tag, mode):
    # Inject a late-game readiness opportunity in an isolated existing war.
    # This tests the actual selector and shared mission, not natural frequency.
    setup = ""
    if tag == "UKR":
        setup = """
            clr_country_flag = UKR_bz_breakthrough_unlocked
            if = { limit = { es_ai_bz_permitted = yes } log = "ES-TEST FAIL locked" }
            else = { log = "ES-TEST PASS locked" }
            set_country_flag = UKR_bz_breakthrough_unlocked
        """
    cancellation = ""
    if mode == "cancel":
        cancellation = """
        if = {
            limit = { has_country_flag = { flag = es_ai_lab_checked days > 5 } has_country_flag = es_ai_bz_managed }
            set_variable = { es_ai_phase = 6 }
            es_ai_bz_tick = yes
        }
        """
    return f"""on_daily_{tag} = {{
    effect = {{
        if = {{
            limit = {{ NOT = {{ has_country_flag = es_ai_lab_checked }} }}
            set_country_flag = es_ai_lab_checked
            es_ai_bz_tick = yes
            {setup}
            add_command_power = 60
            add_manpower = 50000
            set_variable = {{ es_ai_phase = 4 }}
            set_variable = {{ es_ai_war_days = 188 }}
            set_variable = {{ es_ai_phase_days = 20 }}
            set_variable = {{ es_ai_strain = 0 }}
            set_variable = {{ es_ai_pressure = 5 }}
            set_variable = {{ es_ai_delta = 0 }}
            set_variable = {{ es_ai_review_in = 35 }}
            clr_country_flag = es_ai_shortage
            set_variable = {{ es_ai_bz_readiness = 8 }}
            if = {{ limit = {{ es_ai_bz_ready = yes }} log = "ES-TEST PASS ready" }}
            else = {{ log = "ES-TEST BLOCKED ready" }}
            628 = {{ if = {{ limit = {{ es_ai_bz_available = yes }} log = "ES-TEST open 628" }} }}
            625 = {{ if = {{ limit = {{ es_ai_bz_available = yes }} log = "ES-TEST open 625" }} }}
            120 = {{ if = {{ limit = {{ es_ai_bz_available = yes }} log = "ES-TEST open 120" }} }}
            es_ai_bz_week = yes
            log = "ES-TEST states=[?bz_states_can_breakthrough^num] selected=[?bz_selected_states^num] cp=[?command_power]"
        }}
        {cancellation}
        log = "ES-TEST tick [This.GetTag] choices=[?bz_selected_states^num] target=[?bz_main_enemy.GetTag] id=[?global.bz_breakthrough_id] ready=[?es_ai_bz_readiness] cp=[?command_power] mp=[?manpower_k]"
    }}
}}"""


def border_observer():
    """Weekly, read-only diagnostics for a campaign with unchanged dates and costs."""
    conditions = {
        "permitted": "es_ai_bz_permitted = yes",
        "eligible": "es_ai_bz_ready = yes",
        "busy": "es_ai_bz_busy = yes",
        "shortage": "has_country_flag = es_ai_shortage",
        "cooldown": "has_country_flag = es_ai_bz_cooldown",
        "late": "es_ai_bz_late = yes",
        "west": "120 = { es_ai_bz_available = yes }",
        "east": "621 = { es_ai_bz_available = yes }",
        "six": "628 = { es_ai_bz_available = yes }",
        "seven": "625 = { es_ai_bz_available = yes }",
    }
    result = []
    for side in ("RUS", "UKR"):
        result.append(f"on_weekly_{side} = {{ effect = {{")
        for key, test in conditions.items():
            result.append(f"set_temp_variable = {{ es_diag_{key} = 0 }}")
            result.append(f"if = {{ limit = {{ {test} }} set_temp_variable = {{ es_diag_{key} = 1 }} }}")
        tags = " ".join(f"{k}=[?es_diag_{k}]" for k in conditions)
        result.append(f'log = "ES-TEST weekly {side} {tags} phase=[?es_ai_phase] days=[?es_ai_war_days] '
                      'ready=[?es_ai_bz_readiness] mp=[?manpower_k] pressure=[?es_ai_pressure] '
                      'strain=[?es_ai_strain] delta=[?es_ai_delta] cp=[?command_power]"')
        result.append("} }")
    return "\n".join(result)


def make_fixture(mode, tag="UKR"):
    files = {}
    actions = [border_observer()] if mode == "weekly" else [observer()]
    if mode == "ukr47":
        # Observe the exact country conditions, daily native decisions and
        # the completion flag. Do not grant the focus, manpower or political power.
        if __package__:
            from .scenario_decisions import blocks, read
        else:
            from scenario_decisions import blocks, read
        source = read(ROOT / "common/decisions/UKR_decisions.txt")
        key = "UKR_Form_47_mekhanizovana"
        decision, = [body for _, _, _, category in blocks(source)
                     for name, _, _, body in blocks(category) if name == key]
        checks = {k: v for k, _, _, v in blocks(decision) if k in ("available", "visible")}
        actions = ["""on_daily_UKR = {
    effect = {
        set_temp_variable = { es_test_ready = 0 }
        set_temp_variable = { es_test_active = 0 }
        set_temp_variable = { es_test_done = 0 }
        if = { limit = { """ + checks["visible"] + checks["available"] + """ }
            set_temp_variable = { es_test_ready = 1 }
        }
        if = { limit = { has_decision = UKR_Form_47_mekhanizovana }
            set_temp_variable = { es_test_active = 1 }
        }
        if = { limit = { has_country_flag = UKR_Form_47_mekhanizovana_hide_flag }
            set_temp_variable = { es_test_done = 1 }
        }
        log = "ES-TEST UKR47 allowed=[?es_test_ready] active=[?es_test_active] done=[?es_test_done] pp=[?political_power]"
    }
}"""]
    if mode == "bars":
        # Test only the normal event on an unmodified late-game save where
        # the AI has retired an unused template. Never force the focus itself.
        actions = ["""on_daily_RUS = {
    effect = {
        if = {
            limit = { is_ai = yes NOT = { has_country_flag = es_ai_lab_bars } }
            set_country_flag = es_ai_lab_bars
            if = {
                limit = { NOT = { has_template = "Batalion Armeyskogo Rezerva Strany" } }
                log = "ES-TEST bars unloaded"
                country_event = { id = rus.91 }
            }
            else = { log = "ES-TEST FAIL bars not retired" }
        }
    }
}"""]
    if mode == "wgn":
        actions.append(wgn_fixture())
    if mode == "training":
        if tag not in ("RUS", "UKR"):
            raise ValueError("Unknown training test country")
        # A single test input isolates free manpower. The ordinary deployment
        # queue, stocks, field units, experience and AI priorities are untouched.
        actions.append(f"""on_daily_{tag} = {{
    effect = {{
        if = {{
            limit = {{ es_ai_at_war = yes is_ai = yes NOT = {{ has_country_flag = es_ai_lab_training }} }}
            set_country_flag = es_ai_lab_training
            log = "ES-TEST before [This.GetTag] available=[?manpower_k] wanted=[?ai_wants_divisions]"
            add_manpower = 100000
        }}
        log = "ES-TEST training [This.GetTag] available=[?manpower_k] wanted=[?ai_wants_divisions] queue=[?amount_manpower_in_deployment_queue]"
    }}
}}""")
    if mode == "reserve":
        actions += ["on_daily_RUS = { effect = { if = { limit = { NOT = { has_country_flag = es_ai_lab_checked } }",
                    "set_country_flag = es_ai_lab_checked", reserve_checks(), "} } }"]
    if mode in ("border", "cancel", "free"):
        rel = "common/scripted_triggers/ES_ai_border.txt"
        source = (ROOT / rel).read_text(encoding="utf-8-sig")
        shifted = re.sub(r"date > 202[3-7]\.\d+\.\d+", "date > 2022.1.1", source)
        if shifted == source:
            raise ValueError("No late-game gates found")
        if mode == "free":
            shifted = shifted.replace("is_historical_focus_on = no", "always = yes")
        files[rel] = shifted
        actions.append(border_fixture(tag, mode))
    if mode == "gates":
        rel = "common/game_rules/ES_game_rules.txt"
        rules = (ROOT / rel).read_text(encoding="utf-8-sig")
        start = rules.index("es_bz_breakthrough_status = {")
        end = rules.index("\n}", start)
        rule = rules[start:end].replace("default =", "temp =").replace("option =", "default =").replace("temp =", "option =")
        if not re.search(r'default = \{\s*name = "ES_BZ_BREAKTHROUGH_DISABLED"', rule):
            raise ValueError("Unexpected BZ game rules")
        files[rel] = rules[:start] + rule + rules[end:]
        actions.append("""
on_daily_UKR = {
    effect = {
        if = {
            limit = { NOT = { has_country_flag = es_ai_lab_checked } }
            set_country_flag = es_ai_lab_checked
            set_country_flag = UKR_bz_breakthrough_unlocked
            if = {
                limit = {
                    has_game_rule = { rule = es_bz_breakthrough_status option = ES_BZ_BREAKTHROUGH_DISABLED }
                    es_ai_bz_permitted = no
                    RUS = { es_ai_bz_permitted = no }
                }
                log = "ES-TEST PASS disabled"
            }
            else = { log = "ES-TEST FAIL disabled" }
            set_variable = { es_ai_bz_paid = 5 }
            es_ai_bz_tick = yes
            if = { limit = { NOT = { has_variable = es_ai_bz_paid } } log = "ES-TEST PASS refund" }
            else = { log = "ES-TEST FAIL refund" }
            set_temp_variable = { es_bz_forts = 0 }
            628 = {
                es_ai_bz_check_forts = yes
                log = "ES-TEST initial-category=[?es_bz_forts]"
                set_temp_variable = { es_bz_forts = 0 }
                add_building_construction = { type = bunker level = 4 province = 4139 instant_build = yes }
                es_ai_bz_check_forts = yes
                log = "ES-TEST modified-category=[?es_bz_forts]"
            }
        }
    }
}
""")
    files["common/on_actions/zz_es_test.txt"] = "\n".join(["on_actions = {", *actions, "}", ""])
    return files


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("mode", choices=("observer", "reserve", "border", "cancel", "free", "gates", "training", "wgn", "weekly", "bars", "ukr47"))
    p.add_argument("--tag", choices=("UKR", "RUS"), default="UKR")
    a = p.parse_args()
    if (a.dest.resolve().is_relative_to(ROOT) or (a.dest.exists() and any(a.dest.iterdir()))):
        p.error("Choose an empty test directory outside the playable mod.")
    for filename, content in make_fixture(a.mode, a.tag).items():
        out = a.dest / filename
        out.parent.mkdir(exist_ok=True, parents=True)
        out.write_text(content, encoding="utf-8")
