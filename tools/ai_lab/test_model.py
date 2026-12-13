import unittest

from catalog import (
    BUILD, CATALOG, COHESION_EXAMPLE, FALLBACK_EXAMPLE, FORCE_EXAMPLE, FRONT_EXAMPLE, PLAN_EXAMPLE,
    POSITION_EXAMPLE, TRANSFER_EXAMPLE, WITHDRAWAL_EXAMPLE,
)
from model import ScenarioError, evaluate, priority_share
from experiments.inspect_snapshot import order_states
from experiments.movement import summarize


def compare(kind, a, b):
    build = CATALOG["scenarios"].get(kind, {}).get("build", BUILD)
    return evaluate({"schema_version": 1, "build_sha256": build["sha256"], "kind": kind, "a": a, "b": b})


def check_step(result, side, rule):
    return next(entry for entry in result[side]["steps"] if entry["rule"] == rule)


class AllocationTests(unittest.TestCase):
    def test_stickiness_only_applies_to_an_explicit_marker(self):
        a = CATALOG["scenarios"]["stickiness"]["example"]["a"]
        values = compare("stickiness", a, dict(a, marker=101))
        self.assertEqual(values["a"]["title"], "Балл после поправки — 80")
        self.assertEqual(values["b"]["title"], "Балл после поправки — 8000")
        values = compare("stickiness", dict(a, marker=102), dict(a, marker=None))
        self.assertEqual(values["a"]["title"], "Балл после поправки — 0,8")
        self.assertEqual(values["b"]["status"], "unknown")

    def test_field_conversion_cap_rounding_and_shortfall_are_distinct(self):
        a = CATALOG["scenarios"]["template"]["example"]["a"]
        b = CATALOG["scenarios"]["template"]["example"]["b"]
        self.assertEqual((b["days"], b["share"]), (-1, 0))
        values = compare("template", a, b)
        self.assertEqual(values["a"]["title"], "Лимит за проход — 17")
        self.assertEqual(values["b"]["title"], "Лимит за проход — 1")
        self.assertEqual(check_step(values, "b", "TP-02")["outcome"], "Пара отклонена")
        values = compare("template", dict(a, shortfall=200, quadruple=True), dict(a, shortfall=201, quadruple=True))
        self.assertEqual(check_step(values, "a", "TP-02")["outcome"], "Проверка дефицита пройдена")
        self.assertEqual(check_step(values, "b", "TP-02")["outcome"], "Пара отклонена")

    def test_priority_share_discontinuities(self):
        for count, value in [(100, "100%"), (101, "70,6%"), (125, "85%"), (150, "100%"), (151, "70%")]:
            fields = dict(POSITION_EXAMPLE, participants=count)
            self.assertTrue(priority_share(fields)["outcome"].endswith(" " + value))
            self.assertTrue(priority_share(dict(fields, min_share=1))["outcome"].endswith(" 100%"))

    def test_position_counts_incoming_and_forbids_equal_donor_ratio(self):
        b = dict(POSITION_EXAMPLE, two_incoming=0)
        result = compare("position", POSITION_EXAMPLE, b)
        self.assertEqual(result["a"]["title"], "Выбрана провинция 1")
        self.assertEqual(check_step(result, "a", "PO-02")["outcome"], "Снятие заблокировано")
        self.assertEqual(result["b"]["title"], "Выбрана провинция 2")
        self.assertEqual(check_step(result, "b", "PO-03")["outcome"], "Кандидат допущен к оценке")

    def test_position_first_pass_and_distance_boundary(self):
        a = dict(POSITION_EXAMPLE, two_incoming=0, two_priority=0.1, weight=40, distance=25)
        result = compare("position", a, dict(a, distance=25.00001))
        self.assertEqual(result["a"]["title"], "Выбрана провинция 2")
        self.assertEqual(check_step(result, "a", "PO-03")["outcome"], "Кандидат допущен к оценке")
        self.assertEqual(check_step(result, "b", "PO-03")["outcome"], "Кандидат слишком далеко")

    def test_protected_units_bound_donor_reduction(self):
        result = compare("fronts", FRONT_EXAMPLE, {**FRONT_EXAMPLE, "keep_ratio": 0.5})
        self.assertIn("2 див.", result["a"]["title"])
        self.assertIn("4 див.", result["b"]["title"])

    def test_eligibility_is_separate_from_available_excess(self):
        result = compare("fronts", {**FRONT_EXAMPLE, "eligible": False}, {**FRONT_EXAMPLE, "eligible": None})
        self.assertIn("пропущено", result["a"]["title"])
        self.assertEqual("unknown", result["b"]["status"])
        self.assertIn("2 див.", result["b"]["detail"])

    def test_supply_rounds_half_up_and_does_not_reduce_existing_maximum(self):
        a = {**FRONT_EXAMPLE, "supply": 2.49999}
        b = {**FRONT_EXAMPLE, "supply": 2.5}
        result = compare("fronts", a, b)
        self.assertEqual("Потолок после поправки: 5", check_step(result, "a", "FR-02")["outcome"])
        self.assertEqual("Потолок после поправки: 6", check_step(result, "b", "FR-02")["outcome"])

    def test_strategy_change_reaches_demand_and_respects_partial_coverage(self):
        a = FRONT_EXAMPLE
        b = {**a, "matched": 6}
        result = compare("fronts", a, b)
        self.assertEqual("Мин. 6 · жел. 12 · макс. 15", check_step(result, "a", "FR-05")["outcome"])
        self.assertEqual("Мин. 5 · жел. 10 · макс. 13", check_step(result, "b", "FR-05")["outcome"])

    def test_request_negative_mean_and_zero_sample_are_distinct(self):
        a = {**FRONT_EXAMPLE, "request_value": -101}
        b = {**a, "sampled": 0, "matched": 0}
        result = compare("fronts", a, b)
        self.assertEqual("Мин. 0 · жел. 0 · макс. 0", check_step(result, "a", "FR-05")["outcome"])
        self.assertEqual("Мин. 4 · жел. 8 · макс. 10", check_step(result, "b", "FR-05")["outcome"])


