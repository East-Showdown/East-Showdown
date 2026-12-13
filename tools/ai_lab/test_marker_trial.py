"""Synthetic checks for the read-only marker trial instruments."""
import unittest
from pathlib import Path
import re
import tempfile

from experiments.marker_results import measure, orders, map_objects
from experiments.marker_trial import SITES, overlay, prepare
from experiments.reserve_check import HUBS, war_clock
from experiments.annual import REPO
from test_scenarios import block


class MarkerTrialTests(unittest.TestCase):
    def test_2x2_uses_the_same_registry_and_controlled_settings(self):
        for enabled in (False, True):
            a, b, c, d = [overlay(kind, buf, enabled)
                          for kind, buf in (("none", False), ("pin", False), ("none", True), ("pin", True))]
            for key in a:
                if "/on_actions/" in key:
                    self.assertEqual(a[key].count("add_building_construction"), 0)
                    self.assertEqual(b[key].count("add_building_construction"), 12)
                else:
                    self.assertEqual(len({arm[key] for arm in (a, b, c, d)}), 1)
            policy, = set(d) - set(b)
            self.assertEqual(c[policy], d[policy])
            self.assertEqual(d[policy].count("put_unit_buffers"), 12)
            for text in d.values():
                self.assertEqual(text.count("{"), text.count("}"))

    def test_controls_do_not_leak_into_the_mod(self):
        for kind in ("pin", "full", "inert", "land"):
            files = overlay(kind, True, True)
            for name, value in files.items():
                self.assertTrue(name.startswith("common/"))
                self.assertNotIn("add_manpower", value)
                self.assertNotIn("create_unit", value)
        with self.assertRaises(ValueError):
            prepare(Path(__file__).parent, "invalid", marker="pin", buffers=True, forts=True)
        with tempfile.TemporaryDirectory() as tmp:
            args = dict(marker="pin", buffers=True, forts=True)
            prepare(Path(tmp), "ok", **args)
            with self.assertRaises(FileExistsError):
                prepare(Path(tmp), "ok", **args)
            with self.assertRaises(ValueError):
                prepare(Path(tmp), "../unsafe", **args)

    def test_alternate_positions_change_only_the_probe_points(self):
        normal = overlay("pin", True, True)
        alt = overlay("pin", True, True, alternate=True)
        key, = [p for p in normal if normal[p] != alt[p]]
        self.assertIn("/on_actions/", key)
        for group in SITES.values():
            for _, target, alternate in group:
                self.assertIn(f"province = {target}\n", normal[key])
                self.assertIn(f"province = {alternate}\n", alt[key])

    def test_decode_assignments_without_counting_a_whole_theatre_per_state(self):
        raw = b"\n\t\ttheatres={\n\t\t\t\t\torder_instance={\n\t\t\t\t\t\ttype=5\n"
        raw += b"\t\t\t\t\t\tstates={ 4 7 }\n\t\t\t\t\t\tarea_defense_settings=102\n"
        raw += b"\t\t\t\t\t\tscheduled_member={ id=12 type=51 }\n"
        raw += b"\t\t\t\t\t\tarea_defense_state_assignment={ 4 51 12 }\n"
        raw += b"\t\t\t\t\t\tarea_defense_state_assignment={ 7 }\n\t\t\t\t\t}\n\t\t}"
        groups = orders(raw, "RUS")
        self.assertEqual(groups[4], [(102, 2, {"RUS 12/51"}, {"RUS 12/51"})])
        self.assertEqual(groups[7][0][-1], set())
        with self.assertRaises(ValueError):
            orders(raw.replace(b"4 51 12", b"4 51"), "RUS")

    def test_traffic_and_retreat_are_not_arrivals(self):
        units = {"RUS 1/51": dict(pos=8, path=[9]), "RUS 2/51": dict(pos=8, path=[]),
                 "RUS 3/51": dict(pos=9, path=[8]), "RUS 4/51": dict(pos=8, path=[], retreat="yes"),
                 "RUS 5/51": dict(pos=9, path=[])}
        row = measure(units, {8: 7, 9: 7}, {9}, [(102, 1, set(units), {"RUS 2/51"})], 7, 8, 9)
        self.assertEqual(row["exact_ids"], "2/51")
        self.assertEqual(row["exact_assigned"], 1)
        self.assertEqual(row["moving_to"], 1)
        self.assertEqual(row["at_vp"], 1)
        self.assertEqual(row["passing"], 1)
        self.assertEqual(row["fort_order"], 1)

    def test_objects_come_from_save_not_script(self):
        raw = (b"\nprovinces={\n\t40={\n\t\tvictory_points=9\n\t}\n\t42={\n\t\tbuildings={\n"
               b"\t\t\tes_lab_pin={\n\t\t\t\tlevel=1\n\t\t\t}\n\t\t}\n\t}\n}")
        vp, obj = map_objects(raw)
        self.assertEqual(vp, {40})
        self.assertEqual(obj["es_lab_pin"], {42: 1})
        self.assertFalse(obj["bunker"])

    def test_order_clock_comes_from_the_war_in_this_save(self):
        raw = (b'\n\t\t\t\t\twar_relation={ first="RUS" second="UKR" start_date="2022.2.25.5"\n'
               b'first_casualties=50 second_casualties=20')
        log = ("[2022.02.03.07]: ES-POINT RUS active\n"
               "[2022.02.23.07]: [2022.02.25.05]: ES-POINT RUS cleared")
        self.assertEqual(war_clock(log, raw)[0], "2022.2.25.5")
        self.assertEqual(war_clock("", raw)[1]["UKR"], [])
        for bad in (log.replace("25.05", "25.06"), log.splitlines()[0], log + "\n" + log):
            with self.assertRaises(ValueError):
                war_clock(bad, raw)
        with self.assertRaises(ValueError):
            war_clock(log, b"")

    def test_existing_hubs_only_and_every_marker_has_cleanup(self):
        root = REPO / "extras/ESReservePoints/common"
        code = (root / "scripted_effects/es_reserve_points.txt").read_text(encoding="utf8")
        guard = (root / "scripted_triggers/es_reserve_points.txt").read_text(encoding="utf8")
        actions = (root / "on_actions/zz_es_reserve_points.txt").read_text(encoding="utf8")
        technology = (root / "technologies/es_reserve_points.txt").read_text(encoding="utf8")
        self.assertIn("always = no", technology)
        self.assertNotIn("set_technology", code)
        for condition in ("is_ai = yes", "has_war = no", "es_ai_prewar = yes", "has_start_date < 2022.1.2"):
            self.assertIn(condition, guard)
        war = block(actions, "on_war_relation_added")
        self.assertEqual(war.count("es_reserve_point_remove = yes"), 2)
        self.assertNotIn("type = bunker", code)
        self.assertNotIn("type = coastal_bunker", code)
        supply = (REPO / "map/supply_nodes.txt").read_text(encoding="utf-8-sig")
        coast = {int(row[0]): row[5] for ln in (REPO / "map/definition.csv").read_text(
            encoding="utf-8-sig").splitlines() if len(row := ln.split(";")) > 5 and row[0].isdigit()}
        pins = {pin for grouped in HUBS.values() for pin in grouped.values()}
        for name, level in [("add_building_construction", 1), ("set_building_level", 0)]:
            entries = re.findall(name + r"\s*=\s*\{\s*type = es_reserve_point level = (\d+) province = (\d+)", code)
            self.assertEqual(len(entries), len(pins))
            self.assertEqual({(int(n), int(p)) for n, p in entries}, {(level, p) for p in pins})
        for pin in pins:
            self.assertEqual(coast[pin], "false")
            self.assertRegex(supply, rf"(?m)^\d+\s+{pin}\s*$")
            self.assertIn(f"controls_province = {pin}", guard)


if __name__ == "__main__":
    unittest.main()
