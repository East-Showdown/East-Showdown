"""Create the offline scenario review from audited daily observations and paired controls."""
import argparse
import csv
from datetime import date, timedelta
import json
import re
from pathlib import Path
from statistics import median

if __package__:
    from .scenario_mobilization import focus_date
else:
    from scenario_mobilization import focus_date

HERE = Path(__file__).resolve().parent
TAGS = ("RUS", "UKR")
PLANS = ("Полномасштабный", "Киев", "Полномасштабный Киев", "От границы до границы",
         "Новороссия", "Донбасс", "Правый берег", "Левый берег")
CHOICES = ("FULLBACK", "KIYEV", "KIYEVFULLBACK", "BORDER", "NOVOROS", "DONBASS", "DNEPRR", "DNEPRL")
DECISIONS = ("RUS_gp_SMO_full_scale_invasion", "RUS_gp_SMO_offensive_on_kyiv",
             "RUS_gp_SMO_concentrated_attack_on_kyiv", "RUS_gp_SMO_from_border_to_border",
             "RUS_gp_SMO_offensive_towards_novorossia", "RUS_gp_SMO_send_troops_to_the_republic_of_donbass",
             "RUS_rightbank_Dnieper", "RUS_leftbank_Dnieper")


def check_choice(code, log, option=None):
    if not 1 <= code <= len(CHOICES) or (option and CHOICES[code - 1] != option):
        raise ValueError(f"Expected {option}, observed {code}")
    decision = f"Decision {DECISIONS[code - 1]}: complete_effect"
    start = log.find(decision)
    if start < 0 or f"ES-PLAN RUS selected={code}" not in log[start:]:
        raise ValueError(f"Missing completed choice for {code}")
    if code in (7, 8) and "Decision RUS_gp_SMO_offensive_on_the_dnieper: complete_effect" not in log[:start]:
        raise ValueError("Missing parent decision")


def read(path):
    with path.open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def dated(values):
    dates = [date.fromisoformat(v["day"]) for v in values]
    if not values or dates != [dates[0] + timedelta(days=i) for i in range(len(values))]:
        raise ValueError("Incomplete or duplicated daily dates")
    return [v.isoformat() for v in dates]


def numbers(rows, field):
    return [int(float(r[field])) for r in rows]


def pct(n, d):
    return round(100 * n / d, 2) if d else None


def state_labels(mod):
    """Join a saved province ID to its displayed state without relying on province names."""
    source = mod / "localisation/russian/state_names_l_russian.yml"
    if not source.is_file():
        return {}
    labels = dict(re.findall(r'(?m)^\s*STATE_(\d+):\d*\s+"([^"]+)"', source.read_text(encoding="utf-8-sig")))
    locations = {}
    for state in (mod / "history/states").glob("*.txt"):
        body = re.sub(r"#.*", "", state.read_text(encoding="utf-8-sig", errors="replace"))
        number = re.search(r"\bid\s*=\s*(\d+)", body)
        provinces = re.search(r"\bprovinces\s*=\s*\{([^}]+)\}", body)
        if number and provinces and number[1] in labels:
            for key in re.findall(r"\d+", provinces[1]):
                locations[key] = labels[number[1]]
    return locations