class CohesionTests(unittest.TestCase):
    def test_front_at_minimum_size_still_needs_units_strictly_above_threshold(self):
        a = {**COHESION_EXAMPLE, "min_span": 20, "span": 20, "units": 40}
        b = {**a, "units": 41}
        result = compare("cohesion", a, b)
        self.assertEqual("Свободная сплочённость", result["a"]["title"])
        self.assertEqual("Стандартная сплочённость", result["b"]["title"])

    def test_high_length_threshold_blocks_standard_mode(self):
        a = COHESION_EXAMPLE
        b = {**a, "min_span": 20}
        result = compare("cohesion", a, b)
        self.assertEqual("Свободная сплочённость", result["a"]["title"])
        self.assertEqual("Стандартная сплочённость", result["b"]["title"])


class TransferTests(unittest.TestCase):
    def test_source_target_can_block_the_highest_score(self):
        a = TRANSFER_EXAMPLE
        b = {**a, "second_source_count": 8}
        result = compare("transfer", a, b)
        self.assertEqual("Из пары проходит дивизия 2", result["a"]["title"])
        self.assertEqual("Из пары проходит дивизия 1", result["b"]["title"])

    def test_destination_equality_and_previously_used_division(self):
        a = {**TRANSFER_EXAMPLE, "assigned": 13}
        b = {**TRANSFER_EXAMPLE, "second_used": True}
        result = compare("transfer", a, b)
        self.assertEqual("Фронт не принимает следующую дивизию", result["a"]["title"])
        self.assertEqual("Из пары проходит дивизия 1", result["b"]["title"])

    def test_sentinel_rejects_a_candidate_but_zero_can_enter(self):
        a = {**TRANSFER_EXAMPLE, "first_score": 0, "second_score": -1}
        b = {**a, "first_score": -1}
        result = compare("transfer", a, b)
        self.assertEqual("Из пары проходит дивизия 1", result["a"]["title"])
        self.assertEqual("Обе записи пропущены", result["b"]["title"])

    def test_equal_scores_use_reverse_insertion_order(self):
        a = {**TRANSFER_EXAMPLE, "second_score": 80, "later": "first"}
        b = {**a, "later": None}
        result = compare("transfer", a, b)
        self.assertEqual("Из пары проходит дивизия 1", result["a"]["title"])
        self.assertEqual("unknown", result["b"]["status"])

    def test_entrenchment_move_multiplier_has_a_floor(self):
        a = TRANSFER_EXAMPLE
        b = {**a, "entrenchment_weight": 30, "first_entrenchment": 1}
        result = compare("transfer", a, b)
        self.assertEqual("После окопанности: 80 и 100", check_step(result, "a", "FR-08")["outcome"])
        self.assertEqual("После окопанности: 20 и 100", check_step(result, "b", "FR-08")["outcome"])

    def test_armor_cache_refresh_is_inclusive_at_point_one(self):
        a = {**TRANSFER_EXAMPLE, "armor_matched": 1}
        b = {**a, "armor_matched": 2}
        result = compare("transfer", a, b)
        self.assertEqual("Множитель в кэше: 1", check_step(result, "a", "FR-09")["outcome"])
        self.assertEqual("Множитель в кэше: 1,1", check_step(result, "b", "FR-09")["outcome"])


