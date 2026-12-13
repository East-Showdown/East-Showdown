"""Regression tests for independent runs and the evidence used in the comparison."""
from datetime import date, timedelta
import tempfile
from pathlib import Path
from unittest.mock import patch
import unittest

from experiments.annual_events import aggregate, battles
from experiments.annual_metrics import roles, units_day
from experiments.annual_report import episode, frac, relative, performance, initiative_spells
from series import latest_game_stamp, validate_config


def battle(when, side="UKR", held=True, province=4401):
    target="RUS" if side=="UKR" else "UKR"
    return (f'\ncombat_data_entry={{\n\tid=1\n\tcombat_data={{\n\t\tdefender={{\n'
            f'\t\t\tmanpower_lost=2\n\t\t\ttags={{\n\t\t\t\t"{target}"\n\t\t\t}}\n\t\t}}\n'
            f'\t\tattacker={{\n\t\t\tmanpower_lost=7\n\t\t\ttags={{\n\t\t\t\t"{side}"\n\t\t\t}}\n\t\t}}\n'
            f'\t\tdate="{when}"\n\t\tprovince={province}\n\t\tdefensive_victory={"yes" if held else "no"}\n\t}}\n}}').encode()


class AnnualTests(unittest.TestCase):
    def test_initiative_requires_sustained_activity_and_no_gap(self):
        values = [40] * 7 + [65] * 6 + [50] + [61] * 7 + [33] * 7
        cases = [dict(last=str(date(2022, 4, 23) + timedelta(days=i)), share=q, net=1, quiet=False)
                 for i, q in enumerate(values)]
        spells = initiative_spells(cases)
        self.assertEqual([(e["side"], e["switched"]) for e in spells],
                         [("RUS", False), ("UKR", True), ("RUS", True)])
        self.assertEqual(spells[1]["confirmed"], cases[20]["last"])
        cases[17]["quiet"] = True
        self.assertEqual([e["side"] for e in initiative_spells(cases)], ["RUS"])
        cases[17]["quiet"] = False
        del cases[13]
        self.assertEqual([e["switched"] for e in initiative_spells(cases)], [False, False, True])
        with self.assertRaises(ValueError):
            initiative_spells(cases, cutoff=50)

    def test_shortcut_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            (home/"hoi4.exe").touch()
            config=dict(game=".",working_directory=".",output="out",after="2022.2.1",
                        country="RUS",target="UKR",timeout_seconds=1800,repeats=1,
                        bookmark="jan",variants=[{"name":"base"}])
            with patch("series.bookmarks",return_value={"jan":"2022.1.1"}), patch("series.numeric_defines",return_value=set()):
                with self.assertRaises(ValueError):
                    validate_config(dict(config,cadence="monthly",end="2022.5.8"),home)
                with self.assertRaises(ValueError):
                    validate_config(dict(config,cadence="forward",end=None),home)
                for mode in ("monthly","forward","daily","hourly"):
                    spec,_=validate_config(dict(config,cadence=mode,end="2022.5.1"),home)
                    self.assertEqual(spec["cadence"],mode)

    def test_progress_is_log_only(self):
        with tempfile.TemporaryDirectory() as directory:
            profile=Path(directory)
            self.assertIsNone(latest_game_stamp(profile))
            (profile/"logs").mkdir()
            (profile/"logs/game.log").write_bytes(b"[2022.1.1.1]"+b"x"*18000+b"[2022.08.30.21]: data")
            self.assertEqual(latest_game_stamp(profile),"2022.08.30.21")

    def test_no_double_counts_at_midnight_and_snapshot(self):
        raw=b''.join(battle(ts) for ts in ("2022.3.31.2","2022.3.31.24","2022.4.1.2","2022.4.1.3"))
        a=list(battles(raw,"2022.4.1.2"))
        b=list(battles(raw,"2022.4.2.2"))
        self.assertEqual([t[0] for t in a],["2022.3.31.24","2022.4.1.2"])
        self.assertEqual([t[0] for t in b],["2022.4.1.3"])
        self.assertEqual(a[0][1:],("UKR",4401,1,7,2))

    def test_rotating_log_ids_do_not_mask_new_entries(self):
        history={}
        first=battle("2022.3.31.5")
        aggregate(first,"2022.4.1.2",{},history)
        raw=first+battle("2022.4.1.9")+battle("2022.4.1.4","RUS")+battle("2022.4.1.8",province=4488)
        counts,_=aggregate(raw,"2022.4.2.2",{4401:"south"},history)
        self.assertEqual(counts["UKR_repeat"],1)
        self.assertEqual(counts["RUS_repeat"],0)
        self.assertEqual(counts["UKR_logged_south"],1)
        self.assertEqual(counts["UKR_repeat_repelled"],1)

    def test_retry_only_after_defense_and_within_72h(self):
        history={}
        for when in ("2022.3.1.3","2022.3.4.3","2022.3.7.4","2022.3.8.4"):
            result,_=aggregate(battle(when,held=when!="2022.3.7.4"),when,{},history)
            self.assertEqual(result["UKR_repeat"],int(when=="2022.3.4.3"))

    def test_same_division_counted_once_as_attacker(self):
        fight=(b"\n\tland_combat={\n\t\tlocation=11\n\t\tduration=4\n\t\tattacker={\n"
               b"\t\t\tunit={ id=1 type=51 }\n\t\t}\n\t\tdefender={\n\t\t\tunit={ id=2 type=51 }\n\t\t}\n\t}")
        another=fight.replace(b"id=1 type=51",b"id=1 type=4713")
        tags={(1,51):"RUS",(1,4713):"RUS",(2,51):"UKR"}
        attackers,defenders,fresh=roles(b"\ncombat={"+fight*2+another+b"\n}",tags)
        self.assertEqual((attackers,defenders,fresh),({(1,51):11,(1,4713):11},{(2,51)},{(1,51),(1,4713)}))

    def test_return_needs_same_assignment_no_battle(self):
        a=frozenset({(8,7,6,5)})
        def observe(rail=False,orders=a,last="0"):
            out={}
            unit=(1,False,0,False,rail,last,orders,10,100)
            units_day("UKR",{40:unit},{},set(),set(),out,{}, {},set(),{40:(2,a,"0")},{40:(1,a,"0")})
            return out["back"]
        self.assertEqual(observe(),1)
        self.assertEqual(observe(rail=True),0)
        self.assertEqual(observe(orders=frozenset()),0)
        self.assertEqual(observe(last="other"),0)

    def test_zero_activity_is_not_initiative(self):
        self.assertIsNone(frac(0,0))
        rows=[dict(date=str(date(2022,9,1)+timedelta(i)),UKR_attacking=0,RUS_attacking=0,
                   UKR_land=100,UKR_gain=0,UKR_lost=0) for i in range(15)]
        self.assertIsNone(episode(rows)[0][0])
        for r in rows:
            r["UKR_attacking"]=20
        self.assertEqual(episode(rows)[0][0],100)
        self.assertIsNone(episode(rows)[1][0])
        rows[-1]["UKR_land"]+=1
        self.assertEqual(episode(rows)[1][1],1)

    def test_event_day_does_not_enter_adjacent_weeks(self):
        rows=[dict(date=str(date(2022,5,1)+timedelta(i)),UKR_land=800+500*(i>=9)+i,
                   RUS_attacking=12,UKR_attacking=8,UKR_near_capital=10,
                   RUS_near_capital=5,withdraw=int(i>=9)) for i in range(39)]
        result=relative(rows,"withdraw")
        self.assertEqual(result["event"]["net"],501)
        self.assertEqual(result["before"]["net"],7)
        self.assertEqual(result["week1"]["net"],7)
        self.assertEqual(result["week4"]["ukr_pct"],40)

    def test_gaps_and_transfer_reset_dominance(self):
        rows=[dict(date=str(date(2022,6,1)+timedelta(i)),UKR_land=6000,
                   RUS_attacking=13,UKR_attacking=105,UKR_total=500+2*i,
                   UKR_units=600,RUS_RUS_retreated_from_Kyiv=int(i>=20)) for i in range(60)]
        self.assertEqual(performance(rows,"UKR")["dominant_streak"],26)
        del rows[40]
        stats=performance(rows,"UKR")
        self.assertEqual(stats["dominant_streak"],6)
        self.assertEqual(stats["high_no_gain"],17)


if __name__=="__main__":
    unittest.main()
