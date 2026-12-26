"""Contracts between the East Showdown scripts, map and scenario runner."""
from datetime import date
import hashlib
import re
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from campaign import raw_timeline
from experiments.annual import AI
from experiments.scenario_supply import inventory
from experiments.scenario_cohorts import count as cohort_count
from experiments.scenario_checks import make_fixture, reserve_checks
from experiments.scenario_audit import sample_gaps, weekly_trace
from experiments.scenario_decisions import blocks, clean, status, unique_mobilization
from experiments.scenario_mobilization import first_cohort, army_counts, event_window, focus_date
from experiments.scenario_evidence import check_archive
from experiments.scenario_metrics import ai_records, data, factory_use, geography, reserve_training, template_layouts, training
from experiments.scenario_runs import OPTIONS, RULES, STARTS, rule_default, skip_queued
from experiments.scenario_routes import change
from experiments.scenario_view import check_choice, dated, pct

ROOT = Path(__file__).resolve().parents[2]


def script(path):
    return (ROOT / "common" / path).read_text(encoding="utf-8-sig")


def block(text, key):
    m = re.search(r"(?m)^[ \t]*" + re.escape(key) + r"\s*=\s*\{", text)
    if not m:
        raise ValueError(key)
    depth = 1
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|#[^\n]*|[{}]', text[m.end():]):
        depth += (token[0] == "{") - (token[0] == "}")
        if depth == 0:
            return text[m.end():m.end() + token.start()]
    raise ValueError("Unbalanced: " + key)


