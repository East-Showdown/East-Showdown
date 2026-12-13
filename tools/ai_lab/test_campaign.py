import unittest

from campaign import control, daily_segments, exposed_tiles, penetrations, position_changes


class CampaignTests(unittest.TestCase):
    def test_gap_resets_windows_for_both_sides(self):
        common = {24, 48, 96, 120}
        for times in ([24, 48, 72, 96, 120], [24, 48, 96, 120]):
            timeline = {t: t for t in times}
            self.assertEqual(list(daily_segments(timeline, common)), [[24, 48], [96, 120]])

    def test_revisit_requires_same_front_and_unchanged_combat_marker(self):
        order = dict(theatre="16/67", front=[209, 66], section="1", order=20)
        frames = [{"units": {"RUS 1/51": dict(tag="RUS", pos=p, orders=[order],
                                               dig_in="2", last_combat_date="old")}}
                  for p in (1, 2, 1)]
        lines = [{1, 2}] * 3
        result = position_changes(frames, lines, "RUS")
        self.assertEqual(sum(r["stable_left"] for r in result), 2)
        self.assertEqual(result[-1]["stable_returns"], 1)
        self.assertEqual(position_changes(frames, [{1}, *lines[1:]], "RUS")[-1]["stable_returns"], 0)
        frames[1]["units"]["RUS 1/51"]["last_combat_date"] = "recent"
        self.assertEqual(position_changes(frames, lines, "RUS")[-1]["stable_pairs"], 0)

    def test_split_state_inherits_owner(self):
        raw = (b'\nprovinces={\n\t2={\n\t\tcontroller="RUS"\n\t}\n}\n'
               b'states={\n\t1={\n\t\towner="UKR"\n\t\tcontroller="RUS"\n\t}\n}\n')
        self.assertEqual(control(raw, {1: 1, 2: 1}), {"RUS": {2}, "UKR": {1}})

    def setUp(self):
        self.neighbors = {p: {p-1, p+1} & set(range(8)) for p in range(8)}

    def sample(self, ends):
        frames, sides = [], []
        for day, end in enumerate(ends):
            sides.append({"RUS": set(range(end+1)), "UKR": set(range(end+1, 8))})
            pos = 6 if day < 3 else 3
            frames.append({"date": str(day), "units": {
                "attacker": dict(tag="RUS", pos=end, path=[]),
                "defender": dict(tag="UKR", pos=end+1, path=[]),
                "incoming": dict(tag="UKR", pos=pos, path=[]),
                "returning": dict(tag="UKR", pos=1 if not day else pos, path=[]),
                "transit": dict(tag="UKR", pos=pos, path=[7]),
                "retreat": dict(tag="UKR", pos=pos, path=[], retreat="yes" if day >= 3 else "no"),
            }})
        return frames, sides

    def events(self, ends):
        return penetrations(*self.sample(ends), self.neighbors, "UKR", "RUS")

    def test_two_step_loss_and_reinforcements(self):
        self.assertFalse(self.events([0, 0, 1, 1, 1]))
        self.assertFalse(self.events([0, 1, 2, 2]))
        event, = self.events([0, 1, 2, 2, 2])
        self.assertEqual(event["arrivals"], [["incoming", "returning"], []])
        self.assertEqual(event["fresh"], [["incoming"], []])
        self.assertEqual(event["more"], [[], []])
        continued, = self.events([0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(continued["rear_lost"], [[3], [3]])

    def test_exposure_excludes_advance_and_retreating_unit(self):
        frames, sides = self.sample([0, 1, 2, 1])
        frames[1]["units"]["defender"]["retreat"] = "yes"
        rows = exposed_tiles(frames, sides, [{1}, {2}, {3}, {2}], self.neighbors, "UKR", "RUS")
        self.assertEqual(rows[0]["states"], ["open", "lost", "covered"])
        self.assertFalse(exposed_tiles(frames, sides, [{0}, {1}, {2}, {1}],
                                       self.neighbors, "RUS", "UKR"))