class Review:
    def __init__(self, root):
        self.root = root
        self.metrics = root / "metrics"
        self.cache = {}
        self.labels = state_labels(root / "builds/v1")

    def rows(self, name, side):
        if name not in self.cache:
            self.cache[name] = read(self.metrics / (name + ".csv"))
        return [v for v in self.cache[name] if v["tag"] == side]

    def pair(self, a, b, side):
        records = [self.rows(label, side) for label in (a, b)]
        settings = [json.loads((self.metrics / (name + ".json")).read_text(encoding="utf-8"))
                    for name in (a, b)]
        seeds = [s.get("seed") for s in settings]
        if (not seeds[0] or seeds[0] != seeds[1] or
                settings[0]["exe"] != settings[1]["exe"] or
                dated(records[0]) != dated(records[1])):
            raise ValueError(f"Control mismatch: {a}, {b}")
        return records

    def city(self, name):
        rows = read(self.metrics / f"{name}-city.csv")
        if (len(rows) != 44 or rows[0]["day"] != "2022-02-24" or rows[-1]["day"] != "2022-04-08"
                or any(len(r["sha"]) != 64 for r in rows)):
            raise ValueError(f"Incomplete city control record: {name}")
        result = dict(dates=dated(rows), state=[r["state"] for r in rows], centre=[r["centre"] for r in rows])
        for key in ("RUS_city", "UKR_city", "RUS_centre", "UKR_centre", "RUS_control", "UKR_control",
                    "RUS_failure_of_SMO", "RUS_retreated_from_Kyiv", "north_initial", "north_retained",
                    "north_approach", "north_city", "north_west", "north_centre", "north_ever_city", "north_ever_centre"):
            result[key] = numbers(rows, key)
        for i in range(len(rows)):
            city = result["north_city"][i]
            located = city + result["north_approach"][i] + result["north_west"][i]
            if not (result["north_centre"][i] <= city <= result["RUS_city"][i]
                    and located <= result["north_retained"][i] <= result["north_initial"][0]):
                raise ValueError(f"Inconsistent cohort membership in {name} on {rows[i]['day']}")
        result["north_ids"] = [" ".join(item.partition("@")[0] for item in r["north_centre_ids"].split())
                               for r in rows]
        return result

    def opening(self, name, label):
        rows = [r for r in self.rows(name, "RUS") if "2022-02-24" <= r["day"] <= "2022-03-26"]
        if len(rows) != 31:
            raise ValueError(f"Missing opening dates in {name}")
        direct = [int(r["approach"]) + int(r["city"]) for r in rows]
        west = numbers(rows, "west")
        control = self.city(name)
        if control["north_initial"][0] != int(rows[0]["north_start"]):
            raise ValueError(f"Different starting cohorts in {name}")
        def describe(row):
            if "fc_target_ids" not in row:
                return None
            ids = row["fc_target_ids"].split()
            return ", ".join(f"{self.labels[n]} ({n})" if n in self.labels else n for n in ids)
        return dict(label=label, run=name, dates=dated(rows), direct=direct, west=west, city=numbers(rows, "city"),
                    control=control,
                    centre=numbers(rows, "att_centre"), battles=numbers(rows, "logged_centre"),
                    targets=[describe(r) for r in rows],
                    cityBattles=numbers(rows, "logged_city"), crimea=int(rows[0]["crimea"]),
                    north=int(rows[0]["north_start"]), share=pct(sum(direct), sum(direct) + sum(west)))

    def plan(self, name, expected=None):
        day = "2022-02-22"
        rows = [next(r for r in self.rows(name, side) if r["day"] == day) for side in TAGS]
        code = int(float(rows[0]["plan"]))
        log = (self.root / name / "game.log").read_text(encoding="utf-8", errors="replace")
        check_choice(code, log, expected)
        rus, ukr = rows
        north = int(ukr["city"]) + int(ukr["approach"])
        attacks, deployed = [], []
        for side in TAGS:
            days = [r for r in self.rows(name, side) if "2022-02-25" <= r["day"] <= "2022-03-05"]
            if len(dated(days)) != 9:
                raise ValueError(f"Incomplete post-opening observations: {name} {side}")
            last = days[-1]
            deployed.append([int(last["units"]), int(last["northwest"]), int(last["city"]) + int(last["approach"])] +
                            [int(last[k]) for k in ("west", "donbas", "south", "kharkiv", "sumy")])
            counts = [sum(numbers(days, k)) for k in ("att_west", "att_donbas", "att_south", "att_kharkiv", "att_sumy")]
            attacks.append([sum(numbers(days, "attack")), sum(numbers(days, "att_northwest")),
                            sum(numbers(days, "att_approach")) +
                            sum(numbers(days, "att_city")), *counts])
        return dict(label=PLANS[code - 1], code=code, run=name, attacks=attacks, deployed=deployed, values=[
            [int(rus[k]) for k in ("units", "west_start", "gomel", "crimea", "donbas", "belgorod", "kursk", "bryansk")],
            [int(ukr["units"]), int(ukr["northwest"]), north] + [int(ukr[k]) for k in ("south", "donbas", "kharkiv", "sumy", "east_bank")],
        ])

    def motion(self, a, b, label):
        result = dict(label=label, runs=[a, b])
        for side in TAGS:
            tabs = []
            for name, rows in zip((a, b), self.pair(a, b, side)):
                report = json.loads((self.root / name / "movement.json").read_text(encoding="utf-8"))
                stats = next(iter(report.values()))[side]
                days = stats["days"]
                dates = dated(rows)
                if dates != [date(*map(int, x["date"].split(".")[:3])).isoformat() for x in days]:
                    raise ValueError(f"Different motion timeline in {name}")
                open_tiles = [e["states"] for e in stats["exposed"] if e["states"][0] == "open"]
                def fraction(k, d):
                    return pct(sum(v[k] for v in days), sum(v[d] for v in days))
                tabs.append(dict(stable=[pct(v["stable_moves"], v["stable_pairs"]) for v in days],
                                 long=[pct(int(r["long_paths"]), int(r["out_of_combat"])) for r in rows],
                                 moved=fraction("stable_moves", "stable_pairs"),
                                 travel=pct(sum(numbers(rows, "long_paths")), sum(numbers(rows, "out_of_combat"))),
                                 dug=fraction("line_positive", "on_line"), cover=fraction("held", "positions"),
                                 closed=sum(s[1] == "covered" for s in open_tiles), opened=len(open_tiles),
                                 lost=sum(s[1] == "lost" for s in open_tiles),
                                 returns=sum(v["stable_returns"] for v in days)))
            result["dates"] = dates
            result[side] = tabs
        return result

    def comparison(self, a, b, label, side, fields):
        pair = self.pair(a, b, side)
        return dict(label=label, runs=[a, b], side=side, dates=dated(pair[0]),
                    series=[{k: numbers(rows, k) for k in fields} for rows in pair])

    def training(self, a, b, label, side):
        fields = ("converted", "training_lines", "converted_to_zero")
        if side == "RUS":
            fields += ("reserve_lines", "reserve_active")
        result = self.comparison(a, b, label, side, fields)
        result["same_queue"] = a == "roleNormal" and b == "roleHold"
        return result

    def recruitment(self, name, label, side):
        rows = [r for r in self.rows(name, side) if r["day"] >= "2022-02-24"]
        if not rows or not any(int(r["reserve_present"]) for r in rows):
            raise ValueError(f"Missing reserve template in {name}")
        keys = ("reserve_lines", "reserve_active", "reserve_conversions", "reserve_initial", "converted")
        events = []
        old = None
        for r in rows:
            current = (r["reserve_queue_ids"], r["reserve_ids"])
            if current != old and (any(current) or old):
                events.append([r["day"], int(r["reserve_lines"]), int(r["reserve_active"]),
                               r["reserve_first_ids"] or "—", int(r["reserve_conversions"])])
            old = current
        return dict(run=name, label=label, side=side, dates=dated(rows), flow=True, events=events,
                    **{k: numbers(rows, k) for k in keys})

    def wgn_start(self, name, label):
        rows = [r for r in self.rows(name, "WGN") if "2022-09-07" <= r["day"] <= "2022-10-07"]
        if len(rows) != 31:
            raise ValueError("Expected the complete September 7 to October 7 WGN timeline")
        keys = ("units", "attack", "defend", "att_donbas", "att_first", "att_second", "wgn_assigned",
                "wgn_front_orders", "es_ai_wgn_active", "stage")
        return dict(run=name, label=label, bookmark=True, dates=dated(rows), **{k: numbers(rows, k) for k in keys})

    def border(self, name, label):
        rows = read(self.metrics / (name + ".csv"))
        fields = ("occupied", "RUS_preexisting", "UKR_preexisting", "RUS_guards", "UKR_guards",
                  "RUS_defending", "RUS_watch", "RUS_reclaim", "UKR_managed")
        return dict(label=label, run=name, dates=dated(rows), **{k: numbers(rows, k) for k in fields})

    def decisions(self, name, label):
        path = self.root / "builds/v1/localisation/russian/decisions_l_russian.yml"
        labels = {}
        for key, title in re.findall(r'(?m)^\s*(\w+):\d*\s+"((?:\\.|[^"\\])*)"', path.read_text(encoding="utf-8-sig")):
            text = re.sub(r"§.|£\w+", "", title.replace(r'\"', '"')).strip()
            if not any(marker in text for marker in ("[", "$", "\\n")):
                labels[key] = text
        result = {}
        arrivals = {}
        for e in read(self.metrics / (name + "-decision-events.csv")):
            if e["state"] == "new_id":
                arrivals.setdefault(e["decision"], {}).setdefault(e["day"], []).append(
                    e["receiver"] + " " + e["unit"])
        for r in read(self.metrics / (name + "-decisions.csv")):
            key = r["decision"]
            kind = 1 if r["forced_by"] else 2 if int(r["mission"]) else 0
            groups = arrivals.get(key, {})
            if len({x for values in groups.values() for x in values}) != int(r["matched_ids"]):
                raise ValueError(f"Unmatched decision IDs for {key} in {name}")
            result.setdefault(r["tag"], []).append(dict(
                name=labels.get(key, key), key=key, kind=kind, first=r["first"], complete=int(r["completed"]),
                units=int(r["matched_ids"]), receiver=r["receivers"], logs=int(r["logs"]), arrivals=groups))
        if set(result) != {"RUS", "DPR", "LPR", "UKR", "WGN"}:
            raise ValueError(f"Incomplete decision inventory in {name}")
        return dict(run=name, label=label, choices=result)

    def supply(self, name, snapshots):
        rows = {r["day"]: r for r in read(self.metrics / (name + "-supply.csv"))
                if r["group"] == "all" and r["tag"] == "RUS"}
        for snap in snapshots:
            r = rows.get(snap["day"])
            if not r or r["sha"] != snap["sha"] or r["units"] != snap["units"]:
                raise ValueError(f"Unmatched supply data in {name}")
            snap["equipment_pending"] = int(r["infantry_equipment_requested"])
            snap["equipment_present"] = int(r["infantry_equipment_present"])

    def mobilization(self, a, b, label):
        pair = []
        baseline = None
        for name in (a, b):
            info = json.loads((self.metrics / (name + ".json")).read_text(encoding="utf8"))
            rows = read(self.metrics / (name + "-mob-weekly.csv"))
            snapshots = read(self.metrics / (name + "-mobilization.csv"))
            log = (self.metrics / (name + ".log")).read_text(encoding="utf8")
            days = [r["day"] for r in rows]
            if (not days or not info["seed"] or info["gaps"] or snapshots[-1]["sha"] != info["final"]
                    or any((date.fromisoformat(v) - date.fromisoformat(u)).days != 7 for u, v in zip(days, days[1:]))):
                raise ValueError(f"Incomplete mobilization series: {name}")
            key = (info["seed"], info["snapshot"], info["exe"], info["start"], info["end"], days)
            if baseline is not None and key != baseline:
                raise ValueError(f"Mobilization inputs differ: {a} vs {b}")
            baseline = key
            self.supply(name, snapshots)
            values = {k: [float(r[k]) for r in rows] for k in ("free", "deployed", "queued", "losses", "tempo")}
            pair.append(dict(**values, forced=focus_date(log, "RUS_forced_measures"),
                             law=focus_date(log, "RUS_amendments_to_the_Law_on_Mobilization"),
                             partial=focus_date(log, "RUS_begin_partial_mobilization"),
                             units=int(snapshots[-1]["units"]), cohort=max(numbers(snapshots, "first_units")),
                             pending=snapshots[-1]["equipment_pending"],
                             low=sum(v < 10 for v in values["free"])))
        return dict(label=label, dates=days, runs=[a, b], series=pair, final=info["end"])

    def annual_mobilization(self, groups):
        """Monthly medians for independent starts, kept separate from same-save comparisons."""
        dates = [date(2022, m, 1).isoformat() for m in range(3, 13)] + ["2023-01-01"]
        series, entries, runs = [], [], []
        controls = set()
        fields = ("units", "first_units", "es_ai_reserves", "deployed", "missing", "total_irrecoverable_loses_k",
                  "equipment_pending", "equipment_present")
        if len(groups) != 2 or any(len(g) != 3 for g in groups.values()):
            raise ValueError("Expected three independent runs of each of two builds")
        for version, names in groups.items():
            versions = set()
            values = []
            for name in names:
                report = json.loads((self.metrics / (name + ".json")).read_text(encoding="utf8"))
                controls.add((report["exe"], report["historical"], report["plan"], report["difficulty"]))
                versions.add(report["snapshot"])
                path = self.root / name
                days = read(path / "days.csv")
                hashes = {d["date"]: d["sha"] for d in days}
                rows = [d for d in read(self.metrics / (name + "-mobilization.csv")) if d["day"] in dates]
                if (name in runs or report["seed"] or report["overlay"] or report["gaps"]
                        or len(hashes) != 365 or report["start"] != "2022-01-02"
                        or [r["day"] for r in rows] != dates or rows[-1]["sha"] != report["final"]
                        or any(hashes.get(r["day"]) != r["sha"] for r in rows)):
                    raise ValueError(f"Unverified monthly comparison: {name}")
                self.supply(name, rows)
                log = (path / "game.log").read_text(encoding="utf-8-sig", errors="replace")
                entries.append(dict(run=name, version=version, units=int(rows[-1]["units"]),
                                    cohort=max(numbers(rows, "first_units")),
                                    forced=focus_date(log, "RUS_forced_measures"),
                                    law=focus_date(log, "RUS_amendments_to_the_Law_on_Mobilization"),
                                    partial=focus_date(log, "RUS_begin_partial_mobilization")))
                runs.append(name)
                values.append(rows)
            if len(versions) != 1:
                raise ValueError(f"Inconsistent inputs for {version}")
            series.append({key: [median(float(row[key]) for row in sample)
                                 for sample in zip(*values, strict=True)] for key in fields})
        if len(controls) != 1:
            raise ValueError("Different build, plan or difficulty in annual comparison")
        return dict(label="Январский старт · по три партии", dates=dates, runs=runs, labels=list(groups),
                    series=series, annual=True, entries=entries)

    def load(self, cfg):
        plans = cfg["plans"]
        choices = [self.plan(k, v) for k, v in plans.items()] if isinstance(plans, dict) else [self.plan(k) for k in plans]
        if isinstance(plans, dict) and sorted(i["code"] for i in choices) != list(range(1, 9)):
            raise ValueError("Provide a verified run for each operation")
        report = dict(openings=[self.opening(*e) for e in cfg["openings"]],
                      plans=sorted(choices, key=lambda q: q["code"]),
                      motion=[self.motion(*e) for e in cfg["motion"]],
                      border=[self.border(*e) for e in cfg["border"]],
                      training=[self.training(*e) for e in cfg["training"]],
                      industry=[self.comparison(*e, ("mil_active", "el_factories", "el_missing"))
                                for e in cfg["industry"]],
                      wgn=[self.comparison(*e, "WGN", ("units", "attack", "donbas", "att_donbas", "first",
                                                       "second", "att_first", "att_second", "stage", "wgn_assigned", "defend"))
                           for e in cfg["wgn"]])
        report["training"].extend(self.recruitment(*e) for e in cfg.get("recruitment", ()))
        report["wgn"] = [self.wgn_start(*e) for e in cfg.get("wgn_campaign", ())] + report["wgn"]
        report["decisions"] = [self.decisions(*e) for e in cfg["decisions"]]
        if cfg.get("mobilization"):
            report["mobilization"] = [self.mobilization(*e) for e in cfg["mobilization"]]
        if cfg.get("annual_mobilization"):
            report.setdefault("mobilization", []).insert(0, self.annual_mobilization(cfg["annual_mobilization"]))
        if any(not items for items in report.values()):
            raise ValueError("No data in one of the views")
        return report


def build(root, dest, config):
    payload = Review(root).load(json.loads(config.read_text(encoding="utf-8")))
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    template = (HERE / "scenario_view.html").read_text(encoding="utf-8")
    if template.count("<!-- SCENARIO_DATA -->") != 1:
        raise ValueError("The review needs exactly one data slot")
    dest.parent.mkdir(exist_ok=True, parents=True)
    dest.write_text(template.replace("<!-- SCENARIO_DATA -->", encoded), encoding="utf-8")
    print(dest, dest.stat().st_size, "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--config", type=Path, default=HERE / "scenario_view.json")
    args = parser.parse_args()
    build(args.root, args.out, args.config)
