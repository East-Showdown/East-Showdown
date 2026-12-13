"""Install or verify native decision tests in a disposable January AI Lab probe."""
import argparse
import json
from pathlib import Path
import re

# Calls production effects directly. The test profile must never be used for play.
# tag, label, expected phase, additional inputs over a healthy prewar snapshot
CASES = [
    ("RUS", "opening", 2, ""),
    ("UKR", "opening", 2, ""),
    ("RUS", "dual_shortage", 5, "set_country_flag = es_ai_shortage set_variable = { es_ai_reserves = 0 }"),
    ("RUS", "low_reserves", 3, "set_variable = { es_ai_reserves = 0 }"),
    ("RUS", "normal", 4, ""),
    ("RUS", "losing_control", 3, "set_variable = { es_ai_delta = -1 }"),
    ("UKR", "early", 3, ""),
    ("UKR", "no_calendar_override", 3, "set_variable = { es_ai_war_days = 150 }"),
    ("UKR", "recovered", 4, "set_variable = { es_ai_capacity = 450 }"),
    ("UKR", "strain", 3, "set_variable = { es_ai_capacity = 450 } set_variable = { es_ai_strain = 2 }"),
    ("UKR", "pressure", 3, "set_variable = { es_ai_capacity = 450 } set_country_flag = es_ai_kyiv_pressure"),
    ("RUS", "low_stock_defense", 3, "set_variable = { es_ai_phase = 3 } set_country_flag = es_ai_shortage set_variable = { es_ai_reserves = 5 }"),
    ("RUS", "quiet_week", 4, "set_variable = { es_ai_phase = 3 } set_variable = { es_ai_phase_days = 14 } set_variable = { es_ai_pressure = 25 } set_country_flag = es_ai_shortage set_variable = { es_ai_reserves = 5 }"),
    ("UKR", "failure", 5, "set_variable = { es_ai_tempo = 20 } set_variable = { es_ai_strain = 2 }"),
    ("RUS", "partial_week", 4, "set_variable = { es_ai_tempo = 20 } set_variable = { es_ai_strain = 2 } set_variable = { es_ai_samples = 3 }"),
    ("RUS", "progress", 4, "set_variable = { es_ai_tempo = 20 } set_variable = { es_ai_strain = 2 } set_variable = { es_ai_delta = 2 }"),
    ("UKR", "cooldown", 3, "set_variable = { es_ai_tempo = 20 } set_variable = { es_ai_strain = 2 } set_country_flag = es_ai_rest_cooldown"),
    ("UKR", "leave_recovery", 3, "set_variable = { es_ai_phase = 5 } set_country_flag = es_ai_shortage set_variable = { es_ai_reserves = 2 }"),
    ("UKR", "inertia", 4, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_phase_days = 2 }"),
    ("RUS", "ordinary_change_waits", 3, "set_variable = { es_ai_phase = 3 } set_variable = { es_ai_phase_days = 7 }"),
    ("RUS", "ordinary_change_due", 4, "set_variable = { es_ai_phase = 3 } set_variable = { es_ai_phase_days = 14 }"),
    ("UKR", "early_stall", 5, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_tempo = 20 } set_variable = { es_ai_strain = 2 }"),
    ("RUS", "short_rest", 5, "set_variable = { es_ai_phase = 5 } set_variable = { es_ai_phase_days = 3 }"),
]

# Optional coverage for the archived v4 experiment only.
FATIGUE_CASES = [
    ("UKR", "costly_week", 4, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_delta = 1 } set_variable = { es_ai_tempo = 25 } set_variable = { es_ai_strain = 3 }"),
    ("UKR", "costly_three", 3, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_phase_days = 21 } set_variable = { es_ai_delta = 1 } set_variable = { es_ai_tempo = 25 } set_variable = { es_ai_strain = 3 } set_variable = { es_ai_fatigue = 2 }"),
    ("UKR", "costly_four", 5, "set_variable = { es_ai_phase = 3 } set_variable = { es_ai_delta = 1 } set_variable = { es_ai_tempo = 25 } set_variable = { es_ai_strain = 3 } set_variable = { es_ai_fatigue = 3 }"),
    ("UKR", "defensive_cost", 4, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_delta = 1 } set_variable = { es_ai_tempo = 25 } set_variable = { es_ai_pressure = 40 } set_variable = { es_ai_strain = 3 } set_variable = { es_ai_fatigue = 3 }"),
    ("UKR", "short_sample", 4, "set_variable = { es_ai_phase = 4 } set_variable = { es_ai_delta = 2 } set_variable = { es_ai_tempo = 25 } set_variable = { es_ai_strain = 3 } set_variable = { es_ai_samples = 3 } set_variable = { es_ai_fatigue = 3 }"),
]