class PlanTests(unittest.TestCase):
    def test_ordinary_score_passes_at_equality(self):
        a = {**PLAN_EXAMPLE, "score": -0.00001}
        b = {**PLAN_EXAMPLE, "score": 0}
        result = compare("offensive", a, b)
        self.assertIn("не поставлена", result["a"]["title"])
        self.assertIn("запуск", result["b"]["title"])

    def test_explicit_override_can_act_without_the_normal_gates(self):
        a = {**PLAN_EXAMPLE, "active": False, "normal_allow": False, "execute": "yes"}
        b = {**PLAN_EXAMPLE, "active": True, "stop_gate": False, "execute": "no"}
        result = compare("offensive", a, b)
        self.assertIn("запуск", result["a"]["title"])
        self.assertIn("остановку", result["b"]["title"])

    def test_higher_priority_missing_field_retains_only_an_earlier_value(self):
        a = {**PLAN_EXAMPLE, "execute": "ordered", "second_execute": "default", "active": True}
        b = {**a, "first_priority": 20, "first_execute": "default", "second_priority": 10, "second_execute": "no"}
        result = compare("offensive", a, b)
        self.assertIn("остановку", result["a"]["title"])
        self.assertIn("не поставлена", result["b"]["title"])

    def test_tied_priority_accepts_a_later_present_field(self):
        a = {**PLAN_EXAMPLE, "execute": "ordered", "second_priority": 10}
        b = {**a, "second_priority": 9}
        result = compare("offensive", a, b)
        self.assertIn("запуск", result["a"]["title"])
        self.assertIn("не поставлена", result["b"]["title"])

    def test_manual_attack_is_independent_of_plan_command(self):
        a = {**PLAN_EXAMPLE, "execute": "yes", "manual": "no"}
        b = {**a, "manual": "yes"}
        result = compare("offensive", a, b)
        self.assertEqual(result["a"]["title"], result["b"]["title"])
        self.assertNotEqual(check_step(result, "a", "SC-02")["detail"], check_step(result, "b", "SC-02")["detail"])