class ScenarioTests(unittest.TestCase):
    def test_historical_mobilization_uses_the_original_focus_rewards(self):
        plan = block(script("ai_strategy_plans/RUS_historical_strategy_plan.txt"), "RUS_SMO_historical_plan")
        order = block(plan, "ai_national_focuses").split()
        milestones = ("RUS_Start_covert_mobilization", "RUS_forced_measures",
                      "RUS_amendments_to_the_Law_on_Mobilization", "RUS_Contract_advertising",
                      "RUS_Expand_VS_RF", "RUS_begin_partial_mobilization", "RUS_Expansion_of_Uralvagonzavod",
                      "RUS_Contract_with_Titan_Central_Design_Bureau", "RUS_new_set_of_equipment",
                      "RUS_Nizhny_Novgorod_mortars")
        self.assertEqual([x for x in order if x in milestones], list(milestones))
        self.assertNotIn("RUS_general_mobilization", order)
        self.assertIn("is_historical_focus_on = yes", block(plan, "enable"))
        self.assertNotIn("complete_national_focus", plan)
        self.assertNotIn("add_manpower", plan)
        source = script("national_focus/RUS_before_start_SMO.txt")
        self.assertIn("total_irrecoverable_loses_k > 15", source)
        self.assertRegex(source, r"RUS_amendments_to_the_Law_on_Mobilization_cf\s+days > 60")
        self.assertIn("load_oob = RUS_first_mobiks", source)

    def test_decision_selection_excludes_rng_and_keeps_timers(self):
        raw = b"""\n\t\tdecision_status={
\t\t\trandom_item={
\t\t\t\tdecision="not_taken"
\t\t\t}
\t\t\tdecision_to_remove={
\t\t\t\tdecision="selected"
\t\t\t}
\t\t\tactive_timed_decision={
\t\t\t\tdecision="ongoing"
\t\t\t\tstate=active
\t\t\t}
\t\t\tdecisions_taken={
\t\t\t\tselected
\t\t\t}
\t\t}
"""
        self.assertEqual(status(raw), {"selected": {"decision_to_remove", "taken"}, "ongoing": {"active"}})
        body = clean('abc = { label = "not a } # comment" # foo }\\n nested = { } }'.replace("\\n", "\n"))
        self.assertEqual([key for key, *_ in blocks(body)], ["abc"])

    def test_ukrainian_second_stage_probe_reads_conditions_without_forcing_a_choice(self):
        text = make_fixture("ukr47")["common/on_actions/zz_es_test.txt"]
        self.assertIn("NOT = { date < 2024.02.24 }", text)
        self.assertIn("UKR_Form_47_mekhanizovana_executed_flag", text)
        self.assertIn("has_decision = UKR_Form_47_mekhanizovana", text)
        self.assertNotRegex(text, r"\b(activate_decision|add_manpower|add_political_power|set_country_flag)\b")

    def test_late_event_recreates_an_unused_template_before_the_first_spawn(self):
        rel = "history/units/RUS_bars.txt"
        self.assertIn(rel, AI)
        body = block((ROOT / rel).read_text(encoding="utf-8-sig"), "instant_effect")
        self.assertLess(body.index("ensure_unit_template_RUS_Batalion_BARS = yes"), body.index("create_unit = {"))
        self.assertEqual(body.count("create_unit = {"), 10)
        effect = block(script("scripted_effects/ES_ensure_RUS_units_templates_scripted_effects.txt"),
                       "ensure_unit_template_RUS_Batalion_BARS")
        name = "Batalion Armeyskogo Rezerva Strany"
        self.assertIn(f'NOT = {{ has_template = "{name}" }}', effect)
        self.assertIn(f'name = "{name}"', block(effect, "division_template"))
        self.assertEqual(body.count(f'division_template = \\"{name}\\"'), 10)

    def test_supply_reports_exclude_upgrades_and_unrelated_items(self):
        raw = (b"\n\t\t\t\tequipment={\n\t\t\t\t\tequipment={\n\t\t\t\t\t\tid={ id=15 type=70 }"
               b"\n\t\t\t\t\t\tamount=14\n\t\t\t\t\t}\n\t\t\t\t}"
               b"\n\t\t\t\trequests={\n\t\t\t\t\treinforcement={\n" + b"\t"*8 + b"uniform_equipment=7"
               b"\n\t\t\t\t\t}\n\t\t\t\t\tupgrades={\n" + b"\t"*8 + b"uniform_equipment=5"
               b"\n\t\t\t\t\t}\n\t\t\t\t}")
        self.assertEqual(inventory(raw, {b"15": "uniform_equipment"}),
                         ({"uniform_equipment": 14}, {"uniform_equipment": 7}))
        self.assertEqual(inventory(raw, {b"15": None}), ({}, {"uniform_equipment": 7}))

    def test_only_active_units_and_retired_names_are_separate(self):
        raw = (b'\n\t\tdivision_names_tracker={\n\t\t\tpost_mortem={\n\t\t\t\toverride="Foo"'
               b'\n\t\t\t}\n\t\t\tpost_mortem={\n\t\t\t\toverride="Foo 2"\n\t\t\t}\n\t\t}'
               b'\n\t\tunits={\n\t\t\tdivision={\n\t\t\t\tid={ id=88 type=51 }'
               b'\n\t\t\t\tname={\n\t\t\t\t\toverride="Foo 3"\n\t\t\t\t}\n\t\t\t}\n\t\t}')
        self.assertEqual(cohort_count(raw, "Foo"), dict(active=1, engine_ids="88/51",
                                                       script_ids="0", retired_names=2))

    def test_mobilization_shared_ids_require_one_exact_completion(self):
        a, b = "DPR_mobilization_decision", "LPR_mobilization_decision"
        day = date(2022, 2, 5)
        end = (day, "decision_to_re_enable")
        before = (date(2022, 2, 4), "decision_to_re_enable")
        self.assertEqual(unique_mobilization({a, b}, day, {a: [end], b: [before]}), a)
        self.assertEqual(unique_mobilization({a, b}, day, {a: [before], b: [end]}), b)
        self.assertIsNone(unique_mobilization({a, b}, day, {a: [end], b: [end]}))
        self.assertIsNone(unique_mobilization({a, b}, day, {a: [before]}))
        self.assertIsNone(unique_mobilization({a, "other"}, day, {a: [end]}))

    def test_mobilization_uses_last_game_stamp_and_exact_focus(self):
        line = "[2022.09.12.19] [2022.09.13.01]: Russia: Focus RUS_begin_partial_mobilization"
        self.assertEqual(focus_date(line, "RUS_begin_partial_mobilization"), "2022-09-13")
        self.assertIsNone(focus_date(line, "RUS_begin_partial"))
        self.assertEqual(sorted(event_window([line]))[:3], [date(2022, 9, i) for i in (12, 13, 14)])
        self.assertEqual(event_window([]), set())
        with self.assertRaises(ValueError):
            focus_date("Focus RUS_forced_measures", "RUS_forced_measures")

    def test_mobilization_counts_script_ids_not_growth_in_total_units(self):
        self.assertEqual(len(first_cohort(ROOT)), 220)
        raw = (b"\n\t\tunits={\n\t\t\tdivision={\n\t\t\t\tscript_id=17261"
               b"\n\t\t\t\t\tarmy_manpower_value={\n\t\t\t\t\t\tvalue={ tag=RUS value=73 }\n\t\t\t\t\t}"
               b"\n\t\t\t\t\tarmy_manpower_need={\n\t\t\t\t\t\tvalue={ tag=RUS value=90 }\n\t\t\t\t\t}"
               b"\n\t\t\t}\n\t\t\tdivision={\n\t\t\t\tscript_id=17262\n\t\t\t}\n\t\t}")
        self.assertEqual(army_counts(raw, {17261}), dict(units=2, deployed=73, target=90,
                         missing=17, first_units=1, first_people=73))

    def test_wgn_priority_boost_preserves_decision_costs_and_conditions(self):
        gate = block(script("scripted_triggers/ES_ai_wgn.txt"), "es_ai_wgn_intake_needed")
        for item in ("es_ai_wgn_in_war = yes", "es_ai_wgn_stage > 0", "num_divisions < 24",
                     "has_political_power > 19", "NOT = { has_country_flag = es_ai_wgn_recent_intake }"):
            self.assertIn(item, gate)
        self.assertNotRegex(gate, r"(?m)^\s*political_power\s*[<>]")
        note = block(script("scripted_effects/ES_ai_wgn.txt"), "es_ai_wgn_note_intake")
        self.assertIn("is_ai = yes", note)
        self.assertIn("value = 1 days = 31", note)
        self.assertNotIn("activate_decision", note)
        decisions = script("decisions/WGN_decisions.txt")
        for i in range(1, 10):
            action = block(decisions, f"WGN_prisoner_recruitment_decision_{i}")
            weight = block(action, "ai_will_do")
            self.assertIn("base = 40", weight)
            self.assertIn("factor = 6 es_ai_wgn_intake_needed = yes", weight)
            self.assertIn("es_ai_wgn_note_intake = yes", block(action, "complete_effect"))
            self.assertIn("RF_ban_prisoner_recruitment", block(action, "visible"))
            self.assertIn("has_completed_focus = WGN_kproject", block(action, "available"))
            self.assertIn("load_oob = WGN_Wagner_3", block(action, "remove_effect"))
            self.assertRegex(action, r"cost\s*=\s*10\b")
            self.assertRegex(action, r"days_remove\s*=\s*30\b")

    def test_no_malformed_numeric_spawn_factors_in_formation_decisions(self):
        for tag in ("RUS", "UKR", "WGN", "DPR", "LPR"):
            self.assertNotRegex(script("decisions/" + tag + "_decisions.txt"),
                                r"start_(?:equipment|experience)_factor\s*=\s*\d+\.\d+\.")

    def test_donbas_decision_receivers_and_templates(self):
        decisions = script("decisions/LPR_decisions.txt")
        for name, count in [("LPR_russian_dobrobaty", 3), ("LPR_russian_motostrelky", 2)]:
            action = block(decisions, name)
            # ROOT is the country taking the LPR decision. Ignore owners embedded in variant strings.
            self.assertEqual(re.findall(r"(?m)^\s*owner\s*=\s*(\w+)", action), ["ROOT"] * count)
            self.assertNotIn("owner = DPR", re.sub(r"#.*", "", action))
        mobilization = block(decisions, "LPR_mobilization_decision")
        self.assertNotIn("create_unit =", mobilization)
        self.assertIn("add_equipment_to_stockpile", mobilization)
        source = script("national_focus/DPR.txt")
        self.assertLess(source.index("ensure_unit_template_DPR_Teretorialnaya_oborona = yes"),
                        source.index("es_spawn_dpr_ccbda5caa6d6 = yes"))
        key = "ensure_unit_template_LPR_Strelkoviy_Batalion_Rezerva_NM_LPR"
        self.assertEqual(script("national_focus/LPR.txt").count(key + " = yes"), 3)
        ensure = block(script("scripted_effects/ES_ensure_LPR_units_templates_scripted_effects.txt"), key)
        self.assertIn('NOT = { has_template = "Strelkoviy Batalion Rezerva NM LPR" }', ensure)
        self.assertEqual(ensure.count("division_template = {"), 1)
        self.assertIn("NOT = { date < 2024.02.24 }", block(script("decisions/UKR_decisions.txt"), "UKR_Form_47_mekhanizovana"))

    def test_weekly_report_uses_latest_game_timestamp_and_rejects_duplicates(self):
        line = ("[22:02:07][2024.12.31.24]: [22:02:09][2025.01.01.01]: ES-TEST weekly UKR "
                "permitted=1 eligible=0 busy=0 shortage=1 cooldown=0 late=0 west=0 east=0 six=1 seven=1 "
                "phase=3 days=880 ready=0 mp=54.12 pressure=1.3 strain=0.2 delta=-2 cp=5")
        row, = weekly_trace(["other", line])
        self.assertEqual((row["day"], row["tag"], row["delta"]), ("2025-01-01", "UKR", "-2"))
        with self.assertRaises(ValueError):
            list(weekly_trace([line, line]))
        with self.assertRaises(ValueError):
            list(weekly_trace([line.replace("ready=0", "ready=?")]))

    def test_calendar_cadence_is_explicit(self):
        stamps = [date(2022, 12, 1), date(2023, 1, 1), date(2023, 2, 1)]
        self.assertEqual(sample_gaps(stamps, "monthly"), 0)
        self.assertEqual(sample_gaps(stamps, "daily"), 60)
        self.assertEqual(sample_gaps([date(2022, 1, 7), date(2022, 1, 8)], "daily", date(2022, 1, 2)), 5)
        with self.assertRaises(ValueError):
            sample_gaps(stamps, "daily", date(2023, 1, 1))
        self.assertEqual(sample_gaps(stamps[::2], "monthly"), 1)
        with self.assertRaises(ValueError):
            sample_gaps(stamps + [date(2023, 3, 2)], "monthly")
        with self.assertRaises(ValueError):
            sample_gaps(stamps + stamps[-1:], "daily")

    def test_saved_concentration_target_is_distinct_from_source_and_ordinary_order(self):
        block = (b"\n\t\tai={\n\t\t\tforce_concentration_target={\n\t\t\t\ttarget=5220"
                 b"\n\t\t\t\tfrom=15983\n\t\t\t}\n\t\t\tforce_concentration_target={"
                 b"\n\t\t\t\ttarget=15983\n\t\t\t}\n\t\t\tnum_wanted_divisions=950"
                 b"\n\t\t\tdesire_update_land_template=0\n\t\t}\n\t\ttarget=111")
        groups = {key: set() for key in ("approach", "west", "donbas", "south", "kharkiv", "sumy")}
        groups.update(centre={5220}, city={5220, 111})
        parsed = ai_records(block, groups)
        self.assertEqual((parsed["fc_targets"], parsed["fc_city"], parsed["fc_centre"]), (2, 1, 1))
        self.assertEqual(parsed["fc_target_ids"], "5220 15983")
        self.assertEqual(parsed["wanted_divisions"], 950)
        self.assertEqual(parsed["edit_desire"], 0)
        self.assertIsNone(ai_records(b"", groups)["edit_desire"])

    def test_archive_manifest_covers_each_payload_once(self):
        checksum = hashlib.sha256(b"verified").hexdigest()
        entry = f"{checksum}  runs/sample.csv\n"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.zip"
            for value, manifest in ((b"verified", entry), (b"changed", entry), (b"verified", entry * 2)):
                with zipfile.ZipFile(path, "w") as out:
                    out.writestr("runs/sample.csv", value)
                    out.writestr("SHA256SUMS", manifest)
                if value == b"verified" and manifest == entry:
                    self.assertEqual(check_archive(path), {"runs/sample.csv": checksum})
                else:
                    with self.assertRaises(ValueError):
                        check_archive(path)

    def test_route_classification_keeps_theatre_front_section_and_order_distinct(self):
        prior = {("16", 210, "1", 754)}
        for current, expected in ((("16", 210, "1", 754), "same"), (("16", 210, "1", 122), "order"),
                                  (("16", 210, "3", 122), "section"), (("16", 211, "1", 754), "front"),
                                  (("15", 210, "1", 754), "theatre")):
            self.assertEqual(change(prior, {current}), expected)
        self.assertEqual(change(set(), set()), "no_front")
        self.assertEqual(change(prior, set()), "released")
        self.assertEqual(change(set(), prior), "assigned")

    def test_only_named_pending_game_can_be_skipped(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            requests = root / "requests"
            requests.mkdir()
            (requests / "optional.skip").write_text("optional", encoding="utf8")
            self.assertFalse(skip_queued(root, "control"))
            self.assertTrue(skip_queued(root, "optional"))
            self.assertFalse(skip_queued(root, "optional"))
            self.assertFalse((root / "optional").exists())

    def test_four_bookmarks_and_one_adaptive_controller(self):
        self.assertEqual(set(STARTS), {"jan", "apr", "sep", "jun23"})
        for stamp in STARTS.values():
            text = script(f"bookmarks/EAST_SHOWDOWN_{stamp}.txt")
            entry = re.search(r"(?m)^\s*date\s*=\s*([\d.]+)", text)
            self.assertEqual(list(map(int, entry[1].split(".")[:3])), list(map(int, stamp.split("_"))))
        actions = "\n".join(p.read_text(encoding="utf-8-sig") for p in (ROOT / "common/on_actions").glob("*.txt"))
        self.assertEqual(actions.count("es_ai_tick = yes"), 2)
        self.assertEqual(actions.count("es_ai_industry_week = yes"), 2)
        self.assertEqual(actions.count("es_ai_sync_plan = yes"), 1)
        self.assertEqual(actions.count("es_ai_wgn_tick = yes"), 1)
        self.assertEqual(actions.count("es_ai_bz_tick = yes"), 2)
        choose = block(script("scripted_effects/ES_adaptive_ai.txt"), "es_ai_choose")
        self.assertLess(choose.index("es_ai_emergency"), choose.index("es_ai_posture_start"))
        self.assertIn("es_ai_bookmark_initiative = yes", choose)
        initiative = block(script("scripted_triggers/ES_ai_bookmarks.txt"), "es_ai_bookmark_initiative")
        self.assertIn("tag = RUS ES_is_april_2022_start = yes", initiative)
        self.assertIn("tag = UKR ES_is_september_2022_start = yes", initiative)
        self.assertIn("tag = UKR es_ai_summer_2023_start = yes", initiative)
        self.assertIn("es_ai_war_days = 1", block(script("scripted_triggers/ES_ai_bookmarks.txt"), "es_ai_posture_start"))
        south = block(script("ai_strategy/ES_ai_bookmarks.txt"), "ES_ai_bookmark_ukr_south")
        self.assertIn("es_ai_summer_2023_start = yes", block(south, "allowed"))
        self.assertIn("es_ai_phase = 4", block(south, "enable"))
        self.assertNotIn("add_ideas = ES_ai_autoplan_paused", script("scripted_effects/ES_ai_behavior_effects.txt"))

    def test_wartime_bookmarks_prime_before_daily_updates_without_aging_the_campaign(self):
        startup = block(script("on_actions/ES_adaptive_ai.txt"), "on_startup")
        for side in ("RUS", "UKR"):
            self.assertIn("es_ai_prime_bookmark = yes", block(startup, side))
        self.assertNotIn("es_ai_tick = yes", startup)
        prime = block(script("scripted_effects/ES_adaptive_ai.txt"), "es_ai_prime_bookmark")
        for condition in ("is_ai = yes", "has_capitulated = no", "es_ai_bookmark_window = yes",
                          "NOT = { has_country_flag = es_ai_running }",
                          "NOT = { has_country_flag = es_ai_opening_closed }",
                          "NOT = { has_variable = es_ai_phase }"):
            self.assertIn(condition, block(prime, "limit"))
        self.assertLess(prime.index("es_ai_emergency = yes"), prime.index("es_ai_bookmark_initiative = yes"))
        self.assertIn("es_ai_previous = 1", prime)
        self.assertIn("es_ai_phase = 4", block(prime, "else_if"))
        self.assertIn("es_ai_phase = 3", block(prime, "else"))
        self.assertNotRegex(prime, "es_ai_(war_days|review_in|phase_days|review_reserve)")
        fallback = block(block(script("ai_strategy/ES_adaptive_ai.txt"), "es_ai_stabilize"), "enable")
        self.assertIn("es_ai_bookmark_initiative = no", fallback)
        self.assertIn("NOT = { has_variable = es_ai_phase }", fallback)

    def test_strike_groups_use_only_surplus_and_leave_ordinary_orders_local(self):
        strategy = script("ai_strategy/ES_ai_autoplan.txt")
        active = block(strategy, "es_ai_strike_groups")
        paused = block(strategy, "es_ai_no_new_groups")
        for policy, enabled, weight in ((active, "yes", 10), (paused, "no", -15)):
            for key in ("is_ai = yes", "has_capitulated = no", "es_ai_at_war = yes",
                        "es_ai_use_strike_groups = " + enabled):
                self.assertIn(key, block(policy, "enable"))
            self.assertIn(f"type = force_concentration_factor value = {weight} ", policy)
            self.assertIn("abort_when_not_enabled = yes", policy)
        gate = block(script("scripted_triggers/ES_adaptive_ai.txt"), "es_ai_use_strike_groups")
        self.assertEqual(re.findall(r"es_ai_phase = (\d)", gate), ["4", "2"])
        self.assertIn("tag = RUS", block(gate, "AND"))
        for key in ("country_trigger = { has_war_with = FROM }", "execution_type = careful",
                    "execute_order = no", "manual_attack = yes"):
            self.assertIn(key, active)
        for name in ("RUS", "UKR", "ES_ai_plans", "ES_adaptive_ai", "ES_ai_autoplan", "ES_ai_bookmarks"):
            rule = script(f"ai_strategy/{name}.txt")
            self.assertNotRegex(rule, r"execute_order\s*=\s*yes", name)
            if name != "ES_ai_autoplan":
                self.assertNotRegex(rule, r"type\s*=\s*force_concentration_factor\b", name)
        defines = script("defines/aI_front.lua")
        self.assertRegex(defines, r"NAI\.AIFC_UNIT_RATIO_BASE\s*=\s*0\.15\b")
        self.assertRegex(defines, r"NAI\.MIN_PLAN_VALUE_TO_MICRO_INACTIVE\s*=\s*0\.0\b")
        self.assertNotIn("NAI.MIN_PLAN_VALUE_TO_MICRO_INACTIVE", script("defines/ES_defines.lua"))
        self.assertRegex(defines, r"NAI\.AIFC_MAX_NR_FRONTS\s*=\s*2\b")
        self.assertRegex(defines, r"NAI\.MAX_MICRO_ATTACKS_PER_ORDER\s*=\s*3\b")

    def test_summer_south_only_during_first_ukrainian_activity(self):
        policy = block(script("ai_strategy/ES_ai_bookmarks.txt"), "ES_ai_bookmark_ukr_south")
        self.assertIn("original_tag = UKR", block(policy, "allowed"))
        enable = block(policy, "enable")
        for condition in ("is_ai = yes", "has_capitulated = no", "has_war_with = RUS",
                          "es_ai_phase = 4", "es_ai_previous = 1",
                          "NOT = { has_country_flag = es_ai_summer_late_entry }",
                          "ES_UKR_summer_2023_campaign_exhausted = no",
                          "NOT = { has_country_flag = ES_UKR_summer_2023_aifc_priorities_finished }"):
            self.assertIn(condition, enable)
        self.assertNotIn("date <", enable)
        self.assertIn("abort_when_not_enabled = yes", policy)
        effects = script("scripted_effects/ES_adaptive_ai.txt")
        self.assertIn("set_country_flag = es_ai_summer_late_entry", block(effects, "es_ai_tick"))
        transition = block(block(effects, "es_ai_review"), "if")
        self.assertIn("NOT = { check_variable = { es_ai_phase = es_ai_next } }", transition)
        self.assertIn("set_variable = { es_ai_previous = es_ai_phase }", transition)

    def test_summer_weights_cover_targets_and_leave_other_fronts_local(self):
        policy = block(script("ai_strategy/ES_ai_bookmarks.txt"), "ES_ai_bookmark_ukr_south")
        orders = re.findall(r"ai_strategy\s*=\s*\{\s*type = front_control([^{}]+)\}", policy)
        self.assertEqual(len(orders), 1)
        attack = orders[0]
        self.assertIn("execute_order = no", attack)
        self.assertIn("manual_attack = yes", attack)
        self.assertNotIn("manual_attack = no", policy)
        self.assertIn("ordertype = front", attack)
        self.assertGreater(int(re.search(r"priority = (\d+)", attack)[1]), 140)
        hold, = re.findall(r"ai_strategy\s*=\s*\{\s*type = force_concentration_front_factor([^{}]+)\}", policy)
        self.assertIn("value = -100", hold)
        self.assertIn("area = lygansk", hold)
        areas = script("ai_areas/default.txt")
        def regions(order):
            self.assertNotRegex(order, r"\btag\s*=")
            self.assertIn("ratio = 0.50", order)
            result = set(map(int, re.findall(r"strategic_region = (\d+)", order)))
            for name in re.findall(r"area = (\w+)", order):
                result.update(map(int, block(block(areas, name), "strategic_regions").split()))
            return result
        south, east = regions(attack), regions(hold)
        self.assertTrue({57, 106, 107, 108, 109, 27, 110, 111, 116} <= south)
        self.assertTrue({63, 118, 119, 120, 121} <= east)
        self.assertFalse(south & east)
        self.assertEqual(set(re.findall(r"\bstate = (\d+)", attack)), {"714", "213"})

    def test_stabilization_pauses_plans_but_allows_careful_local_moves(self):
        policies = script("ai_strategy/ES_adaptive_ai.txt")
        stable = block(policies, "es_ai_stabilize")
        self.assertIn("original_tag = RUS", block(stable, "allowed"))
        self.assertIn("original_tag = UKR", block(stable, "allowed"))
        for key in ("is_ai = yes", "es_ai_at_war = yes", "es_ai_phase = 3", "has_capitulated = no"):
            self.assertIn(key, block(stable, "enable"))
        self.assertIn("abort_when_not_enabled = yes", stable)
        order = block(stable, "ai_strategy")
        for key in ("type = front_control", "ordertype = front", "country_trigger = { has_war_with = FROM }",
                    "execution_type = careful", "execute_order = no", "manual_attack = yes"):
            self.assertIn(key, order)
        self.assertNotIn("manual_attack = no", order)
        self.assertNotIn("execute_order = yes", order)
        for side in ("RUS", "UKR"):
            self.assertNotIn("es_ai_phase = 3", block(policies, f"es_ai_{side}_careful"))
            self.assertIn("execute_order = no", block(policies, f"es_ai_{side}_careful"))
            hold = block(policies, f"es_ai_{side}_hold")
            self.assertNotIn("es_ai_phase = 3", block(hold, "enable"))
            self.assertIn("execute_order = no", block(hold, "ai_strategy"))
            self.assertIn("manual_attack = no", block(hold, "ai_strategy"))
        border = script("ai_strategy/ES_ai_border.txt")
        reclaim = block(block(border, "es_ai_border_reclaim"), "ai_strategy")
        self.assertIn("ratio = 0.50", reclaim)
        self.assertIn("has_state_flag = es_ai_bz_respond", reclaim)
        priority = lambda s: int(re.search(r"priority = (\d+)", s)[1])
        self.assertGreater(priority(order), priority(block(border, "es_ai_border_response")))
        self.assertGreater(priority(order), priority(block(border, "es_ai_border_follow")))
        self.assertLess(priority(order), priority(reclaim))

    def test_summer_russia_stabilization_expires_on_october_first(self):
        ai = script("scripted_effects/ES_adaptive_ai.txt")
        choose = block(ai, "es_ai_choose")
        self.assertIn("es_ai_emergency = yes", block(choose, "if"))
        hold = block(choose, "else_if")
        self.assertEqual(block(hold, "limit").split(),
                         "tag = RUS es_ai_summer_2023_start = yes date < 2023.10.1".split())
        self.assertIn("es_ai_next = 3", hold)
        self.assertIn("tag = RUS es_ai_summer_2023_start = yes NOT = { date < 2023.10.1 } date < 2023.10.2",
                      " ".join(block(ai, "es_ai_tick").split()))
        summer = block(script("scripted_triggers/ES_ai_bookmarks.txt"), "es_ai_summer_2023_start")
        self.assertIn("NOT = { has_start_date < 2023.6.1 }", summer)
        self.assertIn("has_start_date < 2023.6.2", summer)

    def test_private_game_rules(self):
        source = (ROOT / RULES).read_bytes()
        self.assertEqual(rule_default(source, "OFF"), source)
        for option in OPTIONS:
            overlay = rule_default(source, option)
            rule = block(overlay.decode("utf-8"), "es_russian_operation_rule")
            self.assertIn(f'name = "ES_OPERATION_OF_SMO_{option}"', block(rule, "default"))
            self.assertEqual(len(re.findall(r'\bdefault\s*=', rule)), 1)
            self.assertEqual(len(re.findall(r'\boption\s*=', rule)), 8)
        with self.assertRaises(ValueError):
            rule_default(source, "TYPO")

    def test_forced_plans_and_decisions(self):
        choices = ("FULLBACK", "KIYEV", "KIYEVFULLBACK", "BORDER", "NOVOROS", "DONBASS", "DNEPRR", "DNEPRL")
        prefs = block(script("scripted_effects/ES_ai_plans.txt"), "es_ai_choose_plan")
        decisions = script("decisions/RUS_decisions.txt")
        names = ["RUS_gp_SMO_" + k for k in (
            "full_scale_invasion", "offensive_on_kyiv", "concentrated_attack_on_kyiv",
            "from_border_to_border", "offensive_towards_novorossia",
            "send_troops_to_the_republic_of_donbass")] + ["RUS_rightbank_Dnieper", "RUS_leftbank_Dnieper"]
        for n, (option, name) in enumerate(zip(choices, names), 1):
            self.assertRegex(prefs, rf"option = ES_OPERATION_OF_SMO_{option}\s*}}\s*}}\s*set_variable = {{ es_ai_plan = {n} }}")
            action = block(decisions, name)
            self.assertIn(f"es_ai_plan = {n} }}", block(action, "ai_will_do"))
            self.assertIn(f"SMO_military_objectives_variable value = {n} }}", action)
        first = block(block(decisions, "RUS_gp_SMO_offensive_on_the_dnieper"), "ai_will_do")
        self.assertEqual(re.findall("es_ai_plan = (\\d+)", first), ["7", "8"])

    def test_preference_does_not_count_as_a_completed_plan(self):
        early = "ES-PLAN RUS preference=8\n"
        first = "Decision RUS_gp_SMO_offensive_on_the_dnieper: complete_effect\n"
        second = "Decision RUS_leftbank_Dnieper: complete_effect\n"
        selected = "ES-PLAN RUS selected=8\n"
        check_choice(8, early + first + second + selected, "DNEPRL")
        for parts in (early, early + first + selected, early + second + selected, early + selected + first + second):
            with self.assertRaises(ValueError):
                check_choice(8, parts)
        with self.assertRaises(ValueError):
            check_choice(8, early + first + second + selected, "DNEPRR")

    def test_release_files_are_frozen_and_balanced(self):
        self.assertEqual(len(AI), len(set(AI)))
        for rel in AI:
            path = ROOT / rel
            self.assertTrue(path.is_file(), rel)
            if path.suffix != ".txt" or not path.name.startswith("ES_"):
                continue
            body = re.sub(r'"(?:\\.|[^"\\])*"|#[^\n]*', "", path.read_text(encoding="utf-8-sig"))
            self.assertEqual(body.count("{"), body.count("}"), rel)
            self.assertNotIn("es_ai_lab_", body)
        for folder in ("ai_strategy", "on_actions", "scripted_effects", "scripted_triggers"):
            for candidate in (ROOT / "common" / folder).glob("ES_ai_*.txt"):
                self.assertIn(candidate.relative_to(ROOT).as_posix(), AI)

    def test_field_conversions_are_independent_of_the_xp_lock(self):
        self.assertRegex(script("defines/ES_defines.lua"), r"NAI\.UPGRADE_PERCENTAGE_OF_FORCES\s*=\s*0\s")
        self.assertNotIn("NAI.UPGRADE_PERCENTAGE_OF_FORCES", script("defines/aI_front.lua"))
        self.assertRegex(script("defines/ES_defines.lua"), r"NAI\.UPGRADES_DEFICIT_LIMIT_DAYS\s*=\s*-1\s")
        self.assertNotIn("NAI.UPGRADES_DEFICIT_LIMIT_DAYS", script("defines/aI_front.lua"))
        self.assertIn("DESIRE_USE_XP_TO_UPDATE_LAND_TEMPLATE = 0", script("defines/ES_defines.lua"))
        self.assertIn("unit_support_spa_design_cost_factor = 1024", block(script("ideas/es_generic.txt"), "ai_fix"))

    def test_reserve_is_capped_and_uses_the_normal_queue(self):
        init = script("on_actions/ES_training_ai.txt")
        strategy = block(script("ai_strategy/ES_training_ai.txt"), "es_ai_train_reserve")
        for tag, template in (("RUS", "Rezervnyy batalion"), ("UKR", "Rezervnyi batalion")):
            setup = block(init, tag)
            creation = block(setup, "division_template")
            self.assertIn("is_ai = yes", block(setup, "limit"))
            self.assertIn(f'NOT = {{ has_template = "{template}" }}', setup)
            self.assertIn(f'name = "{template}"', creation)
            self.assertIn("role = es_reserve", creation)
            self.assertIn(f'division_template = "{template}" division_cap = 4', setup)
            self.assertIn("set_country_flag = es_ai_can_train_reserve", setup)
            role = block(script(f"ai_templates/{tag}.txt"), f"es_reserve_role_{tag}")
            self.assertIn("base = 0", block(role, "upgrade_prio"))
            self.assertIn("role = es_reserve", role)
            target = block(role, f"es_reserve_{tag}")
            self.assertIn("can_upgrade_in_field = { always = no }", target)
            self.assertIn(f'has_template = "{template}"', target)
            for part in ("regiments", "support"):
                used = re.findall(r"(\w+)\s*=\s*\{\s*x\s*=", block(creation, part))
                expected = {k: int(v) for k, v in re.findall(r"(\w+)\s*=\s*(\d+)", block(target, part))}
                self.assertEqual({item: used.count(item) for item in set(used)}, expected)
        for restriction in ("es_ai_at_war = yes", "is_ai = yes", "has_country_flag = es_ai_can_train_reserve",
                            "has_manpower > 40000", "infantry_equipment > 10000", "support_equipment > 2000",
                            "es_ai_phase < 5", "role_ratio id = es_reserve value = 1"):
            self.assertIn(restriction, strategy)
        stop = block(strategy, "abort")
        self.assertNotIn("abort_when_not_enabled", strategy)
        self.assertIn("amount_manpower_in_deployment_queue < 1", block(stop, "AND"))
        self.assertIn("es_ai_phase > 4", block(stop, "AND"))
        self.assertIn("es_ai_phase > 5", stop)
        self.assertIn("has_manpower < 5000", stop)
        self.assertIn("is_ai = no", stop)
        for forbidden in ("create_unit", "load_oob", "change_division_template", "add_manpower"):
            self.assertNotIn(forbidden, init + strategy)

    def test_all_local_targets_exist(self):
        areas = set(re.findall(r"(?m)^\t(\w+)\s*=\s*\{", script("ai_areas/default.txt")))
        files = [ROOT / rel for rel in AI if rel.startswith("common/ai_strategy/ES_")]
        files.extend(ROOT / "common/ai_strategy" / f"{tag}.txt" for tag in ("UKR", "RUS", "WGN"))
        for path in files:
            text = re.sub("#.*", "", path.read_text(encoding="utf-8-sig"))
            self.assertEqual(text.count("{"), text.count("}"), path)
            self.assertFalse(set(re.findall(r"\barea\s*=\s*(\w+)", text)) - areas, path)
            for entry in re.findall(r"(?m)^(\w+)\s*=\s*\{", text):
                for strategy in re.findall(r"\bai_strategy\s*=\s*\{([^}]+)", block(text, entry)):
                    if "front_control" in strategy:
                        self.assertFalse("tag =" in strategy and "area =" in strategy, entry)
        g = geography()
        self.assertTrue(g["centre"] < g["city"])
        self.assertTrue(g["first"] <= g["donbas"])
        self.assertTrue(g["second"] <= g["donbas"])
        self.assertFalse(g["west"] & g["approach"])

    def test_border_decision_uses_one_shared_timer_and_cost(self):
        decisions = script("decisions/BZ_raid_decisions.txt")
        controller = script("scripted_effects/ES_ai_border.txt")
        classic = script("scripted_effects/ES_bz_breakthrough_scripted_effects.txt")
        self.assertIn("bz_begin_short_plan = yes", block(decisions, "bz_start_planning_breakthrough_short"))
        self.assertIn("bz_begin_short_plan = yes", block(controller, "es_ai_bz_commit"))
        shared = block(classic, "bz_begin_short_plan")
        self.assertEqual(shared.count("add_command_power = -30"), 1)
        self.assertIn("bz_start_preparing_breakthrough = yes", shared)
        self.assertIn("bz_plan_breakthrough_duration = 15", shared)
        self.assertNotIn("transfer_state", controller)
        self.assertNotIn("create_unit", controller)
        self.assertIn("es_ai_bz_validate = yes", block(controller, "es_ai_bz_finish"))
        self.assertIn("es_ai_bz_paid = 30", shared)
        self.assertIn("es_ai_bz_refund = yes", block(controller, "es_ai_bz_opportunity"))
        daily = block(controller, "es_ai_bz_tick")
        self.assertIn("has_country_flag = es_ai_bz_watch", daily)
        self.assertIn("es_ai_bz_contested = yes", daily)
        self.assertLess(daily.index("es_ai_bz_response_week = yes"), daily.index("es_ai_bz_opportunity = yes"))
        self.assertNotIn("es_ai_bz_tick = yes", block(controller, "es_ai_bz_response_week"))
        self.assertIn("es_ai_bz_temporary_ids", block(classic, "bz_remove_fraction_of_board_guards"))
        self.assertIn('division_template = "Border Guards"', block(controller, "es_ai_bz_remove_guard"))
        self.assertNotIn("is_debug", script("scripted_triggers/ES_ai_border.txt"))
        self.assertIn("UKR_bz_breakthrough_unlocked", script("scripted_triggers/ES_ai_border.txt"))

    def test_mixed_wgn_front_can_receive_an_assignment(self):
        s = block(script("ai_strategy/WGN.txt"), "WGN_donbass_front")
        self.assertIn("type = front_unit_request area = donbass value = 450", s)
        self.assertNotRegex(s, r"type = front_unit_request [^}]*value = -")
        self.assertRegex(s, r"type = force_concentration_target_weight [^}]*value = -90")
        self.assertIn("es_ai_wgn_stage > 0", s)

    def test_only_selected_wgn_missions_are_opted_in(self):
        text = script("decisions/WGN_conquest_missions_decisions.txt")
        self.assertEqual(text.count("es_ai_wgn_can_commit = yes"), 4)
        for place, stage, province in (("severodonetsk_and_rubezhnoe", 1, 18667), ("lisichansk", 1, 17648),
                                       ("bakhmut", 2, 6711), ("soledar", 2, 18294)):
            score = block(block(text, f"WGN_{place}_conquest_decision"), "ai_will_do")
            self.assertIn(f"es_ai_wgn_stage = {stage} }}", score)
            self.assertIn(f"controls_province = {province} }}", score)
            self.assertIn("num_divisions_in_states", score)

    def test_reserve_checks_have_no_production_side_effects(self):
        probe = reserve_checks()
        self.assertEqual(probe.count("es_ai_reserve_amount = yes"), 8)
        self.assertNotIn("add_equipment_to_stockpile", probe)
        source = script("scripted_effects/ES_ai_industry.txt")
        self.assertNotIn("difficulty", source)
        self.assertIn("es_ai_reserve_cooldown value = 1 days = 28", source)
        for effect in ("infantry", "uniform", "protection", "support"):
            grant = block(source, "es_ai_release_" + effect)
            self.assertIn("num_target_equipment_in_armies@", grant)
            self.assertIn("num_equipment_in_armies@", grant)
            self.assertIn("num_equipment@", grant)
            self.assertEqual(grant.count("add_equipment_to_stockpile"), 2)
            self.assertEqual(grant.count("subtract_from_variable"), 2)

    def test_weekly_observer_only_records_the_unmodified_game(self):
        files = make_fixture("weekly")
        self.assertEqual(list(files), ["common/on_actions/zz_es_test.txt"])
        trace = next(iter(files.values()))
        self.assertEqual(trace.count("ES-TEST weekly"), 2)
        self.assertEqual(trace.count("es_ai_bz_ready = yes"), 2)
        for key in ("set_variable", "set_country_flag", "date >", "add_command_power", "add_manpower",
                    "set_state_controller", "add_to_array", "random_list"):
            self.assertNotIn(key, trace)

    def test_test_overrides_do_not_leak(self):
        prod = script("scripted_triggers/ES_ai_border.txt")
        for mode in ("border", "cancel", "free"):
            fixture = make_fixture(mode)
            shifted = fixture["common/scripted_triggers/ES_ai_border.txt"]
            self.assertIn("date > 2022.1.1", shifted)
            self.assertNotEqual(prod, shifted)
        self.assertNotIn("date > 2022.1.1", prod)
        self.assertNotIn("es_ai_lab_", prod)
        trial = make_fixture("training", "RUS")
        self.assertEqual(list(trial), ["common/on_actions/zz_es_test.txt"])
        self.assertEqual(next(iter(trial.values())).count("add_manpower = 100000"), 1)
        self.assertNotIn("es_ai_lab_training", script("on_actions/ES_training_ai.txt"))
        wgn = make_fixture("wgn")["common/on_actions/zz_es_test.txt"]
        self.assertEqual(wgn.count("ES-TEST PASS wgn"), 5)
        self.assertIn("UKR = { set_province_controller = 18294 }", wgn)
        self.assertNotIn("set_state_controller_to", script("scripted_effects/ES_ai_wgn.txt"))
        self.assertNotIn("set_province_controller", script("scripted_effects/ES_ai_wgn.txt"))

    def test_saved_line_counts(self):
        line = ("\n\t\t\tmilitary_lines={\n\t\t\t\tactive_factories=3\n\t\t\t\trequested_factories=10"
                "\n\t\t\t\tresources={\n\t\t\t\t\t{\n\t\t\t\t\t\tresource=electronic"
                "\n\t\t\t\t\t\tamount=1\n\t\t\t\t\t\tneed=2\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}")
        raw = ("\n\t\tproduction={" + line + line.replace("electronic", "steel") +
               line.replace("military_lines", "naval_lines") + "\n\t\t}").encode()
        self.assertEqual(factory_use(raw), dict(mil_active=6, el_factories=3, el_used=1, el_missing=2))

    def test_unit_identity_includes_generation(self):
        division = ("\n\t\t\tdivision={\n\t\t\t\tid={ id=12 type=51 }\n\t\t\t\tlocation=125"
                    "\n\t\t\t\tdivision_template_id={ id=16 type=52 }\n\t\t\t\torganisation=10\n\t\t\t}")
        raw = ("\n\t\tunits={" + division + division.replace("type=51", "type=151") + "\n\t\t}").encode()
        self.assertEqual(set(data(raw)), {(12, 51), (12, 151)})

    def test_training_queue_is_not_a_division_change(self):
        raw = (b'\n\t\tdeployment={\n\t\t\tmilitary_deployment_conveyor={\n\t\t\t\tname="A"'
               b'\n\t\t\t\tmilitary_deployment_line={\n\t\t\t\t}\n\t\t\t\tmilitary_deployment_line={'
               b'\n\t\t\t\t}\n\t\t\t}\n\t\t}')
        self.assertEqual(training(raw), dict(queues=1, training_lines=2, training_names="A"))
        self.assertFalse(data(raw))

    def test_reserve_progress_excludes_other_templates_and_max_training(self):
        def queue(kind, progress):
            return ("\n\t\t\tmilitary_deployment_conveyor={"
                    f"\n\t\t\t\tdivision_template_id={{ id=2 type={kind} }}"
                    "\n\t\t\t\tmilitary_deployment_line={\n\t\t\t\t\tid={ id=19 type=63 }"
                    f"\n\t\t\t\t\t\tmax_training=1\n\t\t\t\t\t\ttraining={progress}"
                    "\n\t\t\t\t}\n\t\t\t}")
        raw = ("\n\t\tdeployment={" + queue(52, 0.35) + queue(51, 0.95) + "\n\t\t}").encode()
        self.assertEqual(reserve_training(raw, b"{ id=2 type=52 }"),
                         dict(reserve_lines=1, reserve_queue_ids="19/63", reserve_max_progress=0.35))
        self.assertEqual(reserve_training(raw, b"")["reserve_lines"], 0)

    def test_template_layout_ignores_labels_and_obsolete_status(self):
        raw = (b'\ndivision_templates={\n\tdivision_template={\n\t\tid={ id=77 type=52 }'
               b'\n\t\tname="A"\n\t\tregiments={\n\t\t\tinfantry={ x=0 y=0 }\n\t\t}\n\t}\n}')
        self.assertEqual(template_layouts(raw), template_layouts(raw.replace(b'name="A"', b'name="B"\n\t\tobsolete=yes')))
        self.assertNotEqual(template_layouts(raw), template_layouts(raw.replace(b"y=0", b"y=1")))

    def test_missing_day_is_not_an_observed_zero(self):
        self.assertIsNone(pct(0, 0))
        self.assertEqual(pct(0, 3), 0)
        with self.assertRaises(ValueError):
            dated([dict(day="2022-09-01"), dict(day="2022-09-03")])

    def test_raw_timeline_requires_matching_final_receipt(self):
        with TemporaryDirectory() as tmp, patch("campaign.frame", return_value={"sha256": "one"}), \
                patch("campaign.payload", return_value=(b"", "2022.1.2.2", "one")):
            folder = Path(tmp)
            (folder / "saves").mkdir()
            (folder / "saves/2022.1.2.2.hoi4").touch()
            receipt = folder / "receipt.json"
            receipt.write_text('{"status":"captured","snapshot_sha256":"two"}')
            with self.assertRaises(ValueError):
                raw_timeline(folder, False)
            receipt.write_text('{"status":"captured","snapshot_sha256":"one"}')
            self.assertEqual(len(raw_timeline(folder, False)[1]), 1)