def timing_overlay():
    # Compare the two set_country_flag forms in the same engine session.
    return """
            if = {
                limit = { NOT = { has_country_flag = es_test_clock } }
                set_country_flag = es_test_clock
                set_country_flag = { flag = es_test_implicit days = 21 }
                es_ai_begin_rest = yes
                set_variable = { es_test_day = 0 }
            }
            add_to_variable = { es_test_day = 1 }
            if = {
                limit = { check_variable = { es_test_day = 15 } }
                if = {
                    limit = { has_country_flag = es_test_implicit }
                    log = "ES-CONTROL implicit=1"
                }
                else = { log = "ES-CONTROL implicit=0" }
            }
            if = {
                limit = {
                    OR = {
                        check_variable = { es_test_day = 15 }
                        check_variable = { es_test_day = 23 }
                    }
                }
                set_variable = { es_ai_phase = 3 }
                set_variable = { es_ai_phase_days = 21 }
                set_variable = { es_ai_war_days = 60 }
                set_variable = { es_ai_capacity = 450 }
                set_variable = { es_ai_reserves = 25 }
                set_variable = { es_ai_tempo = 30 }
                set_variable = { es_ai_pressure = 10 }
                set_variable = { es_ai_delta = 0 }
                set_variable = { es_ai_strain = 4 }
                set_variable = { es_ai_samples = 7 }
                es_ai_score = yes
                es_ai_choose = yes
                if = {
                    limit = { has_country_flag = es_ai_rest_cooldown }
                    log = "ES-CHECK day=[?es_test_day] protected=1 phase=[?es_ai_next]"
                }
                else = { log = "ES-CHECK day=[?es_test_day] protected=0 phase=[?es_ai_next]" }
            }
"""


def overlay(timing=False, fatigue=False):
    blocks = []
    for tag, name, _, inputs in CASES + (FATIGUE_CASES if fatigue else []):
        days = 1 if name in ("opening", "dual_shortage") else 60
        reset = "set_variable = { es_ai_fatigue = 0 }\n                    " if fatigue else ""
        observe = "es_ai_update_fatigue = yes\n                    " if fatigue else ""
        blocks.append(f"""
                {tag} = {{
                    set_variable = {{ es_ai_phase = 1 }}
                    set_variable = {{ es_ai_phase_days = 7 }}
                    set_variable = {{ es_ai_capacity = 0 }}
                    set_variable = {{ es_ai_pressure = 0 }}
                    set_variable = {{ es_ai_tempo = 0 }}
                    set_variable = {{ es_ai_strain = 0 }}
                    set_variable = {{ es_ai_samples = 7 }}
                    set_variable = {{ es_ai_war_days = {days} }}
                    set_variable = {{ es_ai_reserves = 50 }}
                    set_variable = {{ es_ai_delta = 0 }}
                    {reset}{inputs}
                    {observe}es_ai_score = yes
                    es_ai_choose = yes
                    log = "ES-TEST {tag}.{name}=[?es_ai_next]"
                    clr_country_flag = es_ai_kyiv_pressure
                    clr_country_flag = es_ai_shortage
                    clr_country_flag = es_ai_rest_cooldown
                }}""")
    return """on_actions = {
    on_daily_RUS = {
        effect = {
            if = {
                limit = { NOT = { has_country_flag = es_test_done } }
                set_country_flag = es_test_done
""" + "".join(blocks) + """
            }
""" + (timing_overlay() if timing else "") + """
        }
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--timing", action="store_true", help="Also run through January 24 to test the real cooldown")
    parser.add_argument("--fatigue", action="store_true", help="Include optional v4 fatigue tests")
    args = parser.parse_args()
    p = args.profile
    if args.install:
        manifest = json.loads((p / "ai-lab-probe.json").read_text())
        mod = p / "mod/ai_lab_probe/common"
        if not (manifest["east_showdown"] and (mod / "bookmarks/EAST_SHOWDOWN_2022_01_01.txt").is_file()):
            raise SystemExit("Prepare an isolated January East Showdown profile first")
        with (mod / "on_actions/zz_es_tests.txt").open("x", encoding="utf-8") as f:
            f.write(overlay(args.timing,args.fatigue))
        return
    log = (p / "logs/game.log").read_text(encoding="utf-8", errors="replace")
    errors = (p / "logs/error.log").read_text(encoding="utf-8", errors="replace")
    issues = [line for line in errors.splitlines() if re.search(r"ES_adaptive_ai|zz_es_tests|es_ai_\w+", line, re.I)]
    if args.timing:
        observations = re.findall(r"ES-CHECK day=(\d+) protected=(\d) phase=(\d)", log)
        print("Cooldown", observations, "implicit", re.findall(r"ES-CONTROL implicit=(\d)", log))
        if (len(observations)!=2 or observations[0][:2]!=("15","1") or
                observations[0][2]=="5" or observations[1]!=("23","0","5")):
            issues.append("Pause must be blocked on day 15 and possible on day 23")
    tests=CASES + (FATIGUE_CASES if args.fatigue else [])
    for tag, name, expected, _ in tests:
        key = f"{tag}.{name}"
        found = re.findall(rf"ES-TEST {re.escape(key)}=([0-9.]+)", log)
        if len(found) != 1 or float(found[0]) != expected:
            issues.append(f"{key}: expected {expected}, got {found}")
    if issues:
        raise SystemExit("\n".join(issues[:20]))
    print(f"{len(tests)} native phase checks passed")


if __name__ == "__main__":
    main()