class WithdrawalTests(unittest.TestCase):
    def test_forced_exit_applies_at_exactly_the_minimum_battle_age(self):
        a = {**WITHDRAWAL_EXAMPLE, "org_points": 0.99, "age_hours": 3}
        b = {**a, "age_hours": 4}
        result = compare("withdrawal", a, b)
        self.assertIn("ещё не достигнута", result["a"]["title"])
        self.assertEqual("Дивизия выводится из боя", result["b"]["title"])

    def test_readiness_accepts_equality_and_either_shortfall_forces_exit(self):
        a = {**WITHDRAWAL_EXAMPLE, "org_points": 1, "fighting_strength": 0.1}
        for field, value in (("org_points", 0.99999), ("fighting_strength", 0.09999)):
            with self.subTest(field=field):
                result = compare("withdrawal", a, {**a, field: value})
                self.assertIn("проходит проверку", result["a"]["title"])
                self.assertEqual("Дивизия выводится из боя", result["b"]["title"])

    def test_route_outcome_does_not_follow_from_readiness_alone(self):
        a = {**WITHDRAWAL_EXAMPLE, "org_points": 0.9, "route": "stay"}
        b = {**a, "route": "fail"}
        result = compare("withdrawal", a, b)
        self.assertEqual(result["a"]["title"], result["b"]["title"])
        self.assertIn("в той же провинции", check_step(result, "a", "OP-07")["outcome"])
        self.assertIn("уничтожения", check_step(result, "b", "OP-07")["outcome"])

    def test_route_strength_has_its_own_strict_cutoff(self):
        a = {**WITHDRAWAL_EXAMPLE, "org_points": 0.9, "route_strength": 0.001}
        b = {**a, "route_strength": 0.00099}
        result = compare("withdrawal", a, b)
        self.assertEqual("Дивизия уходит по маршруту", check_step(result, "a", "OP-07")["outcome"])
        self.assertIn("уничтожения", check_step(result, "b", "OP-07")["outcome"])

    def test_cancel_requires_strict_advantage_and_strict_elapsed_time(self):
        a = WITHDRAWAL_EXAMPLE
        for field, value in (("defender_score", 15), ("age_hours", 48)):
            with self.subTest(field=field):
                result = compare("withdrawal", a, {**a, field: value})
                self.assertEqual("Атака подходит под отмену движения", check_step(result, "a", "OP-08")["outcome"])
                self.assertEqual("Проверка отмены не пройдена", check_step(result, "b", "OP-08")["outcome"])


class FallbackTests(unittest.TestCase):
    def test_country_size_boundary_is_inclusive(self):
        a = {**FALLBACK_EXAMPLE, "country_size": 50}
        b = {**a, "country_size": 49}
        result = compare("fallback", a, b)
        self.assertEqual("Фронт допускает тыловой рубеж", check_step(result, "a", "OP-09")["outcome"])
        self.assertIn("не проходит порог", check_step(result, "b", "OP-09")["outcome"])

    def test_equal_weighted_weak_and_strong_shares_keep_the_order(self):
        a = {**FALLBACK_EXAMPLE, "weak": 4, "strong": 2, "losing_factor": 0.5}
        b = {**a, "losing_factor": 0.50003}
        result = compare("fallback", a, b)
        self.assertEqual("Проверка удерживает фронтовой приказ", result["a"]["title"])
        self.assertIn("распределить по рубежу", result["b"]["title"])

    def test_strong_classification_precedes_weak(self):
        a = {**FALLBACK_EXAMPLE, "org_ratio": 0.25, "equipment_ratio": 0.7}
        b = {**a, "equipment_ratio": 0.69999}
        result = compare("fallback", a, b)
        self.assertIn("классификации — сильная", result["a"]["detail"])
        self.assertIn("классификации — слабая", result["b"]["detail"])


