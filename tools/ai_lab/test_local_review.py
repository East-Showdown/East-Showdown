"""Regression checks for scoped loss observations and isolated campaign runs."""
from datetime import date, timedelta
import json
import re
import unittest

from experiments.annual import LITE_SETTINGS, PRESETS, reserve_counters
from experiments.local_checks import CASES, overlay, validate
from experiments.local_review import (check_posture, deployed_cap, observed_days, ordinary_orders, review_start,
                                      target_buckets, totals, training_weeks)
from experiments.local_view import compare, recipe, reviews
from experiments.scenario_audit import sample_gaps
from test_scenarios import block, script


class LocalReviewTests(unittest.TestCase):
    def test_results_require_an_attacking_leader(self):
        actions = script("on_actions/ES_adaptive_ai.txt")
        for event, counter, weight in (("won", "wins", -2), ("lost", "losses", 1)):
            hook = block(actions, "on_army_leader_" + event + "_combat")
            limit = block(hook, "limit")
            self.assertIn("FROM.FROM = { is_attacker = yes }", limit)
            self.assertIn("FROM = { is_ai = yes has_country_flag = es_ai_running }", limit)
            self.assertIn(f"es_ai_attack_{counter} = 1", hook)
            self.assertIn(f"es_ai_result = {weight}", hook)
            self.assertEqual(hook.count("es_ai_note_attack_sector = yes"), 1)

    def test_region_matching_uses_same_map_as_the_pause(self):
        results = block(script("scripted_effects/ES_ai_losses.txt"), "es_ai_note_attack_sector")
        strategies = script("ai_strategy/ES_ai_losses.txt")
        areas = script("ai_areas/default.txt")
        used = set()
        for entry in re.split(r"\b(?:else_)?if\s*=\s*\{", results)[1:]:
            sector = re.search(r"es_ai_balance_(\w+)", entry)[1]
            observed = set(re.findall(r"is_fighting_in_strategic_region\s*=\s*(\d+)", entry))
            policy = block(strategies, "es_ai_pause_" + sector)
            targets = set()
            for name in set(re.findall(r"\barea\s*=\s*(\w+)", policy)):
                targets.update(block(block(areas, name), "strategic_regions").split())
            self.assertTrue(observed)
            self.assertEqual(targets, observed)
            self.assertFalse(used.intersection(observed))
            used.update(observed)
            self.assertIn("ratio = 0.50", policy)
            self.assertIn("execute_order = no", policy)
            self.assertIn("manual_attack = no", policy)
            self.assertNotIn("front_unit_request", policy)
        self.assertTrue(used)

    def test_local_memory_has_an_expiry_and_is_reset_per_side(self):
        code = script("scripted_effects/ES_ai_losses.txt")
        review = block(code, "es_ai_review_local_cost")
        clean = block(code, "es_ai_clear_loss_memory")
        for sector in ("south", "east", "north"):
            self.assertIn(f"es_ai_balance_{sector} > 3", review)
            self.assertIn(f"es_ai_balance_{sector} > 1", review)
            self.assertIn(f"es_ai_balance_{sector} < -1", review)
            self.assertIn(f"flag = es_ai_recent_{sector} value = 1 days = 28", review)
            for days in (5, 9):
                self.assertIn(f"flag = es_ai_pause_{sector} value = 1 days = {days}", review)
            for kind in ("pause", "recent"):
                self.assertIn(f"clr_country_flag = es_ai_{kind}_{sector}", clean)
        self.assertNotIn("set_global_flag", code)
        self.assertIn("check_variable = { es_ai_tempo > es_ai_pressure }", review)
        self.assertIn("check_variable = { es_ai_samples > 5 }", review)

    def test_mixed_combat_exception_requires_repeated_failed_attacks(self):
        review = block(script("scripted_effects/ES_ai_losses.txt"), "es_ai_review_local_cost")
        gate = review.split("set_temp_variable = { es_ai_confirmed = 0 }", 1)[1]
        limit = block(gate, "limit")
        for condition in ("es_ai_repeat = 1", "es_ai_phase = 4", "es_ai_attack_losses > 3",
                          "es_ai_attack_wins = 0", "es_ai_local_days > 3", "es_ai_status_units > 9",
                          "es_ai_local_status < 0.40"):
            self.assertIn(condition, limit)
        self.assertIn("es_ai_delta < 1", gate)
        self.assertIn("es_ai_tempo > 0.3", gate)

    def test_review_precedes_choice_and_resets_short_window_only(self):
        script_ai = script("scripted_effects/ES_adaptive_ai.txt")
        review = block(script_ai, "es_ai_review")
        order = ("es_ai_measure = yes", "es_ai_review_local_cost = yes", "es_ai_score = yes",
                 "es_ai_choose = yes", "es_ai_reset_samples = yes")
        self.assertEqual(sorted(order, key=review.index), list(order))
        reset = block(script_ai, "es_ai_reset_samples")
        for name in ("status_sum", "status_units", "local_days", "attack_losses", "attack_wins",
                     "balance_south", "balance_east", "balance_north"):
            self.assertIn(f"es_ai_{name} = 0", reset)
        self.assertNotIn("es_ai_local_memory", reset)
        self.assertIn("es_ai_clear_loss_memory = yes", block(script_ai, "es_ai_tick"))
        self.assertIn("NOT = { has_country_flag = es_ai_local_brake }",
                      block(script("scripted_triggers/ES_adaptive_ai.txt"), "es_ai_use_strike_groups"))

    def test_careful_exit_is_limited_to_an_unsuccessful_recovery(self):
        scoring = block(script("scripted_effects/ES_adaptive_ai.txt"), "es_ai_score")
        before = scoring.split("return=careful after_recovery")[0].rsplit("if = {", 1)[1]
        for condition in ("phase = 5", "phase_days > 6", "samples > 5", "local_memory > 0", "delta < 1",
                          "attack_wins = 0", "attack_losses > 2", "local_days > 2",
                          "local_cost > 2.5", "local_status < 0.45"):
            self.assertIn("es_ai_" + condition, block(before, "limit"))
        self.assertIn("add_to_variable = { es_ai_stable = 50 }", before)
        self.assertNotIn("set_country_flag", before)

    def test_startup_guard_uses_the_bookmark_window_directly(self):
        guard = block(script("ai_strategy/ES_ai_bookmarks.txt"), "es_ai_bookmark_orders")
        self.assertIn("is_ai = yes", guard)
        self.assertIn("es_ai_bookmark_window = yes", guard)
        self.assertNotIn("es_ai_phase", guard)
        self.assertIn("abort_when_not_enabled = yes", guard)
        for option in ("execute_order = no", "manual_attack = yes", "priority = 210"):
            self.assertIn(option, guard)

    def test_expansion_is_demand_limited_and_does_not_spawn(self):
        ready = block(script("scripted_effects/ES_ai_industry.txt"), "es_ai_training_week")
        for condition in ("es_ai_training_watch", "es_ai_training_ready", "ai_wants_divisions",
                          "es_demand > 7", "es_spare_inf > 20000", "es_spare_support > 4000",
                          "es_ai_can_train_reserve", "es_ai_reserve_cap < 8"):
            self.assertIn(condition, ready)
        self.assertEqual(ready.count("division_cap = 8"), 2)
        for invalid in ("create_unit", "add_manpower", "load_oob", "change_division_template",
                        "add_equipment_to_stockpile"):
            self.assertNotIn(invalid, ready)
        self.assertIn("es_ai_training_ready", block(script("ai_strategy/ES_training_ai.txt"),
                                                     "es_ai_training_extra"))

    def test_native_fixture_isolated_and_no_missing_results(self):
        data = overlay()
        self.assertEqual(data.count("{"), data.count("}"))
        self.assertEqual(data.count("es_ai_review_local_cost = yes"), len(CASES) + 1)
        log = "\n".join("ES-TEST local " + k + " " + " ".join(map(str, result)) for k, _, result in CASES)
        self.assertEqual(validate(log), len(CASES))
        for bad in (log + "\n" + log, log.partition("\n")[2], log.replace("small 1", "small 2")):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_lite_only_alters_profile_and_sampling(self):
        self.assertTrue({"lite", "lite_monthly"} <= set(PRESETS))
        self.assertNotRegex(LITE_SETTINGS, "difficulty|speed|manpower|resource|equipment")
        self.assertIn("draw_units=no", LITE_SETTINGS)
        self.assertEqual(sample_gaps([date(2023, 7, 1), date(2023, 9, 1)], "monthly"), 1)

    def test_weekly_probe_records_inputs_without_changing_recruitment(self):
        for tag in ("RUS", "UKR"):
            probe = reserve_counters(tag)
            self.assertIn("on_weekly_" + tag, probe)
            self.assertIn("ES-TRAIN " + tag + " audit=1", probe)
            self.assertEqual(probe.count("{"), probe.count("}"))
            self.assertNotRegex(probe, r"set_country_flag|add_manpower|es_ai_training_week|set_division|set_variable")
        with self.assertRaises(ValueError):
            reserve_counters("XXX")
        lines = ["[06:15:24][2023.06.04.01]: ES-TRAIN " + tag + " audit=1 wanted=708 divs=700 mp=80.1 "
                 "spare=20001 support=4001 phase=3 brake=0 watch=1 ready=0" for tag in ("RUS", "UKR")]
        log = "\n".join(lines)
        self.assertEqual([r["blocked"] for r in training_weeks(log)], ["", ""])
        gated = log.replace("708", "707").replace("80.1", "80").replace("4001", "4000").replace("brake=0", "brake=1")
        self.assertEqual(training_weeks(gated)[0]["blocked"], "demand people support brake")
        for bad in (lines[0], log + "\n" + log, log.replace("ready=0", "")):
            with self.assertRaises(ValueError):
                training_weeks(bad)

    def test_orders_have_distinct_start_and_creation_fields(self):
        order = b"\n\t\t\t\t\torder_instance={\n\t\t\t\t\t\ttype=2\n\t\t\t\t\t\tstarting_date="
        end = b"\n\t\t\t\t\t}"
        raw = b"\n\t\ttheatres={" + order + b'"1.1.1.1"' + end + order + b'"2023.6.1.20"' + end + b"\n\t\t}"
        self.assertEqual(ordinary_orders(raw), (2, 1))

    def test_monthly_pulses_handle_noon_start_and_refuse_gaps(self):
        def pulse(day, tag, hour):
            return (f"[07:00:01][2023.06.0{day}.{hour}]: ES-OBS {tag} off=1 def=3 all=400 "
                    "phase=3 divs=500 loss=0.2 mp=20 queue=0")
        log = "\n".join([pulse(1, "UKR", 20), pulse(2, "RUS", 7), pulse(2, "UKR", 20)])
        self.assertEqual(len(observed_days(log, "2023.6.1.12", date(2023, 6, 3))), 3)
        for bad in (log + "\n" + log, log.partition("\n")[2], log.replace("queue=0", "")):
            with self.assertRaises(ValueError):
                observed_days(bad, "2023.6.1.12", date(2023, 6, 3))

    def test_script_clock_uses_last_prefix_and_does_not_hide_missing_tags(self):
        start = "Start-date: 2023.6.1.12\n"
        rus = "[00:00:01][2023.06.01.12]: 12:00 ES-AI RUS startup phase=3\n"
        ukr = "[00:00:01][2023.06.01.12]: [00:00:02][2023.06.01.20]: 20:00 ES-AI UKR startup phase=4\n"
        self.assertEqual(review_start(start + rus + ukr)[2], {"RUS": True, "UKR": False})
        self.assertEqual(review_start(start)[2], {})
        with self.assertRaises(ValueError):
            review_start(start + rus + rus)

    def test_june_stabilization_checks_every_day_but_does_not_assume_zero_local_moves(self):
        log = ("Start-date: 2023.6.1.12\n"
               "[00:00:01][2023.06.01.12]: ES-AI RUS startup phase=3\n"
               "[00:00:01][2023.06.01.12]: ES-AI UKR startup phase=4\n")
        rows = [dict(day=str(date(2023, 6, 1) + timedelta(days=i)), tag="RUS", phase=3, off=i % 4)
                for i in range(1, 122)]
        report = check_posture(log, rows + [dict(day="2023-10-01", tag="RUS", phase=4, off=0)])
        self.assertEqual(report["checked"], 121)
        self.assertIsNone(report["dated"])
        for broken in (rows[:5], rows[1:], rows[:-1] + [dict(rows[-1], phase=4)], [dict(rows[0], dated=1)] +
                       [dict(r, dated=0) for r in rows[1:]]):
            with self.assertRaises(ValueError):
                check_posture(log, broken)
        for bad in (log.replace(".01.12]", ".01.13]"), log.replace("phase=3", "phase=4"), log.split("UKR")[0]):
            with self.assertRaises(ValueError):
                check_posture(bad, rows)

    def test_review_is_attached_to_the_first_snapshot_after_the_decision(self):
        log = ("[07:16:18][2023.06.30.20]: 20:00, 30 June, 2023 ES-COST UKR phase=4 "
               "off=3.807 def=3.1 days=7 strain=0.18 cost=2.57 status=0.435 wins=1 lost=0 "
               "delta=0 south=-2 east=0 north=0 bad=2 memory=3")
        item = reviews(log)["UKR", "2023-07-01"]
        self.assertEqual((item["day"], item["hour"], item["memory"]), ("2023-06-30", 20, 3))

    def test_lessons_recorded_before_and_after_a_review_keep_their_date(self):
        prefix = "[07:16:18][2022.12.12.06]: [07:16:19][2022.12.13.20]: 20:00 "
        log = "\n".join(prefix + record for record in (
            "ES-LESSON UKR sector=north repeat=1 days=9",
            "ES-LESSON UKR sector=east repeat=0 days=5",
            "ES-COST UKR off=3 def=4 days=7 strain=0.19 cost=2.7 status=0.33 wins=0 lost=5 delta=0 bad=0 memory=1",
            "ES-LESSON UKR return=careful after_recovery"))
        item = reviews(log)["UKR", "2022-12-14"]
        self.assertEqual(item["pauses"], [["north", 1, 9], ["east", 0, 5]])
        self.assertTrue(item["careful"])
        self.assertEqual(item, reviews(log, pulse=True)["UKR", "2022-12-13"])
        with self.assertRaises(ValueError):
            reviews(log.splitlines()[0])

    def test_result_split_distinguishes_country_and_counts_each_end_once(self):
        opening = {"RUS": {7}, "UKR": {8}}
        events = [("1", "RUS", 7, 1, 10, 25), ("2", "RUS", 7, 0, 2, 1),
                  ("3", "UKR", 7, 1, 12, 30), ("4", "RUS", 9, 1, 4, 1)]
        result = {(r["tag"], r["active_at_cut"]): r for r in target_buckets(opening, events)}
        self.assertEqual(result["RUS", 1]["attack_loss"], 12)
        self.assertEqual(result["RUS", 1]["failed_loss"], 10)
        self.assertEqual(result["RUS", 0]["repelled"], 1)
        self.assertEqual(result["UKR", 0]["failed_loss"], 12)
        self.assertEqual(result["UKR", 1]["logged"], 0)

    def test_view_does_not_compare_unmatched_continuations(self):
        run = dict(id="a", seed="123", monthly=False, observations={"RUS": {"2023-06-01": {}}})
        self.assertEqual(compare("pair", run, dict(run, id="b"))["days"], ["2023-06-01"])
        for patch in (dict(seed="124"), dict(monthly=True), dict(observations={"RUS": {}})):
            with self.assertRaises(ValueError):
                compare("pair", run, dict(run, **patch))

    def test_view_recipe_reuses_only_names_and_presentation(self):
        data = dict(pairs=[dict(title="T", note="N", a="a_pulse", b="b_pulse")],
                    runs={k + "_pulse": dict(id=k, pulse=True) for k in ("a", "b")})
        document = '<script type="application/json" id="pack">' + json.dumps(data) + '</script>'
        self.assertEqual(recipe(document), ([], [("T|N", "a", "b")]))
        for invalid in (document + document, "", document.replace("true", "false", 1)):
            with self.assertRaises(ValueError):
                recipe(invalid)

    def test_training_cap_is_read_from_the_template_not_a_script_counter(self):
        raw = (b"\ndivision_templates={\n\tdivision_template={\n\t\tid={ id=5 type=52 }"
               b"\n\t\tdivision_cap=8\n\t}\n}\n")
        self.assertEqual(deployed_cap(raw, b"{ id=5 type=52 }"), 8)
        self.assertIsNone(deployed_cap(raw, None))
        with self.assertRaises(ValueError):
            deployed_cap(raw, b"{ id=6 type=52 }")

    def test_country_war_losses_do_not_include_unrelated_tags(self):
        def pair(a, b):
            return (f'\n\t\t\t\t\twar_relation={{ first="{a}" second="{b}" start_date="2022.2.24.2"\n'
                    'first_casualties=50 second_casualties=20').encode()
        self.assertEqual(totals(pair("UKR", "RUS") + pair("UKR", "DPR")), {"RUS": 20, "UKR": 50})


if __name__ == "__main__":
    unittest.main()
