"""Deterministic tests of the real Clausewitz effects. Use only as a disposable overlay."""
import argparse
from pathlib import Path
import re


# name, overrides, expected (warning, memory, next phase, regional hold, full brake)
CASES = [
    ("small", {}, (1, 2, 4, 1, 0)),
    ("repeated", {"local_memory": 2}, (2, 3, 5, 1, 1)),
    ("critical", {"attack_losses": 9, "strain": 0.40}, (2, 2, 5, 1, 1)),
    ("cooldown", {"local_memory": 2, "cooldown": 1}, (2, 3, 3, 1, 1)),
    ("defending", {"pressure": 25, "attack_losses": 0, "balance_east": 0}, (0, 0, 4, 0, 0)),
    ("one_day", {"local_days": 1, "strain": 0.8}, (0, 0, 4, 0, 0)),
    ("interrupted", {"samples": 4}, (0, 0, 4, 0, 0)),
    ("successful", {"attack_wins": 6, "balance_east": -8, "local_memory": 2}, (0, 0, 4, 0, 0)),
    ("progress", {"delta": 1, "local_memory": 2}, (0, 0, 4, 1, 0)),
    ("low_cost", {"strain": 0.04}, (0, 0, 4, 0, 0)),
    ("stale", {"strain": 0.04, "local_memory": 1}, (0, 0, 4, 0, 0)),
    ("ongoing", {"attack_losses": 0, "balance_east": 0, "status_sum": 30}, (1, 2, 4, 0, 0)),
    ("inactive", {"status_units": 0, "attack_losses": 0, "balance_east": 0}, (0, 0, 4, 0, 0)),
    ("no_attack", {"tempo": 0, "pressure": 30, "local_days": 0, "attack_losses": 0,
                   "balance_east": 0, "strain": 2}, (0, 0, 4, 0, 0)),
    ("marginal", {"attack_losses": 1, "balance_east": 1, "status_sum": 44}, (1, 2, 4, 0, 0)),
    ("balanced", {"attack_losses": 1, "balance_east": 1, "status_sum": 50}, (0, 0, 4, 0, 0)),
    ("same_sector", {"attack_losses": 2, "balance_east": 2, "recent": "east"}, (0, 0, 4, 1, 0)),
    ("other_sector", {"attack_losses": 2, "balance_east": 2, "recent": "north"}, (0, 0, 4, 0, 0)),
    ("success_forgets", {"attack_losses": 2, "balance_east": 2, "recent": "success"}, (0, 0, 4, 0, 0)),
    ("mixed_repeat", {"pressure": 5, "strain": 0.27, "status_sum": 32, "recent": "east"}, (2, 2, 5, 1, 1)),
    ("mixed_first", {"pressure": 5, "strain": 0.27, "status_sum": 32}, (0, 0, 4, 1, 0)),
    ("mixed_success", {"pressure": 5, "strain": 0.27, "status_sum": 32, "recent": "east",
                       "attack_wins": 1, "balance_east": 2}, (0, 0, 4, 1, 0)),
    ("mixed_holding", {"phase": 3, "pressure": 5, "strain": 0.27, "status_sum": 32,
                       "recent": "east"}, (0, 0, 4, 1, 0)),
    ("recovery_still_failing", {"phase": 5, "phase_days": 7, "local_memory": 2,
                                "status_sum": 40}, (0, 1, 3, 0, 0)),
    ("recovery_favorable", {"phase": 5, "phase_days": 7, "local_memory": 2,
                             "status_sum": 60}, (0, 1, 4, 0, 0)),
    ("recovery_progress", {"phase": 5, "phase_days": 7, "local_memory": 2, "status_sum": 40,
                            "delta": 1}, (0, 0, 4, 0, 0)),
]


def overlay():
    blocks = []
    for name, overrides, _ in CASES:
        state = dict(phase=4, phase_days=16, war_days=60, samples=7, local_days=6, tempo=3, pressure=1,
                     strain=0.2, capacity=500, reserves=90, delta=0, status_sum=60, status_units=100,
                     attack_losses=4, attack_wins=0, balance_east=4, local_memory=0)
        state.update(overrides)
        cooldown = state.pop("cooldown", 0)
        recent = state.pop("recent", None)
        lines = ["es_ai_clear_loss_memory = yes", "es_ai_reset_samples = yes",
                 "clr_country_flag = es_ai_shortage", "clr_country_flag = es_ai_rest_cooldown"]
        if cooldown:
            lines.append("es_ai_begin_rest = yes")
        lines += [f"set_variable = {{ es_ai_{key} = {value} }}" for key, value in state.items()]
        if recent == "success":
            lines += ["set_country_flag = es_ai_recent_east", "set_variable = { es_ai_balance_east = -2 }",
                      "es_ai_review_local_cost = yes", "set_variable = { es_ai_balance_east = 2 }"]
        elif recent:
            lines.append("set_country_flag = es_ai_recent_" + recent)
        lines += ["es_ai_review_local_cost = yes", "es_ai_score = yes", "es_ai_choose = yes"]
        for key in ("pause_east", "local_brake"):
            lines.append(f"set_temp_variable = {{ lab_{key} = 0 }}")
            lines.append(f"if = {{ limit = {{ has_country_flag = es_ai_{key} }} "
                         f"set_temp_variable = {{ lab_{key} = 1 }} }}")
        lines.append(f'log = "ES-TEST local {name} [?es_ai_local_bad] [?es_ai_local_memory] '
                     '[?es_ai_next] [?lab_pause_east] [?lab_local_brake]"')
        blocks.append("\n                ".join(lines))
    return """on_actions = {
    on_daily_RUS = {
        effect = {
            if = {
                limit = { NOT = { has_country_flag = es_ai_lab_ran } }
                set_country_flag = es_ai_lab_ran
                """ + "\n                ".join(blocks) + """
            }
        }
    }
}
"""


def validate(log):
    rows = re.findall(r"ES-TEST local (\w+) (\d+) (\d+) (\d+) (\d+) (\d+)", log)
    actual = [(k, tuple(map(int, v))) for k, *v in rows]
    expected = [(k, v) for k, _, v in CASES]
    if actual != expected:
        raise ValueError(f"Native case mismatch: expected {expected}, found {actual}")
    return len(actual)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--check", help="Verify a captured isolated test by its label")
    args = parser.parse_args()
    if args.check:
        f = args.root / args.check
        print(validate((f / "game.log").read_text(encoding="utf8", errors="replace")), "native cases passed")
    else:
        target = args.root / "fixtures/local/common/on_actions/zz_es_test_local.txt"
        if target.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
            parser.error("Choose an isolated test root outside the mod.")
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("x", encoding="utf8") as stream:
            stream.write(overlay())
