"""Build a portable, read-only comparison from the verified local_review outputs."""
import argparse
import csv
import json
from datetime import date, timedelta
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.local_review import SIDES, observed_days, read, review_start, training_weeks
from experiments.scenario_audit import verify


DAILY = ("phase", "attack", "defend", "fresh", "failed_loss", "attack_loss", "repelled", "logged",
         "repeat", "land", "reserve_lines", "reserve_active", "dated", "fc_targets")
MONTHLY = ("phase", "army", "cap", "reserve_lines", "reserve_active", "total")


def reviews(log, pulse=False):
    """The decision at 07:00 or 20:00 first shows up in the next 02:00 save."""
    result = {}
    lessons = {}
    for line in log.splitlines():
        m = re.search(r"\[(\d{4}\.\d+\.\d+)\.(\d+)\]: [^\[]*?ES-(COST|LESSON) (RUS|UKR)\b(.*)", line)
        if not m:
            continue
        decision = date(*map(int, m[1].split(".")))
        d = decision + timedelta(days=not pulse and int(m[2]) > 2)
        key = m[4], str(d)
        if m[3] == "LESSON":
            event = lessons.setdefault(key, {})
            sector = re.search(r"sector=(south|east|north) repeat=([01]) days=(\d+)", m[5])
            if sector:
                event.setdefault("pauses", []).append([sector[1], int(sector[2]), int(sector[3])])
            elif "return=careful after_recovery" in m[5]:
                event["careful"] = True
            else:
                raise ValueError(f"Unrecognized response: {line}")
            continue
        if key in result:
            raise ValueError(f"Two complete reviews at {key}")
        fields = dict(re.findall(r"(\w+)=(-?[\d.]+)", m[5]))
        result[key] = {name: float(fields[name]) for name in (
            "off", "def", "strain", "cost", "wins", "lost", "bad", "memory", "status", "days", "delta")}
        result[key].update(day=str(decision), hour=int(m[2]))
    for key, event in lessons.items():
        if key not in result:
            raise ValueError(f"Missing cost review for a response at {key}")
        result[key].update(event)
    return result


def series(folder, pulse=False):
    report, _ = verify(folder)
    saved = json.loads(read(folder / "local.json"))
    if (report["gaps"] or saved["final"] != report["final"] or saved["snapshot"] != report["snapshot"]
            or not report["historical"] or report["difficulty"] != "normal"
            or report["relevant_errors"]):
        raise ValueError(f"Needs review: {folder.name}")
    log = read(folder / "game.log")
    start, entries, _ = review_start(log)
    monthly = report["cadence"] == "monthly"
    if pulse and not monthly:
        raise ValueError("Expected a lite_monthly log")
    columns = MONTHLY if monthly else DAILY
    events = reviews(log, pulse) if pulse or not monthly else {}
    path = folder / ("roster.csv" if monthly else "local.csv")
    result = {t: {} for t in SIDES}
    checksums = {}
    with path.open(encoding="utf8") as f:
        for row in csv.DictReader(f):
            tag, day = row["tag"], row["day"]
            if day in result[tag]:
                raise ValueError(f"Duplicate {tag} {day}")
            if checksums.setdefault(day, row["sha"]) != row["sha"]:
                raise ValueError(f"Mismatched snapshots for {day}")
            item = {k: int(float(row[k])) if row[k] else None for k in columns}
            event = events.get((tag, day))
            if event:
                item["review"] = event
            result[tag][day] = item
    if (set(result["RUS"]) != set(result["UKR"]) or len(result["RUS"]) != report["count"]
            or checksums.get(report["end"]) != report["final"]):
        raise ValueError(f"Incomplete observations: {path}")
    if pulse:
        result = {t: {} for t in SIDES}
        for row in observed_days(log, start, date.fromisoformat(report["end"])):
            tag, day = row["tag"], row["day"]
            result[tag][day] = dict(phase=int(row["phase"]), attack=int(row["off"]), defend=int(row["def"]),
                                    army=int(row["divs"]), loss=float(row["loss"]), mp=float(row["mp"]),
                                    queue=int(row["queue"]), review=events.get((tag, day)))
        for week in training_weeks(log):
            entry = result[week["tag"]].get(week["day"])
            if entry is not None:
                entry["training"] = week
    return dict(id=folder.name, build=json.loads(read(folder / "settings.json"))["variant"],
                seed=report["seed"], startup=entries, observations=result, monthly=monthly, pulse=pulse)


def compare(title, left, right):
    if left["monthly"] != right["monthly"] or left.get("pulse") != right.get("pulse"):
        raise ValueError("Incompatible sampling")
    if left["seed"] != right["seed"]:
        raise ValueError("Different seeds for a continuation")
    days = sorted(set.intersection(*(set(data) for run in (left, right)
                                     for data in run["observations"].values())))
    if not days:
        raise ValueError("No common days")
    label, _, note = title.partition("|")
    return dict(title=label, note=note, a=left["id"], b=right["id"], days=days)


def recipe(text):
    """Read only comparison names from a previous report, without running its JavaScript."""
    marker = '<script type="application/json" id="pack">'
    if text.count(marker) != 1:
        raise ValueError("Expected one comparison data block")
    pack = json.loads(text.split(marker, 1)[1].split("</script>", 1)[0])
    pairs, pulses = [], []
    for item in pack["pairs"]:
        a, b = (pack["runs"][item[key]] for key in ("a", "b"))
        if a["pulse"] != b["pulse"]:
            raise ValueError("Inconsistent sample types")
        selected = pulses if a["pulse"] else pairs
        selected.append((item["title"] + "|" + item["note"], a["id"], b["id"]))
    return pairs, pulses


def build(root, cases, out, pulses=()):
    runs = {}
    pairs = []
    for i, (title, left, right) in enumerate([*cases, *pulses]):
        pulse = i >= len(cases)
        suffix = "_pulse" if pulse else ""
        for label in (left, right):
            if not re.fullmatch(r"[A-Za-z0-9_]+", label):
                raise ValueError(label)
            if label + suffix not in runs:
                runs[label + suffix] = series(root / label, pulse)
            elif runs[label + suffix]["id"] != label:
                raise ValueError(f"Run identifier already used for daily counters: {label}")
        pairs.append(dict(compare(title, runs[left + suffix], runs[right + suffix]),
                          a=left + suffix, b=right + suffix))
    if not pairs:
        raise ValueError("No comparisons")
    text = json.dumps(dict(pairs=pairs, runs=runs), ensure_ascii=False, separators=(",", ":"))
    template = read(Path(__file__).with_suffix(".html"))
    if template.count("<!--DATA-->") != 1:
        raise ValueError("Missing data slot")
    out.write_bytes(template.replace("<!--DATA-->", text.replace("<", "\\u003c")).encode("utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--pair", action="append", nargs=3, metavar=("TITLE", "A", "B"), default=[])
    parser.add_argument("--pulse", action="append", nargs=3, metavar=("TITLE", "A", "B"), default=[])
    parser.add_argument("--from-report", type=Path, help="Reuse the list of comparisons, read new measurements from root")
    args = parser.parse_args()
    if args.from_report:
        if args.pair or args.pulse:
            parser.error("Choose a prior report or explicit pair / pulse arguments")
        args.pair, args.pulse = recipe(read(args.from_report))
    build(args.root, args.pair, args.out, args.pulse)
