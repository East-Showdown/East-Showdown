"""Regression checks for shared calendar dates and historical formations."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import re
import unittest

from experiments.scenario_decisions import blocks, clean


ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return clean((ROOT / path).read_text(encoding="utf-8-sig"))


def children(text):
    return {name: body for name, _, _, body in blocks(text)}


def parse_date(value):
    return date(*map(int, value.split(".")))


def calendar_rows():
    root = children(read("common/on_actions/ES_calendar_on_actions.txt"))
    daily = children(root["on_actions"])["on_daily"]
    effect = children(daily)["effect"]
    return [body for key, _, _, body in blocks(effect) if key == "if"]


def unit_ids(filename):
    text = read(f"history/units/{filename}.txt")
    return Counter(map(int, re.findall(r"(?m)^\s*id\s*=\s*(\d{6,10})\s*$", text)))


class TimelineTests(unittest.TestCase):
    def test_calendar_has_one_day_and_one_persistent_flag_per_row(self):
        flags = []
        event_ids = set()
        for row in calendar_rows():
            limit = children(row)["limit"]
            day = parse_date(re.search(r"NOT\s*=\s*\{\s*date < ([\d.]+)", limit)[1])
            end = parse_date(re.search(r"(?m)^\s*date < ([\d.]+)", limit)[1])
            start_limit = parse_date(re.search(r"has_start_date < ([\d.]+)", limit)[1])
            self.assertEqual(end, day + timedelta(days=1))
            self.assertEqual(start_limit, end)
            guard = re.search(r"NOT\s*=\s*\{\s*has_global_flag = (\w+)\s*\}", limit)[1]
            self.assertEqual(re.findall(r"set_global_flag = (\w+)", row), [guard])
            self.assertRegex(row, r"(?:country|news|unit_leader)_event\s*=\s*\{\s*id\s*=")
            event_ids.update(re.findall(r"(?:country|news|unit_leader)_event\s*=\s*\{\s*id\s*=\s*([\w.]+)", row))
            flags.append(guard)
        self.assertEqual(len(flags), len(set(flags)))
        defined = set()
        for path in (ROOT / "events").glob("*.txt"):
            defined.update(re.findall(r"(?m)^\s*id\s*=\s*([\w.]+)\s*$", clean(path.read_text(encoding="utf-8-sig"))))
        self.assertFalse(event_ids - defined)

    def test_audited_historical_events_use_their_calendar_dates(self):
        expected = {
            "ukr.71": date(2022, 4, 21),
            "DPR.9": date(2022, 8, 3),
            "rus.96": date(2023, 7, 21),
            "ukr_volunteer.2": date(2024, 8, 7),
            "gpt.2": date(2024, 9, 12),
            "holy_news.4": date(2025, 5, 2),
            "kaz.1": date(2022, 1, 4),
            "news.105": date(2022, 1, 5),
            "news.106": date(2022, 1, 6),
            "rus.221": date(2022, 1, 16),
            "re_event_u.2": date(2022, 2, 25),
            "re_event_r.5": date(2022, 11, 18),
            "news.1023": date(2026, 2, 1),
            "pol.11": date(2023, 9, 15),
            "news.208": date(2024, 7, 13),
            "ukr.799": date(2022, 1, 13),
            "rus.222": date(2022, 1, 18),
            "news.347": date(2022, 1, 21),
            "ukr_hidden.1": date(2022, 1, 30),
            "rus.214": date(2022, 2, 7),
            "rus.223": date(2022, 2, 9),
            "ukr_hidden.2": date(2022, 2, 10),
            "ukr_hidden.3": date(2022, 2, 13),
            "news.372": date(2022, 2, 15),
            "ukr.70": date(2022, 3, 2),
            "rus.33": date(2022, 3, 18),
            "rus.2": date(2022, 4, 6),
            "ukr.96": date(2023, 9, 7),
            "news.190": date(2023, 9, 28),
            "news.209": date(2023, 3, 1),
            "news.207": date(2024, 11, 6),
            "ukr_advisors_events.9": date(2026, 1, 5),
            "che.28": date(2022, 1, 21),
            "DPR.2": date(2022, 3, 5),
            "word.16": date(2022, 4, 1),
            "news.362": date(2022, 5, 9),
            "word.17": date(2022, 8, 9),
            "rus.36": date(2022, 9, 26),
            "ukr.97": date(2022, 10, 23),
            "WGN.23": date(2022, 11, 13),
            "rus.34": date(2023, 4, 2),
            "rus.35": date(2023, 4, 2),
            "news.197": date(2023, 4, 4),
            "WGN.28": date(2023, 4, 23),
            "rus.249": date(2023, 5, 21),
            "WGN.54": date(2023, 6, 2),
            "news.323": date(2023, 10, 3),
            "rus.291": date(2024, 2, 16),
            "news.198": date(2024, 3, 7),
            "ukr_news.1": date(2024, 7, 8),
            "ukr.107": date(2024, 7, 19),
            "ukr_news.2": date(2025, 2, 12),
            "ukr.104": date(2025, 3, 14),
            "ukr.105": date(2025, 5, 1),
        }
        found = {}
        event_call = r"(?:country|news)_event\s*=\s*\{\s*id\s*=\s*([\w.]+)"
        for row in calendar_rows():
            day = parse_date(re.search(r"NOT\s*=\s*\{\s*date < ([\d.]+)", row)[1])
            for event_id in re.findall(event_call, row):
                if event_id in expected:
                    self.assertNotIn(event_id, found)
                    found[event_id] = day
        self.assertEqual(found, expected)

        for path in (
            "events/RUS.txt", "events/WGN.txt", "events/SMO.txt", "events/UKR.txt",
            "common/on_actions/ES_caucasus_on_actions.txt", "common/on_actions/es_on_actions.txt",
            "common/national_focus/RUS_before_start_SMO.txt", "events/DPR.txt", "events/NewsEvents.txt",
            "events/BOR.txt", "events/KAZ.txt", "events/RandomEvent.txt",
        ):
            calls = re.findall(r"(?m)^[ \t]+[^\n]*?" + event_call, read(path))
            self.assertFalse(set(expected).intersection(calls), path)
        self.assertFalse((ROOT / "common/on_actions/ES_news_word_on_actions.txt").exists())

    def test_nuzhin_effect_is_deferred_if_balance_is_not_initialized(self):
        wgn = read("events/WGN.txt")
        rus = read("events/RUS.txt")
        event = next(body for name, _, _, body in blocks(wgn)
                     if name == "country_event" and re.search(r"\bid\s*=\s*WGN\.23\b", body))
        self.assertIn("has_power_balance = { id = WGN_power_balance }", event)
        self.assertIn("has_power_balance = { id = RUS_power_balance }", event)
        self.assertEqual(event.count("set_country_flag = es_nuzhin_bop_pending"), 2)
        init = next(body for name, _, _, body in blocks(rus)
                    if name == "country_event" and re.search(r"\bid\s*=\s*rus\.171\b", body))
        self.assertEqual(init.count("has_country_flag = es_nuzhin_bop_pending"), 2)
        self.assertEqual(init.count("clr_country_flag = es_nuzhin_bop_pending"), 2)
        self.assertIn("add_power_balance_value = { id = WGN_power_balance value = -0.1 }", init)
        self.assertIn("add_power_balance_value = { id = RUS_power_balance value = -0.1 }", init)
        self.assertNotIn("RUS_WGN_event_23_def_started", rus + read("common/on_actions/es_on_actions.txt"))

    def test_earlier_history_preserves_oligarch_and_ldpr_succession(self):
        ukr = children(read("history/countries/UKR - Ukraine.txt"))["2022.04.01"]
        self.assertIn("set_global_flag = UKR_viktor_medvedchuk_gb_NL", ukr)
        self.assertIn("remove_country_leader_role = { ideology = oligarchy }", ukr)
        rus = children(read("history/countries/RUS - Russia.txt"))["2022.04.01"]
        self.assertIn("retire_character = vladimir_zhirinovsky", rus)
        self.assertIn("leonid_slutsky = { promote_character = yes }", rus)

    def test_polish_election_countdown_starts_with_the_campaign(self):
        event = next(body for name, _, _, body in blocks(read("events/POL.txt"))
                     if name == "country_event" and re.search(r"\bid\s*=\s*pol\.11\b", body))
        self.assertIn("activate_mission = POL_elections", children(event)["immediate"])
        self.assertIn("days_mission_timeout = 30", read("common/decisions/POL_decisions.txt"))

    def test_congress_chain_retains_correct_vote_date(self):
        news = read("events/NewsEvents.txt")
        self.assertNotIn("id = news.323 days = 510", news)
        self.assertIn("id = news.332 days = 24", news)
        self.assertIn("id = news.333 days = 4", news)

    def test_late_bookmarks_restore_the_zhoga_succession(self):
        snapshot = children(read("history/countries/DPR - Donetzk.txt"))["2022.04.01"]
        self.assertIn("retire_character = vladimir_joga", snapshot)
        self.assertIn("character = artem_joga", children(snapshot)["add_field_marshal_role"])

    def test_later_bookmarks_restore_the_chechen_arrest_modifier(self):
        history = read("history/countries/CHE - Chechnya.txt")
        snapshot = children(history)["2022.1.31"]
        self.assertIn("CHE_adat_political_power_cost = 0.5", snapshot)
        self.assertIn("add_dynamic_modifier = { modifier = CHE_adat }", snapshot)

    def test_late_campaign_keeps_all_future_historical_chains(self):
        events = Counter()
        for row in calendar_rows():
            limit = children(row)["limit"]
            day = parse_date(re.search(r"NOT\s*=\s*\{\s*date < ([\d.]+)", limit)[1])
            if day >= date(2023, 6, 1):
                events.update(re.findall(r"(?:country|news|unit_leader)_event\s*=\s*\{\s*id\s*=\s*([\w.]+)", row))
        for event in (
            "rus.268", "rus.291", "rus.96", "rus_unit_leader_event.7", "news.307",
            "ukr_election.1", "ukr_advisors_events.4", "ukr_advisors_events.12",
            "news.208", "holy_news.1", "holy_news.4", "abk.1", "pol.11",
            "ukr_volunteer.2",
            *(f"ukr_nabu_skandal.{i}" for i in range(1, 12)),
        ):
            self.assertEqual(events[event], 1, event)
        self.assertGreaterEqual(events["rus_holidays.1"], 12)

    def test_legacy_startup_scripts_do_not_queue_calendar_events(self):
        event_call = r"\b(?:country|news|unit_leader)_event\s*=\s*\{\s*id\s*=\s*([\w.]+)"
        scheduled = {event for row in calendar_rows() for event in re.findall(event_call, row)}
        for path in (
            "common/on_actions/es_on_actions.txt",
            "common/on_actions/ES_scenarios_on_actions.txt",
            "common/on_actions/POL_farmers_on_actions.txt",
            "common/on_actions/POL_parlament_elections.txt",
            "common/scripted_effects/UKR_scenario_effects.txt",
        ):
            self.assertFalse(scheduled.intersection(re.findall(event_call, read(path))), path)

    def test_historical_battalions_are_in_the_corresponding_bookmarks(self):
        expected = {
            "UKR_2022_04_15": {11010003, 15800602, 15800903},
            "UKR_2022_09_05": {15800602, 15800903},
            "UKR_2023_06_01_land": {
                *range(11000302, 11000311), 11000320, 11002107,
                15501004, 15501010, 15501065, 15501015, 15501054, 15501031, 15501066,
                15800602, 15800903,
            },
            "RUS_2022_09_05": {27802401, 27807302, 27806501, 27806701},
            "RUS_2023_06_01_land": {27802401, 27807302, 24007202, 24007203},
            "POL_2022_09_06": set(range(88900087, 88900093)),
            "POL_2023_06_01": set(range(88900087, 88900093)),
            "LPR_2022_04_15": {36988001, 36988002, 36988101, 36988102, 36988201},
            "LPR_2022_09_05": {36988001, 36988002, 36988101, 36988102, 36988201},
        }
        for oob, required in expected.items():
            with self.subTest(oob=oob):
                ids = unit_ids(oob)
                self.assertEqual({i for i in required if ids[i] == 1}, required)

    def test_ukrainian_preformed_decisions_have_explicit_history_flags(self):
        decisions = read("common/decisions/UKR_decisions.txt")
        history = read("history/countries/UKR - Ukraine.txt")
        flags = set(re.findall(r"has_country_flag\s*=\s*(es_ukr_preformed_\w+)", decisions))
        restored = set(re.findall(r"set_country_flag\s*=\s*(es_ukr_preformed_\w+)", history))
        self.assertEqual(flags, restored)
        self.assertIn("UKR_andriy_biletsky_available", history)
        self.assertIn("UKR_denys_prokopenko_available", history)

    def test_spiderweb_countdown_uses_the_same_absolute_target(self):
        starts = [date(2022, 1, 1), date(2022, 4, 15), date(2022, 9, 6), date(2023, 6, 1)]
        values = re.findall(r"UKR_spiderweb_calendar_days_remaining\s*=\s*(\d+)", read("history/countries/UKR - Ukraine.txt"))
        self.assertEqual([start + timedelta(days=int(days)) for start, days in zip(starts, values)], [date(2025, 6, 2)] * 4)
        self.assertIn("days_mission_timeout = UKR_spiderweb_calendar_days_remaining", read("common/decisions/UKR_spiderweb_decisions.txt"))

    def test_polish_nato_reinforcement_files_create_promised_strength(self):
        for suffix, count in (("", 10), ("2", 5), ("3", 15)):
            source = read(f"history/units/POL_NTO_help{suffix}.txt")
            self.assertIn("ensure_unit_template_NTO_NATO_POL_battalion = yes", source)
            self.assertRegex(source, rf"\bcount\s*=\s*{count}\b")
            self.assertIn("prioritize_location = 18164", source)

    def test_dpr_preformed_decision_reward_is_not_awarded_twice(self):
        startup = read("common/on_actions/DPR_on_actions.txt")
        decisions = read("common/decisions/DPR_decisions.txt")
        scenario = read("common/on_actions/ES_scenarios_on_actions.txt")
        self.assertIn("set_country_flag = DPR_lessons_of_war_completed", startup)
        self.assertIn("NOT = { has_country_flag = DPR_lessons_of_war_completed }", decisions)
        self.assertIn("set_country_flag = DPR_lessons_of_war_completed", decisions)
        self.assertNotIn("activate_decision = DPR_lessons_of_war_decision", scenario)

    def test_african_snapshot_is_preserved_by_the_weekly_allocator(self):
        africa = children(read("common/scripted_effects/ES_map_africa_scripted_effects.txt"))
        snapshot = africa["init_map_africa_scenario"]
        self.assertIn("has_start_date > 2022.09.05", snapshot)
        self.assertNotIn("has_start_date < 2022.09.07", snapshot)
        self.assertIn("es_wgn_mali_deployment_state = yes", snapshot)
        allocation = africa["map_africa_tick_ai_country_regions_manpower_pools"]
        self.assertEqual(allocation.count("map_africa_enabled_region_indexes^pointer = 1"), 2)
        startup = read("common/on_actions/ES_map_africa_on_actions.txt")
        self.assertLess(startup.index("init_map_africa_scenario = yes"), startup.index("map_africa_calculate_RUS_all_regions_recommended_base_pool_value = yes"))

    def test_kakhovka_is_not_destroyed_at_the_june_bookmark(self):
        startup = read("common/on_actions/ES_init_bridges_on_action.txt")
        scenario = read("common/on_actions/ES_scenarios_on_actions.txt")
        self.assertNotRegex(startup + scenario, r"global\.dnipro_obj_(?:current_hp|is_destroyed)\^21\s*=\s*(?:0|1)\s*\}")
        breach = read("common/scripted_effects/ES_kakhovka_drain.txt")
        self.assertIn("NOT = { date < 2023.6.6 }", breach)
        self.assertIn("energy_hydro_power_plant_operating_units_arr^0 = 0", breach)
        self.assertIn("energy_hydro_power_plant_destoyed_units_arr^0 = 6", breach)


if __name__ == "__main__":
    unittest.main()
