"""Regression tests for the bounded, AI-only training roster and save reader."""
from collections import Counter
from itertools import permutations, product
import math
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.annual import AI, BASE_FILES, REPO, freeze
from experiments.recruitment_stats import ROOT, definitions, scalars
from experiments.training_models import BATCH, FLOOR, MODELS, files, identity, requirements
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
        cls.models = script("scripted_effects/ES_ai_training_models.txt")
        cls.roster = [block(cls.models, "es_ai_issue_model_" + key) for key in MODELS]
        cls.units = definitions(ROOT, "sub_units")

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

    def test_support_shortage_does_not_block_all_upgrades(self):
        from experiments.training_compare import family
        for key, (gear, _) in requirements().items():
            group, _, level, _ = identity(key)
            self.assertEqual(family("es_train_" + key), "es_train_" + group)
            if level == 2:
                for scarce in ("sp_aa_chassis", "sp_tos_chassis", "sp_heavy_artillery_chassis", "arv_chassis"):
                    self.assertNotIn(scarce, gear)
        self.assertEqual(family("es_train_lines"), "es_train_lines")
        self.assertEqual(family(None), "")

    def test_saved_kit_reader_splits_queue_and_field(self):
        from experiments.training_variants import sample
        tid = b"{ id=21 type=52 }"
        details = {tid: dict(owner="UKR", role="es_train_mobile_ukr", name="ES Mobile UKR", cap=6)}
        raw = (b"\n\t\tunits={\n\t\t\tdivision={\n\t\t\t\tdivision_template_id={ id=50 type=52 }"
               b"\n\t\t\t\tequipment={\n\t\t\t\t\tequipment={\n\t\t\t\t\t\tid={ id=2 type=70 }"
               b"\n\t\t\t\t\t\tamount=9\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}"
               b"\n\t\tdeployment={\n\t\t\tmilitary_deployment_conveyor={"
               b"\n\t\t\t\tdivision_template_id={ id=21 type=52 }\n\t\t\t\tmilitary_deployment_line={"
               b"\n\t\t\t\t\tid={ id=103 type=63 }\n\t\t\t\t\tmilitary_deployment={"
               b"\n\t\t\t\t\t\tequipment={\n\t\t\t\t\t\t\tequipment={"
               b"\n\t\t\t\t\t\t\t\tid={ id=1 type=70 }\n\t\t\t\t\t\t\t\tamount=7"
               b"\n\t\t\t\t\t\t\t}\n\t\t\t\t\t\t}\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}")
        models = {b"1": ("local", "ifv_sov_chassis"), b"2": ("prior", "ifv_usa_chassis")}
        args = ("UKR", models, {tid: "mobile_ukr"}, details)
        used, gear, external = sample(raw, *args)
        self.assertEqual((used[0]["queue"], gear["ifv_sov_chassis"], external), (1, 7, 9))
        with self.assertRaisesRegex(ValueError, "US IFVs"):
            sample(raw.replace(b"id=1 type=70", b"id=2 type=70"), *args)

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
                          "add_units_to_division_template", "delete_unit"):
            self.assertNotIn(forbidden, self.effects + self.models)
        self.assertEqual(self.roles.count("can_upgrade_in_field = { always = no }"), len(MODELS))
        self.assertNotIn("replace_with", self.roles)
        self.assertNotIn("type = build_army", self.policy)
        self.assertIn("UPGRADE_PERCENTAGE_OF_FORCES = 0", script("defines/ES_defines.lua"))
        self.assertIn("MIN_FIELD_STRENGTH_TO_BUILD_UNITS = 0.9", script("defines/aI_front.lua"))
        self.assertIn("MAX_SUPPLY_DIVISOR = 0.75", script("defines/aI_front.lua"))
        self.assertIn("MIN_MANPOWER_TO_BUILD_UNITS = 0.9", script("defines/aI_front.lua"))

    def test_fresh_template_matches_role_and_valid_grid(self):
        self.assertEqual(self.models.count("division_template = {"), len(MODELS))
        for entry in self.roster:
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

    def test_role_budget_covers_every_mix(self):
        costs = requirements()
        raw = block(self.models, "es_ai_budget_models")
        options = "\n".join(block(self.models, "es_ai_pick_" + k) for k in BATCH)
        per_model = {}
        for key, (need, people) in costs.items():
            family, tags, tier, name = identity(key)
            size = BATCH[family]
            issue = block(self.models, "es_ai_issue_model_" + key)
            self.assertIn(f"es_ai_limit_{key} = {size} }}", issue)
            self.assertIn(f"var = es_ai_limit_{key} max = {size * 150}", issue)
            self.assertIn(f"es_ai_limit_{key}", options)
            self.assertIn(f"es_allocated < {size * 150}", options)
            req = block(self.policy, "es_train_" + key + "_request")
            self.assertIn(f"id = es_train_{key} value = {size * 5}", req)
            self.assertIn("has_country_flag = es_ai_owns_" + key, req)
            self.assertIn("is_ai = yes", req)
            if tier == 3:
                self.assertIn(f"original_tag = {tags}", req)
            # Locate the exact if/else_if by the unique name of the candidate.
            branches = [branch for _, _, _, group in blocks(options) for _, _, _, branch in blocks(group)
                        if f'has_template = "{name}"' in branch]
            self.assertEqual(len(branches), 1)
            branch = branches[0]
            if tier == 3:
                self.assertIn("has_tech = tech_fpv", branch)
                self.assertIn("tag = " + tags, branch)
            checks = {key: int(n)+1 for key, n in re.findall(r"check_variable = \{ es_budget_(\w+) > (\d+)", branch)}
            debits = {key: int(n) for key, n in re.findall(r"subtract_from_temp_variable = \{ es_budget_(\w+) = (\d+)", branch)}
            self.assertEqual(checks, debits)
            for item, amount in need.items():
                self.assertIn("num_target_equipment_in_armies@" + item + " }", raw)
                self.assertIn("num_equipment_in_armies@" + item + " }", raw)
                self.assertIn("num_equipment@" + item + " }", raw)
                if item in checks:
                    self.assertEqual(checks[item], math.ceil(amount * size * 1.25))
                else:
                    self.assertIn(item, FLOOR)
            per_model[key] = (people * size, Counter({k: v * size for k, v in need.items()}), Counter(checks))
        for tag in ("rus", "ukr"):
            for choices in product(*[(key, key + "_ii", key + "_" + tag) for key in BATCH]):
                people, needs, debits = zip(*(per_model[k] for k in choices))
                self.assertLessEqual(sum(people), 17000)
                if choices == tuple(BATCH):
                    self.assertEqual(sum(people), 13590)
                expense = sum(needs, Counter())
                reserved = sum(debits, Counter())
                self.assertNotIn("ifv_usa_chassis", expense)
                for item, amount in expense.items():
                    self.assertGreaterEqual(max(FLOOR.get(item, 0), reserved[item]), amount * 1.25)
        for gate in ("es_ai_recruit_watch", "es_ai_next_intake", "es_ai_intake_pending", "es_types > 1",
                     "es_ai_local_brake", "amount_manpower_in_deployment_queue", "has_manpower > 95000",
                     "es_ai_budget_models = yes", "es_ai_pick_models = yes", "es_ai_issue_models = yes"):
            self.assertIn(gate, self.week)

    def test_reproducible_templates(self):
        for name, contents in files().items():
            self.assertEqual(script(name), contents)
            self.assertIn("common/" + name, AI)
            self.assertNotIn("ifv_usa", contents)
        self.assertEqual(len(MODELS), 12)
        self.assertIn("common/ideas/ES_ai_recruitment.txt", AI)

    def test_shortage_retries_are_isolated(self):
        pick = block(self.models, "es_ai_pick_models")
        reset = block(self.models, "es_ai_retry_budget")
        keep = block(self.models, "es_ai_keep_more_families")
        self.assertIn("es_types > es_previous_count", keep)
        self.assertIn("es_types = es_previous_count", keep)
        for role in BATCH:
            self.assertIn(f"es_previous_{role} = es_pick_{role}", reset)
            self.assertIn(f"es_pick_{role} = es_previous_{role}", keep)
        budgets = set(re.findall(r"es_budget_(\w+) = es_free", self.models))
        self.assertGreater(len(budgets), 0)
        for item in budgets:
            self.assertIn(f"es_saved_{item} = es_budget_{item}", pick)
            self.assertIn(f"es_budget_{item} = es_saved_{item}", reset)
        orders = re.findall(r"es_ai_pick_(line|mobile|heavy) = yes", pick)
        self.assertEqual([tuple(orders[i:i+3]) for i in range(0, len(orders), 3)], list(permutations(BATCH)))
        self.assertEqual(pick.count("es_types < 3"), 5)
        self.assertEqual(pick.count("es_ai_retry_budget = yes"), 5)
        self.assertEqual(pick.count("es_ai_keep_more_families = yes"), 5)
        for code in (pick, reset, keep, *(block(self.models, "es_ai_pick_" + k) for k in BATCH)):
            for action in ("es_ai_issue_model_", "set_country_flag", "add_to_variable", "set_division_template_cap"):
                self.assertNotIn(action, code)

    def test_ukraine_shared_stock_example(self):
        # The first order used to take 200 out of 244 for Line, shutting out Mobile.
        costs = requirements()

        def choose(order, budget):
            chosen = {}
            for role in order:
                chosen[role] = 0
                for key in (role + "_ukr", role + "_ii", role):
                    supplies = costs[key][0]
                    use = math.ceil(supplies["ifv_sov_chassis"] * BATCH[role] * 1.25)
                    if supplies["sp_aa_chassis"] or use > budget:
                        continue
                    budget -= use
                    chosen[role] = identity(key)[2]
                    break
            return tuple(chosen[k] for k in BATCH)
        trials = [choose(order, 244) for order in permutations(BATCH)]
        self.assertEqual(trials[0], (3, 0, 1))
        self.assertEqual(max(trials, key=lambda picks: sum(bool(t) for t in picks)), (2, 2, 1))
        self.assertTrue(all(choose(order, 149)[1] == 0 for order in permutations(BATCH)))

    def test_ai_economy_is_bounded(self):
        economy = block(self.effects, "es_ai_training_economy")
        for item in ("is_ai = yes", "es_ai_at_war = yes", "has_capitulated = no",
                     "NOT = { has_country_flag = es_ai_support_drawn }", "set_country_flag = es_ai_support_drawn",
                     "support_equipment < 9000", "min = 0 max = 4500", "remove_ideas = es_ai_training_industry"):
            self.assertIn(item, economy)
        self.assertEqual(re.findall(r"add_equipment_to_stockpile = \{ type = (\w+)", economy),
                         ["support_equipment_1"] * 2)
        self.assertNotIn("add_equipment_to_stockpile", self.models + self.week)
        bonus = script("ideas/ES_ai_recruitment.txt")
        self.assertNotIn("ifv_usa", bonus)
        self.assertIn("support_equipment = { build_cost_ic = -0.20", bonus)
        self.assertNotIn("industrial_capacity_factory", bonus)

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