class ConcentrationTests(unittest.TestCase):
    def test_strict_org_check_and_sixth_failure(self):
        a = FORCE_EXAMPLE
        b = {**FORCE_EXAMPLE, "org": 0.20001}
        result = compare("concentration", a, b)
        self.assertEqual("AIFC выключен · счётчик 6", result["a"]["title"])
        self.assertEqual("AIFC активен · счётчик 0", result["b"]["title"])

    def test_failure_at_delay_keeps_prior_state(self):
        a = {**FORCE_EXAMPLE, "failures": 4}
        b = {**a, "was_active": None}
        result = compare("concentration", a, b)
        self.assertEqual("AIFC активен · счётчик 5", result["a"]["title"])
        self.assertEqual("unknown", result["b"]["status"])

    def test_one_division_is_rejected_before_the_cap(self):
        a = {**FORCE_EXAMPLE, "extra": 10}
        b = {**a, "cap": 1, "strategy": 20}
        result = compare("concentration", a, b)
        self.assertEqual("Запрос AIFC: 0 див.", check_step(result, "a", "FC-02")["outcome"])
        self.assertEqual("Запрос AIFC: 1 див.", check_step(result, "b", "FC-02")["outcome"])


class ScenarioValidationTests(unittest.TestCase):
    def test_examples_use_rules_with_public_references(self):
        for kind, spec in CATALOG["scenarios"].items():
            with self.subTest(kind=kind):
                for side in compare(kind, **spec["example"]).values():
                    self.assertEqual("engine", side["status"])
                    for entry in side["steps"]:
                        self.assertIn(entry["rule"], CATALOG["rules"])

    def test_unknown_inputs_never_become_zero(self):
        result = compare("fronts", {}, {**FRONT_EXAMPLE, "donor_assigned": 0})
        self.assertEqual("unknown", result["a"]["status"])
        self.assertEqual("Лимит снятия: 0 див.", result["b"]["title"])

    def test_fixed_point_domain_and_build(self):
        with self.assertRaisesRegex(ScenarioError, "пяти знаков"):
            compare("concentration", {**FORCE_EXAMPLE, "org": 0.200001}, FORCE_EXAMPLE)
        with self.assertRaisesRegex(ScenarioError, "другой сборке"):
            evaluate({"schema_version": 1, "build_sha256": "old", "kind": "fronts", "a": {}, "b": {}})


class MovementTests(unittest.TestCase):
    def test_marshal_order_uses_marshal_cohesion(self):
        theatre = (
            "\tfield_marshal_group={\n\t\torders_group={ id=76 type=53 }\n"
            "\t\tid={ id=126 type=53 }\n\t\torder_instance={\n"
            "\t\t\tinstance_id=20\n\t\t}\n\t\tcohesion_type=1\n\t}\n"
        )
        order, = order_states(theatre, movement=True)
        self.assertEqual(order["group"], [126, 53])
        self.assertEqual(order["cohesion_type"], "1")

    def test_returns_only_with_uninterrupted_quiet_assignment(self):
        order = dict(theatre="1/67", front=[209, 66], section="1", order=20)
        frames = [
            {"fronts": {"RUS 209/66": [10, 11]}, "units": {
                "RUS 1/51": dict(tag="RUS", pos=pos, path=[], orders=[order])}}
            for pos in (10, 11, 10)
        ]
        counts = summarize(frames, "RUS", "209/66")
        self.assertEqual(counts["returns"], 1)
        self.assertEqual(counts["stop_returns"], 1)
        frames[-1]["units"]["RUS 1/51"]["path"] = [12]
        transit = summarize(frames, "RUS", "209/66")
        self.assertEqual(transit["returns"], 1)
        self.assertEqual(transit.get("stop_returns", 0), 0)
        frames[-1]["units"]["RUS 1/51"]["path"] = []
        middle = frames[1]["units"]["RUS 1/51"]
        for change in ({"battles": [{}]}, {"strategic_redeployment": "yes"},
                       {"retreat": "yes"}, {"orders": [dict(order, section="2")]}):
            frames[1]["units"]["RUS 1/51"] = {**middle, **change}
            self.assertEqual(summarize(frames, "RUS", "209/66").get("returns", 0), 0)


if __name__ == "__main__":
    unittest.main()
