"""Regression checks for shared calendar dates and historical formations."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import re
import unittest

TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\r\n]*|[{}]')
HEADER = re.compile(r"([A-Za-z0-9_.'@:-]+)\s*=\s*$")


def clean(body):
    return TOKEN.sub(lambda m: " " * len(m[0]) if m[0][0] == "#" else m[0], body)


def blocks(text):
    """Yield immediate children including offsets. Quotes and comments can contain braces."""
    depth = 0
    for match in TOKEN.finditer(text):
        if match[0] == "{":
            if not depth:
                lhs = HEADER.search(text[max(0, match.start() - 180):match.start()])
                start, name = match.start(), (lhs[1] if lhs else "")
            depth += 1
        elif match[0] == "}":
            depth -= 1
            if depth == 0 and name:
                yield name, start, match.start(), text[start+1:match.start()]
            if depth < 0:
                raise ValueError("Unexpected closing brace")
    if depth:
        raise ValueError("Incomplete decision block")


ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return clean((ROOT / path).read_text(encoding="utf-8-sig"))


def children(text):
    return {name: body for name, _, _, body in blocks(text)}


def parse_date(value):
    return date(*map(int, value.split(".")))


def event_body(path, event_id):
    for _, _, _, body in blocks(read(path)):
        if re.match(r"\s*id\s*=\s*" + re.escape(event_id) + r"\b", body):
            return body
    raise AssertionError(f"Missing {event_id} in {path}")


def event_calls(text):
    pattern = r'\b(?:country|news|unit_leader)_event\s*=\s*(?:\{[^{}]*?\bid\s*=\s*)?"?([\w]+\.\d+)\b'
    return re.findall(pattern, text)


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
        calls = set()
        previous_day = date.min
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
            calls.update(re.findall(r"(\w+_event)\s*=\s*\{\s*id\s*=\s*([\w.]+)", row))
            self.assertGreaterEqual(day, previous_day)
            previous_day = day
            flags.append(guard)
        self.assertEqual(len(flags), len(set(flags)))
        defined = Counter()
        for path in (ROOT / "events").glob("*.txt"):
            for kind, _, _, body in blocks(read(path)):
                match = re.search(r"\bid\s*=\s*([\w.]+)", body)
                if match:
                    defined[kind, match[1]] += 1
        for call in calls:
            self.assertEqual(defined[call], 1, call)

    def test_audited_historical_events_use_their_calendar_dates(self):
        expected = {
            "kaz.1": date(2022, 1, 4),
            "news.105": date(2022, 1, 5),
            "news.106": date(2022, 1, 6),
            "ukr_petliura_content.4": date(2022, 1, 6),
            "WGN.52": date(2022, 1, 11),
            "ukr.799": date(2022, 1, 13),
            "rus.221": date(2022, 1, 16),
            "ukr_petliura_content.5": date(2022, 1, 17),
            "rus.222": date(2022, 1, 18),
            "WGN.51": date(2022, 1, 19),
            "kaz.3": date(2022, 1, 19),
            "che.28": date(2022, 1, 21),
            "news.347": date(2022, 1, 21),
            "ukr_hidden.1": date(2022, 1, 30),
            "rus.214": date(2022, 2, 7),
            "ukr_rus_branch.1": date(2022, 2, 8),
            "rus.223": date(2022, 2, 9),
            "ukr_hidden.2": date(2022, 2, 10),
            "rus.224": date(2022, 2, 11),
            "ukr_hidden.3": date(2022, 2, 13),
            "news.372": date(2022, 2, 15),
            "news.196": date(2022, 2, 19),
            "re_event_u.2": date(2022, 2, 25),
            "ukr.70": date(2022, 3, 2),
            "DPR.2": date(2022, 3, 5),
            "re_event_u.14": date(2022, 3, 16),
            "rus.33": date(2022, 3, 18),
            "re_event_r.1": date(2022, 3, 27),
            "word.16": date(2022, 4, 1),
            "rus.2": date(2022, 4, 6),
            "re_event_u.3": date(2022, 4, 8),
            "ukr.60": date(2022, 4, 12),
            "ukr.71": date(2022, 4, 21),
            "news.362": date(2022, 5, 9),
            "rus_unit_leader_event.6": date(2022, 6, 16),
            "DPR.9": date(2022, 8, 3),
            "word.17": date(2022, 8, 9),
            "news.785": date(2022, 9, 14),
            "news.300": date(2022, 9, 22),
            "WGN.33": date(2022, 9, 26),
            "rus.36": date(2022, 9, 26),
            "LPR.5": date(2022, 10, 19),
            "ukr.97": date(2022, 10, 23),
            "rus.247": date(2022, 10, 24),
            "WGN.23": date(2022, 11, 13),
            "re_event_r.5": date(2022, 11, 18),
            "blr.19": date(2022, 11, 26),
            "blr.20": date(2022, 12, 13),
            "rus.238": date(2022, 12, 27),
            "es_ukr_recon_expansion.1": date(2023, 1, 1),
            "rus.231": date(2023, 1, 5),
            "ukr.781": date(2023, 1, 17),
            "WGN.24": date(2023, 2, 6),
            "rus_hidden.11": date(2023, 2, 16),
            "news.209": date(2023, 3, 1),
            "rus.34": date(2023, 4, 2),
            "rus.35": date(2023, 4, 2),
            "news.197": date(2023, 4, 4),
            "WGN.28": date(2023, 4, 23),
            "rus.249": date(2023, 5, 21),
            "WGN.13": date(2023, 5, 23),
            "WGN.20": date(2023, 5, 25),
            "WGN.12": date(2023, 6, 2),
            "WGN.54": date(2023, 6, 2),
            "es_grain_deal.1": date(2023, 7, 17),
            "rus.96": date(2023, 7, 21),
            "WGN.21": date(2023, 8, 26),
            "ukr.96": date(2023, 9, 7),
            "pol.11": date(2023, 9, 15),
            "news.190": date(2023, 9, 28),
            "news.323": date(2023, 9, 30),
            "news.324": date(2023, 12, 6),
            "pol.15": date(2023, 12, 13),
            "news.326": date(2023, 12, 14),
            "news.325": date(2024, 1, 10),
            "news.327": date(2024, 1, 22),
            "news.328": date(2024, 1, 27),
            "news.329": date(2024, 2, 7),
            "news.330": date(2024, 2, 12),
            "rus.291": date(2024, 2, 16),
            "news.786": date(2024, 3, 1),
            "news.198": date(2024, 3, 7),
            "news.331": date(2024, 3, 12),
            "news.332": date(2024, 4, 16),
            "news.333": date(2024, 4, 20),
            "blr.21": date(2024, 6, 27),
            "ukr_news.1": date(2024, 7, 8),
            "news.208": date(2024, 7, 13),
            "ukr.107": date(2024, 7, 19),
            "ukr_volunteer.2": date(2024, 8, 7),
            "gpt.2": date(2024, 9, 12),
            "news.207": date(2024, 11, 6),
            "ukr_news.2": date(2025, 2, 12),
            "ukr.104": date(2025, 3, 14),
            "holy_news.2": date(2025, 4, 28),
            "ukr.105": date(2025, 5, 1),
            "holy_news.4": date(2025, 5, 2),
            "holy_news.3": date(2025, 5, 8),
            "es_ukr_153.1": date(2025, 6, 1),
            "ukr_spiderweb_operation.1": date(2025, 6, 1),
            "rus.950": date(2025, 10, 3),
            "ukr_advisors_events.11": date(2026, 1, 2),
            "ukr_advisors_events.9": date(2026, 1, 5),
            "ukr_advisors_events.21": date(2026, 1, 14),
            "news.1023": date(2026, 2, 1),
        }
        found = {}
        for row in calendar_rows():
            day = parse_date(re.search(r"NOT\s*=\s*\{\s*date < ([\d.]+)", row)[1])
            for event_id in event_calls(row):
                if event_id in expected:
                    self.assertNotIn(event_id, found)
                    found[event_id] = day
        self.assertEqual(found, expected)

        # Exclude declarations, including when another event calls the same ID inside its body.
        for folder in ("events", "common/on_actions", "common/national_focus",
                       "common/scripted_effects", "common/decisions", "history/countries"):
            for path in (ROOT / folder).glob("*.txt"):
                if path.name in ("ES_calendar_on_actions.txt", "Debug_decisions.txt"):
                    continue
                source = read(path)
                if folder == "events":
                    source = "\n".join(body for _, _, _, body in blocks(source))
                self.assertFalse(set(expected).intersection(event_calls(source)), path)

    def test_calendar_and_its_followups_have_valid_delivery_and_localization(self):
        # Walk nested calls as well. A valid dispatch does not guarantee that the
        # follow-up actually exists or can reach more than the sender.
        graph = {}
        for path in (ROOT / "events").glob("*.txt"):
            for kind, _, _, body in blocks(read(path)):
                match = re.match(r'\s*id\s*=\s*"?([\w.]+)', body)
                if match:
                    graph[match[1]] = (kind, body)

        queue = [key for row in calendar_rows() for key in event_calls(row)]
        queue.extend(("bridges_destroyed_news.21", "news.193", "news.194", "news.195",
                      "news.319", "news.320", "news.321", "news.322"))
        seen, required, advisors = set(), set(), set()
        while queue:
            key = queue.pop()
            if key in seen:
                continue
            seen.add(key)
            self.assertIn(key, graph)
            kind, body = graph[key]
            queue.extend(event_calls(body))
            advisors.update(re.findall(r'\b(?:de)?activate_advisor\s*=\s*(\w+)', body))
            if kind == "news_event" and re.search(r"\bmajor\s*=\s*yes", body):
                self.assertNotRegex(body, r"\bfire_only_once\s*=\s*yes", key)
            if not re.search(r"\bhidden\s*=\s*yes", body):
                required.update(re.findall(r'\b(?:name|title|desc|text)\s*=\s*"?(\w+\.\d+\.[\w.]+)', body))

        declared = set()
        for path in (ROOT / "common/characters").glob("*.txt"):
            declared.update(re.findall(r"\bidea_token\s*=\s*(\w+)", read(path)))
        self.assertFalse(advisors - declared, advisors - declared)

        for lang in ("russian", "english"):
            values = {}
            for path in (ROOT / "localisation" / lang).rglob("*.yml"):
                text = path.read_text(encoding="utf-8-sig")
                values.update(re.findall(r'(?m)^[ \t]*([\w.]+):[ \t]*\d*[ \t]*"([^\n]*)"', text))
            for key in sorted(required):
                value = values.get(key, "").strip()
                self.assertTrue(value, (lang, key))
                if key.endswith((".t", ".d", ".desc")):
                    self.assertNotIn(value.casefold(), {"wip", "ок", "ok", "sample text", "типа текст"}, (lang, key))

    def test_independent_dates_also_match_their_event_guards(self):
        triggers = {}
        for path in (ROOT / "events").glob("*.txt"):
            for _, _, _, body in blocks(read(path)):
                match = re.match(r'\s*id\s*=\s*"?([\w.]+)', body)
                if match:
                    triggers[match[1]] = children(body).get("trigger", "")
        for row in calendar_rows():
            day = parse_date(re.search(r"NOT\s*=\s*\{\s*date < ([\d.]+)", row)[1])
            for key in event_calls(row):
                for lower in re.findall(r"NOT\s*=\s*\{\s*date < ([\d.]+)", triggers[key]):
                    self.assertLessEqual(parse_date(lower), day, key)
                for upper in re.findall(r"(?m)^\s*(?:has_start_)?date < ([\d.]+)", triggers[key]):
                    self.assertGreater(parse_date(upper), day, key)

    def test_election_returns_and_cabinet_do_not_wait_for_the_focus_queue(self):
        reports = {event: row for row in calendar_rows() for event in event_calls(row)}
        for key, day in (("rus.142", "2024.3.1"), ("rus.141", "2024.3.18"),
                         ("news.373", "2024.3.21"), ("rus.271", "2024.5.14")):
            self.assertIn(f"NOT = {{ date < {day} }}", reports[key], key)
        self.assertIn("es_rus_historical_election = yes", reports["rus.142"])
        self.assertIn("has_global_flag = es_calendar_rus_141", reports["news.373"])
        self.assertIn("sergei_shoigy = { is_hired_as_advisor = yes }", reports["rus.271"])
        self.assertIn("NOT = { has_country_flag = RUS_wagner_peaceful_win }", reports["rus.271"])
        focus = read("common/national_focus/RUS_before_start_SMO.txt")
        for key in ("rus_142", "rus_141", "rus_271"):
            self.assertIn("NOT = { has_global_flag = es_calendar_" + key + " }", focus)
        effects = children(read("common/scripted_effects/00_scripted_effects.txt"))
        for path in ("conservatism", "militarisation"):
            effect = effects[f"RUS_apply_election_{path}"]
            self.assertIn(f"complete_national_focus = RUS_Election_{path}", effect)
            self.assertIn(f"clr_country_flag = es_election_{path}_selected", effect)
        selection = event_body("events/RUS.txt", "rus.276")
        self.assertIn("id = news.350 hours = 6", selection)
        self.assertIn("id = news.350 days = 1", selection)

    def test_later_focus_rewards_require_the_character_or_modifier_to_exist(self):
        source = read("common/national_focus/RUS_before_start_SMO.txt")
        heroes = next(body for kind, _, _, body in blocks(children(source)["focus_tree"])
                      if kind == "focus" and re.match(r"\s*id = RUS_Heroes_Z\b", body))
        self.assertIn("NOT = { has_global_flag = WGN_death_prigozhin_utkin_global }", heroes)
        self.assertIn("evgeniy_prigozhin = { is_country_leader = yes }", heroes)
        self.assertIn("has_dynamic_modifier = { modifier = RUS_crime_surge_modifier }",
                      event_body("events/RUS.txt", "rus.230"))

    def test_nordic_accessions_do_not_depend_on_historical_ai_focus_speed(self):
        rule = children(read("common/scripted_triggers/00_scripted_triggers.txt"))["es_nto_can_report_nordic_accession"]
        self.assertIn("has_completed_focus = nto_start_membership_process", rule)
        fallback = children(children(rule)["OR"])["AND"]
        self.assertIn("is_ai = yes", fallback)
        self.assertIn("is_historical_focus_on = yes", fallback)
        self.assertIn("has_completed_focus = nto_Russian_Ukrainian_War", fallback)
        for key in ("news.197", "news.198"):
            row = next(row for row in calendar_rows() if key in event_calls(row))
            event = event_body("events/NewsEvents.txt", key)
            for text in (row, event):
                self.assertIn("NTO = { es_nto_can_report_nordic_accession = yes }", text)

    def test_belarusian_foreign_ministry_cannot_fill_the_vacancy_early(self):
        characters = children(children(read("common/characters/BLR.txt"))["characters"])
        for key, day in (("BLR_sergey_aleynik", "2022.12.13"), ("BLR_maxim_rizhenkov", "2024.6.27")):
            availability = children(children(characters[key])["advisor"])["available"]
            self.assertIn(f"NOT = {{ date < {day} }}", availability)
            self.assertIn("is_ai = no", availability)
            self.assertIn("is_historical_focus_on = no", availability)
        reports = {event: row for row in calendar_rows() for event in event_calls(row)}
        self.assertIn("set_global_flag = es_calendar_blr_19", reports["blr.19"])
        self.assertIn("has_global_flag = es_calendar_blr_19", reports["blr.20"])
        self.assertIn("NOT = { BLR_maxim_rizhenkov = { is_hired_as_advisor = yes } }", reports["blr.20"])
        self.assertIn("activate_advisor = BLR_sergey_aleynik", event_body("events/BLR.txt", "blr.20"))

    def test_capture_and_promotion_are_not_delays_from_russian_focuses(self):
        history = children(read("history/countries/RUS - Russia.txt"))
        self.assertIn("set_global_flag = RUS_Medvedchuk_arrested", history["2022.04.01"])
        self.assertIn("michael_teplinsky = { promote_leader = yes }", history["2022.09.01"])
        self.assertIn("clr_global_flag = RUS_Medvedchuk_arrested", history["2023.6.1"])
        self.assertIn("set_global_flag = RUS_Medvedchuk_saved", history["2023.6.1"])
        arrest = children(event_body("events/UKR.txt", "ukr.60"))
        self.assertEqual(event_calls(arrest["immediate"]), ["rus.159"])
        self.assertFalse(event_calls(arrest["option"]))
        swap = next(row for row in calendar_rows() if "news.300" in event_calls(row))
        self.assertIn("NOT = { has_global_flag = es_medvedchuk_offer_declined }", swap)
        self.assertIn("NOT = { has_global_flag = es_medvedchuk_offer_pending }", swap)

    def test_election_results_and_government_transitions_have_calendar_guards(self):
        reports = {event: row for row in calendar_rows() for event in event_calls(row)}
        for key, day in {
            "blrref.0": "2022.1.20", "blrref.4": "2022.2.27",
            "news.315": "2022.5.9", "news.318": "2022.6.23",
            "blr.14": "2022.11.11", "blr_news.4": "2023.4.18",
            "ukr.800": "2024.2.8", "ukr_advisors_events.10": "2024.5.9",
            "abk.2": "2024.11.15", "abk.3": "2024.11.19", "abk.4": "2025.3.1",
            "ukr_advisors_events.13": "2025.7.17", "ukr_advisors_events.18": "2025.7.17",
            "ukr_nabu_skandal.12": "2025.11.28", "ukr_advisors_events.15": "2026.1.2",
            "ukr_advisors_events.19": "2026.1.14",
        }.items():
            self.assertIn(f"NOT = {{ date < {day} }}", reports[key], key)
        self.assertIn("has_completed_focus = POL_Partial_victory_PiS", reports["pol.15"])
        poll = children(read("common/decisions/POL_decisions.txt"))["POL_parlament_elections_category"]
        decision = children(children(poll)["POL_elections"])["timeout_effect"]
        self.assertIn("country_event = pol.13", children(decision)["if"])
        self.assertIn("is_historical_focus_on = yes", children(decision)["if"])
        self.assertNotIn("pol.15", event_calls(poll))
        self.assertIn("power_balance_value = { id = UKR_power_balance value > 0.99 }", reports["ukr.800"])
        self.assertIn("has_country_flag = UKR_zalyuzhny_removed_from_gsh", reports["ukr_advisors_events.10"])
        for key in ("ukr_advisors_events.13", "ukr_advisors_events.18", "ukr_advisors_events.15",
                    "ukr_nabu_skandal.12", "ukr_advisors_events.19", "ukr_advisors_events.21"):
            self.assertIn("es_ukr_historical_cabinet = yes", reports[key])

    def test_spiderweb_resolves_once_while_the_mission_is_still_active(self):
        operation = next(row for row in calendar_rows() if "ukr_spiderweb_operation.1" in event_calls(row))
        self.assertIn("has_active_mission = UKR_start_spiderweb_operation", children(operation)["limit"])
        self.assertIn("has_war_with = RUS", children(operation)["limit"])
        self.assertLess(operation.index("UKR_resolve_spiderweb = yes"), operation.index("remove_mission ="))
        mission = read("common/decisions/UKR_spiderweb_decisions.txt")
        self.assertNotIn("ukr_spiderweb_operation.1", event_calls(mission))
        effects = children(read("common/scripted_effects/UKR_scenario_effects.txt"))
        self.assertEqual(effects["UKR_resolve_spiderweb"].count("damage_building ="), 4)
        self.assertEqual(effects["UKR_clear_spiderweb_preparations"].count("_prepared\n"), 4)

    def test_himars_followups_wait_for_delivery_and_keep_their_single_caller(self):
        focuses = read("common/national_focus/UKR_new_focuses.txt")
        self.assertIn("set_country_flag = es_himars_reports_pending", focuses)
        delivery = children(event_body("events/NewsEvents.txt", "news.318"))["immediate"]
        self.assertIn("has_country_flag = es_himars_reports_pending", delivery)
        self.assertIn("UKR_schedule_himars_reports = yes", delivery)
        reports = children(read("common/scripted_effects/UKR_scenario_effects.txt"))["UKR_schedule_himars_reports"]
        self.assertIn("clr_country_flag = es_himars_reports_pending", reports)
        self.assertCountEqual(event_calls(reports), ["news.319", "news.320", "news.321"])

    def test_followups_are_scheduled_before_the_player_closes_the_report(self):
        for filename, source, expected in (
            ("CHE", "che.30", ["che.31"]),
            ("RandomEvent", "re_event_u.2", ["re_event_r.3", "news.135"]),
            ("RandomEvent", "re_event_r.1", ["re_event_u.12", "news.137"]),
            ("RandomEvent", "re_event_r.5", ["re_event_u.11", "news.138"]),
            ("RUS", "rus.242", ["wgn_unit_leader_event.1"]),
            ("WGN", "WGN.14", ["rus.103", "news.132", "super.5", "WGN.16"]),
        ):
            body = event_body(f"events/{filename}.txt", source)
            self.assertCountEqual(event_calls(children(body)["immediate"]), expected, source)
            self.assertCountEqual(event_calls(body), expected, source)

    def test_capture_events_have_one_owner_and_use_the_city_centres(self):
        actions = children(read("common/on_actions/es_on_actions.txt"))["on_actions"]
        hooks = children(actions)
        calls = Counter(event_calls(actions))
        for event, hook, province in (
            ("ukr.45", "on_daily_UKR", 18122),
            ("rus.118", "on_daily_RUS", 10145),
            ("rus.114", "on_weekly_RUS", 10681),
            ("rus.115", "on_weekly_RUS", 16333),
            ("rus.116", "on_weekly_RUS", 18387),
            ("rus.117", "on_weekly_RUS", 11891),
            ("news.505", "on_daily_CHE", 16210),
        ):
            self.assertEqual(calls[event], 1, event)
            self.assertIn(event, event_calls(hooks[hook]))
            self.assertIn(f"controls_province = {province}", hooks[hook])
        self.assertNotIn("news.504", event_calls(read("common/national_focus/CHE.txt")))
        for lang in ("russian", "english"):
            text = (ROOT / f"localisation/{lang}/ES_events_RUS_l_{lang}.yml").read_text(encoding="utf-8-sig")
            for number in (114, 115, 116, 117):
                self.assertRegex(text, rf'(?m)^\s*rus\.{number}\.d:\s*"[^"\n]+')

    def test_drone_collection_does_not_consume_the_bradley_notification(self):
        collection = event_body("events/UKR.txt", "ukr_volunteer.2")
        self.assertIn("UKR_grant_volunteer_drones = yes", collection)
        self.assertNotIn("bradley", collection.lower())
        self.assertNotIn("nto.26", event_calls(collection))
        self.assertEqual(event_calls(event_body("events/UKR.txt", "ukr.102")), ["nto.26"])
        grant = children(read("common/scripted_effects/00_scripted_effects.txt"))["UKR_grant_volunteer_drones"]
        self.assertIn("URK_uav_recon_equipment_spectator", grant)
        self.assertIn("UKR_uav_strike_equipment_gorlitsa", grant)

    def test_focus_reports_respect_historical_preconditions(self):
        reports = {event: row for row in calendar_rows() for event in event_calls(row)}
        self.assertIn("has_completed_focus = nto_Munich_Conference", reports["news.196"])
        self.assertIn("NOT = { UKR = { has_war_with = RUS } }", reports["news.196"])
        self.assertIn("has_completed_focus = nto_sign_lend_lease_to_ukr", reports["news.323"])
        for number in range(324, 334):
            self.assertIn("NTO = { has_country_flag = JONSON_AXYEL }", reports[f"news.{number}"])
        actions = children(read("common/on_actions/ES_calendar_on_actions.txt"))["on_actions"]
        repair = children(actions)["on_daily_NTO"]
        self.assertIn("NOT = { date < 2024.4.21 }", repair)
        self.assertEqual(repair.count("clr_country_flag = JONSON_AXYEL"), 2)
        self.assertFalse(event_calls(repair))

    def test_wagner_influence_does_not_restart_after_the_march(self):
        triggers = children(read("common/scripted_triggers/WGN_march_triggers.txt"))
        check = triggers["es_wgn_influence_can_start"]
        self.assertIn("has_start_date < 2023.6.1", check)
        self.assertIn("NOT = { has_global_flag = WGN_march_flag }", check)
        self.assertIn("NOT = { has_global_flag = es_wgn_influence_started }", check)
        rus = read("events/RUS.txt")
        daily = read("common/on_actions/es_on_actions.txt")
        for script in (daily, rus):
            self.assertIn("NOT = { has_global_flag = es_wgn_influence_queued }", script)
            self.assertIn("set_global_flag = es_wgn_influence_queued", script)
        self.assertNotIn("set_global_flag = RUS_WGN_Shell_def_started", read("common/on_actions/ES_scenarios_on_actions.txt"))
        self.assertIn("trigger = { es_wgn_influence_can_start = yes }", rus)
        self.assertIn("set_global_flag = es_wgn_influence_started", rus)
        self.assertNotIn("id = rus.171", read("events/WGN.txt"))
        for path, key, end in (
            ("events/RUS.txt", "rus.239", "2022.9.27"),
            ("events/WGN.txt", "WGN.33", "2022.9.27"),
            ("events/WGN.txt", "WGN.23", "2022.11.14"),
            ("events/NewsEvents.txt", "news.154", "2022.11.14"),
        ):
            trigger = children(event_body(path, key))["trigger"]
            self.assertIn("date < " + end, trigger, key)

    def test_recognition_and_march_reports_reach_every_recipient(self):
        signing = children(event_body("events/RUS.txt", "rus.9"))["option"]
        for tag, filename in (("DPR", "DPR - Donetzk"), ("LPR", "LPR - Lugansk")):
            self.assertEqual(event_calls(children(signing)[tag]), ["rus.10"])
            snapshot = children(read(f"history/countries/{filename}.txt"))["2022.04.01"]
            self.assertIn("add_ideas = partially_recognized", snapshot)
            self.assertIn("set_country_flag = es_recognition_confirmed", snapshot)
        notification = event_body("events/RUS.txt", "rus.10")
        self.assertNotIn("fire_only_once = yes", notification)
        self.assertIn("NOT = { has_country_flag = es_recognition_confirmed }", notification)
        self.assertIn("set_country_flag = es_recognition_confirmed", notification)
        march = children(event_body("events/WGN.txt", "WGN_hidden.1"))["option"]
        self.assertEqual(event_calls(children(march)["CHE"]), ["che.26", "che.27"])

    def test_bakhmut_and_wagner_succession_require_their_story_conditions(self):
        reports = {event: row for row in calendar_rows() for event in event_calls(row)}
        center = "controls_province = 15750"
        self.assertIn(center, reports["WGN.24"])
        self.assertIn("es_se_ack_passed_bakhmut = yes", reports["WGN.24"])
        self.assertIn("es_se_bakhmut_pending = no", reports["WGN.24"])
        self.assertIn(center, reports["WGN.20"])
        self.assertIn("has_global_flag = WGN_bakhmut_taken_only_se", reports["WGN.20"])
        for event in ("WGN.12", "WGN.21"):
            self.assertIn("has_global_flag = es_calendar_WGN_20", reports[event])
        self.assertIn("has_completed_focus = RUS_delete_Wagner", reports["WGN.14"])
        self.assertIn("NOT = { date < 2023.8.23 }", reports["WGN.14"])
        self.assertIn("set_global_flag = es_calendar_WGN_20", read("history/countries/WGN - Wagner.txt"))

    def test_news_localization_and_neutral_options(self):
        reports = ("news.107", "news.135", "news.154", "news.155", "news.194", "news.195",
                   "news.196", "news.505")
        for lang in ("russian", "english"):
            names = (f"ES_events_l_{lang}.yml", f"replace/ES_events_replace_l_{lang}.yml")
            text = "\n".join((ROOT / "localisation" / lang / p).read_text(encoding="utf-8-sig") for p in names)
            keys = set(re.findall(r"(?m)^\s*([\w.]+):", text))
            for event in reports:
                body = event_body("events/NewsEvents.txt", event)
                used = set(re.findall(r"\b(?:title|desc|name)\s*=\s*(news\.\d+\.\w+)", body))
                self.assertFalse(used - keys, (event, lang, used - keys))
        for key in ("news.194", "news.195"):
            body = event_body("events/NewsEvents.txt", key)
            self.assertIn("NOT = { has_country_flag = news_pro_russian_flag }", body)
            self.assertIn("NOT = { has_country_flag = news_pro_ukrainian_flag }", body)

    def test_nuzhin_effect_is_deferred_if_balance_is_not_initialized(self):
        event = event_body("events/WGN.txt", "WGN.23")
        self.assertEqual(event_calls(children(event)["immediate"]), ["news.154"])
        self.assertIn("has_power_balance = { id = WGN_power_balance }", event)
        self.assertIn("has_power_balance = { id = RUS_power_balance }", event)
        self.assertEqual(event.count("set_country_flag = es_nuzhin_bop_pending"), 2)
        init = event_body("events/RUS.txt", "rus.171")
        self.assertEqual(init.count("has_country_flag = es_nuzhin_bop_pending"), 2)
        self.assertEqual(init.count("clr_country_flag = es_nuzhin_bop_pending"), 2)
        self.assertIn("add_power_balance_value = { id = WGN_power_balance value = -0.1 }", init)
        self.assertIn("add_power_balance_value = { id = RUS_power_balance value = -0.1 }", init)
        self.assertNotIn("RUS_WGN_event_23_def_started", init + read("common/on_actions/es_on_actions.txt"))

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

    def test_congress_aid_freeze_cannot_outlive_the_vote(self):
        row = next(row for row in calendar_rows() if "id = news.333" in row)
        self.assertIn("NTO = { has_country_flag = JONSON_AXYEL }", children(row)["limit"])
        self.assertNotIn("has_war_with", children(row)["limit"])
        for tag in ("NTO", "UKR"):
            self.assertIn("clr_country_flag = JONSON_AXYEL", children(row)[tag])

    def test_arestovych_remains_an_advisor_in_september(self):
        history = children(read("history/countries/UKR - Ukraine.txt"))
        self.assertIn("activate_advisor = UKR_alexey_arestovich", history["2022.04.01"])
        self.assertNotIn("alexey_arestovich", history["2022.09.01"])
        self.assertIn('character = "alexey_arestovich"', history["2023.6.1"])
        event = event_body("events/UKR.txt", "ukr.781")
        self.assertIn("has_completed_focus = UKR_national_reassurer", children(event)["trigger"])
        self.assertIn("is_historical_focus_on = yes", event)

    def test_presidential_office_does_not_restart_the_defense_ministry_event(self):
        government = children(read("common/decisions/UKR_decisions.txt"))["UKR_government_of_ukraine"]
        appointment = children(government)["UKR_new_head_of_president_office"]
        self.assertNotIn("ukr_advisors_events.12", appointment)
        self.assertIn("activate_advisor = UKR_kyryl_budanov_head_president_office", appointment)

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

    def test_spiderweb_countdown_uses_the_game_clock_once_per_day(self):
        effects = children(read("common/scripted_effects/UKR_scenario_effects.txt"))
        timer = effects["UKR_sync_spiderweb_timer"]
        target = int(re.search(r"UKR_spiderweb_calendar_days_remaining\s*=\s*(\d+)", timer)[1])
        # HOI4 uses 365 days per year, including 2024.
        self.assertEqual(target, 2025 * 365 + 151)
        self.assertIn("UKR_spiderweb_calendar_days_remaining = global.num_days", timer)
        self.assertIn("days_mission_timeout@UKR_start_spiderweb_operation", timer)
        tokens = read("common/synchronized_dynamic_tokens/ES_tokens.txt").splitlines()
        self.assertEqual(tokens.count("UKR_start_spiderweb_operation"), 1)
        self.assertNotIn("UKR_spiderweb_calendar_days_remaining", read("common/on_actions/es_on_actions.txt"))
        hooks = children(children(read("common/on_actions/ES_scenarios_on_actions.txt"))["on_actions"])
        for action in ("on_startup", "on_daily_UKR"):
            self.assertIn("UKR_sync_spiderweb_timer = yes", hooks[action])
        mission = children(read("common/decisions/UKR_spiderweb_decisions.txt"))["UKR_spiderweb_category"]
        self.assertIn("days_mission_timeout = UKR_spiderweb_calendar_days_remaining", mission)
        self.assertIn("date < 2025.6.1", children(children(mission)["UKR_start_spiderweb_operation"])["activation"])

    def test_polish_nato_reinforcement_files_create_promised_strength(self):
        for suffix, count in (("", 10), ("2", 5), ("3", 15)):
            source = read(f"history/units/POL_NTO_help{suffix}.txt")
            self.assertIn("ensure_unit_template_NTO_NATO_POL_battalion = yes", source)
            self.assertRegex(source, rf"\bcount\s*=\s*{count}\b")
            self.assertIn("prioritize_location = 18164", source)

    def test_lpr_bookmarks_can_create_reserve_template(self):
        effect = "ensure_unit_template_LPR_Strelkoviy_Batalion_Rezerva_NM_LPR"
        helpers = children(read("common/scripted_effects/ES_ensure_LPR_units_templates_scripted_effects.txt"))
        template = "Strelkoviy Batalion Rezerva NM LPR"
        self.assertIn(f'NOT = {{ has_template = "{template}" }}', helpers[effect])
        self.assertIn(f'name = "{template}"', helpers[effect])
        for start in ("04_15", "09_05"):
            self.assertIn(f"{effect} = yes", read(f"history/units/LPR_2022_{start}.txt"))

    def test_wagner_calendar_and_march_checks_share_one_trigger(self):
        for country, event in (("RUS", "rus.171"), ("RUS", "rus.239"), ("WGN", "WGN.33")):
            body = event_body(f"events/{country}.txt", event)
            triggers = [block for key, _, _, block in blocks(body) if key == "trigger"]
            self.assertEqual(len(triggers), 1, event)
            guard = "es_wgn_influence_can_start = yes" if event == "rus.171" else "NOT = { has_global_flag = WGN_march_flag }"
            self.assertIn(guard, triggers[0])

    def test_lpr_mobilization_equips_existing_battalions(self):
        decisions = read("common/decisions/LPR_decisions.txt")
        mobilization = next(body for _, _, _, category in blocks(decisions)
                            for name, _, _, body in blocks(category)
                            if name == "LPR_mobilization_decision")
        self.assertNotIn("create_unit =", mobilization)
        self.assertIn("add_equipment_to_stockpile", mobilization)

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
        self.assertIn("has_start_date > 2022.01.11", snapshot)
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
