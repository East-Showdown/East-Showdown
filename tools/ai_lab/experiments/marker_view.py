"""Build a standalone comparison of marker.csv tables, with no game assets or save files."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path


ES = {"A": "Исходный ИИ", "B": "Метки 0,01", "C": "Резервы", "D": "Резервы и метки 0,01",
      "E": "Только охрана укреплений", "F": "Резервы и охрана укреплений",
      "Full": "Резервы и метки уровня 1", "Land": "Резервы и обычные укрепления"}
WA = {"WA": "Исходный ИИ", "WB": "Метки мода", "WC": "Резервы", "WD2": "Резервы и метки мода",
      "WL": "Резервы и обычные укрепления"}
FIELDS = ("built", "assigned", "stopped", "at_vp", "exact", "moving_to", "passing", "fort_order")


def read(path):
    return path.read_text(encoding="utf-8-sig")


def series(root, labels):
    cases = []
    signature = None
    for key, title in labels.items():
        folder = root / key
        receipt = json.loads(read(folder / "receipt.json"))
        settings = json.loads(read(folder / "settings.json"))
        measurements = json.loads(read(folder / "marker.json"))
        verified = measurements.get("verified", measurements)
        if (receipt["status"] != "captured" or not receipt["isolated_system_log"]
                or not verified["seed"] or verified["seed"] != settings["seed_sha256"]
                or receipt["snapshot_sha256"] != verified.get("final", verified.get("sha"))):
            raise ValueError(f"Unverified run: {key}")
        samples, checksums = {}, {}
        with (folder / "marker.csv").open(encoding="utf8", newline="") as stream:
            for row in csv.DictReader(stream):
                y, m, d, h = map(int, row["day"].split("."))
                day = date(y, m, d)
                site = row["tag"], int(row["state"]), int(row["pin"])
                frame = samples.setdefault(day, {})
                if (row["run"] != key or h != 2 or site in frame
                        or checksums.setdefault(day, row["sha"]) != row["sha"]):
                    raise ValueError(f"Invalid observation: {key} {site} {day}")
                frame[site] = [int(row[k]) for k in FIELDS]
        dates = sorted(samples)
        sites = sorted(samples[dates[0]])
        if (len(dates) != 21 or len(dates) != (dates[-1] - dates[0]).days + 1
                or any(sorted(frame) != sites for frame in samples.values())
                or checksums[dates[-1]] != receipt["snapshot_sha256"]):
            raise ValueError(f"Incomplete timeline: {key}")
        ident = (verified["seed"], receipt["executable_sha256"], settings.get("snapshot"),
                 settings.get("inputs"), dates, sites)
        if signature is not None and ident != signature:
            raise ValueError("The comparisons require identical starting saves, versions, dates and sites")
        signature = ident
        cases.append(dict(name=key, title=title,
                          rows=[[samples[dt][site] for site in sites] for dt in dates]))
    return dict(sites=sites, days=[str(d) for d in dates], cases=cases)


def build(root, out):
    pack = dict(fields=FIELDS, es=series(root, ES), wa=series(root, WA))
    data = json.dumps(pack, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = read(Path(__file__).with_suffix(".html"))
    if template.count("<!--DATA-->") != 1:
        raise ValueError("Missing report data slot")
    out.write_bytes(template.replace("<!--DATA-->", data).encode("utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.root, args.out)
