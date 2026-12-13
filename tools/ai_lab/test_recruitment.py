"""Regression tests for the bounded, AI-only training roster and save reader."""
from collections import Counter
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.annual import AI, BASE_FILES, REPO, freeze
from experiments.recruitment_stats import load, scalars
from experiments.scenario_decisions import blocks
from experiments.training_compare import arrived, compare
from experiments.training_review import events, field, prepare, queue, trial_overlay
from test_scenarios import block, script


class RecruitmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.effects = script("scripted_effects/ES_ai_recruitment.txt")
        cls.policy = script("ai_strategy/ES_ai_recruitment.txt")
        cls.roles = script("ai_templates/ES_ai_recruitment.txt")
        cls.week = block(cls.effects, "es_ai_recruit_week")
        cls.roster = block(cls.effects, "es_ai_create_training_roster")
        cls.units = load()[0]

    def test_versions_capture_all_inputs(self):
        for directory in ("ai_strategy", "ai_templates", "dynamic_modifiers", "on_actions", "scripted_effects"):
            self.assertIn(f"common/{directory}/ES_ai_recruitment.txt", AI)
        self.assertIn("common/synchronized_dynamic_tokens/zz_ES_recruitment.txt", AI)
        self.assertIn("common/ai_strategy/default.txt", AI)
        for folder in ("ai_strategy", "ai_templates"):
            self.assertIn(f"common/{folder}/ES_assault_recruitment.txt", BASE_FILES)

    def test_revision_retains_existing_modules_only(self):
        existing = set(BASE_FILES) | {"common/on_actions/ES_training_ai.txt"}

        def git(cmd, **kwargs):
            if cmd[1] == "rev-parse":
                return "revision"
            if cmd[1] == "ls-tree":
                return "\n".join(sorted(existing))
            self.assertEqual(cmd[1], "show")
            self.assertIn(cmd[2].split(":", 1)[1], existing)
            return b"reference"

        with TemporaryDirectory() as root, patch("experiments.annual.subprocess.check_output", side_effect=git):
            folder = Path(root) / "builds/v1"
            (folder / "common/on_actions").mkdir(parents=True)
            (folder / "common/on_actions/ES_ai_recruitment.txt").write_bytes(b"current")
            folder.with_suffix(".json").write_text('{"files":{}}', encoding="utf8")
            freeze(Path(root), "old", "baseline")
            recorded = json.loads((folder.parent / "old.json").read_text(encoding="utf8"))
            self.assertEqual(set(recorded["files"]), existing)
            self.assertFalse((folder.parent / "old/common/on_actions/ES_ai_recruitment.txt").exists())

    def test_control_cannot_silently_use_a_different_lab_overlay(self):
        with TemporaryDirectory() as root:
            for name in ("normal", "bonus"):
                folder = Path(root) / name
                folder.mkdir()
                (folder / "settings.json").write_text(json.dumps({"overlay": {"fixture": name}}), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "overlay"):
                compare(Path(root), None, "normal", "bonus")

    def test_country_specific_demand_without_global_target(self):
        modifier = script("dynamic_modifiers/ES_ai_recruitment.txt")
        control = block(self.effects, "es_ai_update_demand")
        calls = script("on_actions/ES_ai_recruitment.txt")
        for tag in ("RUS", "UKR"):
            self.assertIn("is_ai = yes", block(block(calls, "on_startup"), tag))
            self.assertIn("set_country_flag = es_ai_roster", block(block(calls, "on_startup"), tag))
            self.assertIn("es_ai_update_demand = yes", block(calls, "on_daily_" + tag))
            self.assertIn("es_ai_recruit_week = yes", block(calls, "on_weekly_" + tag))
            for text in (modifier, control):
                self.assertIn("tag = " + tag, text)
                self.assertIn("is_ai = yes", text)
        self.assertIn("es_observed = 3000", control)
        self.assertIn("modifier@ai_desired_divisions_factor", control)
        self.assertIn("remove_dynamic_modifier", control)
        self.assertEqual(calls.count("es_ai_recruit_week = yes"), 2)
        self.assertIn("es_queue_now > es_ai_queue_floor", control)
        self.assertIn("es_ai_queue_floor = amount_manpower_in_deployment_queue", self.week)

    def test_dynamic_adjustment_does_not_stack(self):
        def adjust(observed, old_adjustment, external):
            if observed == 3000:
                return old_adjustment
            total = 1 + old_adjustment + external
            base = max(2, int(observed / total + 0.9999))
            return int((3000.4 / base - 1 - external) * 100000) / 100000
        for external in (0, 0.2):
            own = 0
            for base in (664, 664, 1860, 1860, 693, 703, 703, 1200, 1500):
                observed = int(base * (1 + own + external))
                own = adjust(observed, own, external)
                self.assertEqual(int(base * (1 + own + external)), 3000)
                self.assertEqual(adjust(3000, own, external), own)

    def test_never_spawn_or_convert(self):
        for forbidden in ("add_manpower", "load_oob", "create_unit", "change_division_template",
                          "add_units_to_division_template", "add_equipment_to_stockpile", "delete_unit"):
            self.assertNotIn(forbidden, self.effects)
        self.assertEqual(self.roles.count("can_upgrade_in_field = { always = no }"), 3)
        self.assertNotIn("replace_with", self.roles)
        self.assertNotIn("type = build_army", self.policy)
        self.assertIn("UPGRADE_PERCENTAGE_OF_FORCES = 0", script("defines/ES_defines.lua"))
        self.assertIn("MIN_FIELD_STRENGTH_TO_BUILD_UNITS = 0.9", script("defines/aI_front.lua"))
        self.assertIn("MAX_SUPPLY_DIVISOR = 0.75", script("defines/aI_front.lua"))
        self.assertIn("MIN_MANPOWER_TO_BUILD_UNITS = 0.9", script("defines/aI_front.lua"))

    def test_fresh_template_matches_role_and_valid_grid(self):
        self.assertEqual(self.roster.count("division_template = {"), 3)
        for _, _, _, entry in blocks(self.roster):
            body = block(entry, "division_template")
            name = re.search(r'name = "([^"]+)"', body)[1]
            role = re.search(r"role = (\w+)", body)[1]
            self.assertIn('NOT = { has_template = "' + name + '" }', entry)
            self.assertIn("role = " + role, block(self.roles, role + "_group"))
            target = block(block(self.roles, role + "_model"), "target_template")
            cells = {}
            for group, (width, height) in {"regiments": (3, 4), "support": (2, 6),
                                           "regimental_support": (3, 2)}.items():
                raw = block(body, group)
                counts = Counter()
                cells[group] = set()
                for unit, _, _, pos in blocks(raw):
                    x, y = int(scalars(pos)["x"]), int(scalars(pos)["y"])
                    self.assertIn(unit, self.units)
                    self.assertNotIn((x, y), cells[group])
                    self.assertTrue(0 <= x < width and 0 <= y < height)
                    cells[group].add((x, y))
                    counts[unit] += 1
                self.assertTrue(counts)
                self.assertEqual(counts, {k: int(v) for k, v in scalars(block(target, group)).items()})
            for x, y in cells["regimental_support"]:
                self.assertGreaterEqual(sum(c == x for c, _ in cells["regiments"]), 2 + y)
            self.assertEqual(len(cells["regiments"]), 5)

    def test_batch_is_funded_for_every_equipment_type(self):
        total = Counter()
        people = 0
        for _, _, _, entry in blocks(self.roster):
            body = block(entry, "division_template")
            role = re.search(r"role = es_train_(\w+)", body)[1]
            amount = int(re.search(r"add_to_variable = \{ es_ai_limit_" + role + r" = (\d+)", self.week)[1])
            self.assertEqual(amount, {"line": 10, "mobile": 6, "heavy": 4}[role])
            request = block(self.policy, "es_train_" + role + "_request")
            self.assertIn(f"id = es_train_{role} value = {amount * 5}", request)
            self.assertIn("has_country_flag = es_ai_owns_" + role, request)
            self.assertIn(f"var = es_ai_limit_{role} max = {amount * 150}", self.week)
            for group in ("regiments", "support", "regimental_support"):
                for unit, _, _, _ in blocks(block(body, group)):
                    stats, needs = self.units[unit]
                    people += int(stats["manpower"]) * amount
                    for equipment, required in needs.items():
                        total[equipment] += required * amount
        self.assertEqual(people, 13590)
        checks = re.findall(r"es_free = num_equipment@(\w+) \}\s+es_ai_test_kit = yes\s+"
                            r"if = \{ limit = \{ check_variable = \{ es_free < (\d+)", self.week)
        self.assertEqual(len(total), 18)
        self.assertEqual(set(total), {k for k, _ in checks})
        for item, minimum in checks:
            self.assertGreaterEqual(int(minimum), total[item])
            self.assertIn("num_target_equipment_in_armies@" + item + " }", self.week)
            self.assertIn("num_equipment_in_armies@" + item + " }", self.week)
        for gate in ("es_ai_recruit_watch", "es_ai_next_intake", "es_ai_intake_pending", "es_types > 1",
                     "es_ai_local_brake", "amount_manpower_in_deployment_queue", "has_manpower > 95000"):
            self.assertIn(gate, self.week)

    def test_exclude_legacy_request_weights_and_preserve_other_tags(self):
        defaults = script("ai_strategy/default.txt")
        for key in ("default_garrison_production", "default_armored_production", "highered_armored_production",
                    "default_mountaineers_production", "default_mobile_production"):
            self.assertIn("NOT = { OR = { original_tag = RUS original_tag = UKR } }", block(defaults, key))
        for _, _, _, body in blocks(script("ai_strategy/ES_assault_recruitment.txt")):
            self.assertIn("NOT = { has_country_flag = es_ai_roster }", block(body, "enable"))

    def test_progress_and_identity_are_read_outside_the_scripted_cohort(self):
        saved = (b"\n\t\tdeployment={\n\t\t\tmilitary_deployment_conveyor={\n"
                 b"\t\t\t\tdivision_template_id={ id=21 type=52 }\n"
                 b"\t\t\t\tmilitary_deployment_line={\n\t\t\t\t\tid={ id=103 type=63 }\n"
                 b"\t\t\t\t\t\tmax_training=1\n\t\t\t\t\t\ttraining=0.45\n\t\t\t\t}\n\t\t\t}\n\t\t}")
        self.assertEqual(queue(saved), [(b"{ id=21 type=52 }", "{ id=103 type=63 }", 0.45)])
        sample = (b"\n\t\tunits={\n\t\t\tdivision={\n\t\t\t\tid={ id=56 type=51 }\n"
                  b"\t\t\t\tlocation=101\n\t\t\t\tdivision_template_id={ id=21 type=52 }\n"
                  b"\t\t\t\tscript_id=123456\n\t\t\t}\n\t\t}")
        self.assertTrue(field(sample)[56, 51]["scripted"])
        self.assertFalse(field(sample.replace(b"123456", b"-1"))[56, 51]["scripted"])
        programmatic = (b'\n\t\t\t\t\tdivision_name={\n\t\t\t\t\t\toverride="24. Garnison"'
                        b'\n\t\t\t\t\t\toverride_set_programmatically=yes\n\t\t\t\t\t}')
        observed = set()
        named = sample.replace(b"123456", b"-1").replace(b"\n\t\t\t\tscript_id", programmatic + b"\n\t\t\t\tscript_id")
        self.assertFalse(field(named, observed)[56, 51]["numbered"])
        queue(saved.replace(b"\n\t\t\t\t\t\tmax_training", programmatic + b"\n\t\t\t\t\t\tmax_training"), observed)
        self.assertTrue(field(named, observed)[56, 51]["numbered"])
        self.assertFalse(field(named.replace(b"24.", b"25."), observed)[56, 51]["numbered"])
        self.assertFalse(field(named.replace(b"id=21", b"id=22"), observed)[56, 51]["numbered"])
        row = events("[2023.03.08.10]: [2023.03.09.07]: LAB-TRAIN RUS target=3000 field=1100 mp=95 deployed=800 queue=0")[0]
        self.assertEqual(row["clock"], "2023.03.09.07")

    def test_baseline_and_bonus_are_separate_lab_inputs(self):
        normal, rich = trial_overlay(), trial_overlay(True)
        self.assertNotIn("add_manpower", normal)
        self.assertEqual(rich.count("add_manpower = 300000"), 2)
        self.assertEqual(rich.count("NOT = { has_country_flag = es_lab_pool }"), 2)
        self.assertEqual(rich.count("LAB-TRAIN "), 2)
        with self.assertRaises(ValueError):
            prepare(REPO / "common")
        with TemporaryDirectory() as root:
            prepare(Path(root))
            for name, text in [("measure", normal), ("poolold", rich)]:
                path = Path(root) / "fixtures" / name / "common/on_actions/zz_es_lab_train.txt"
                self.assertEqual(path.read_bytes(), text.encode())
            with self.assertRaises(FileExistsError):
                prepare(Path(root))

    def test_cohort_excludes_old_and_reappearing_ids(self):
        def unit(tid, scripted, numbered):
            return dict(tid=tid, scripted=scripted, numbered=numbered)
        previous = {1: unit(10, False, True)}
        current = {1: unit(11, False, True), 2: unit(10, False, True), 3: unit(10, True, True),
                   4: unit(11, False, True), 5: unit(10, False, False)}
        metadata = {10: {"role": ""}, 11: {"role": "es_train_mobile"}}
        r = arrived(current, {1, 2}, previous, metadata, {11})
        self.assertEqual(r, dict(lab=[0, 1, 0], scripted=1, numbered=1, other=1, transfers=1, edits=1))


if __name__ == "__main__":
    unittest.main()
