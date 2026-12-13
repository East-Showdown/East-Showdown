"""Losslessly pack only verified AI Lab year autosaves. Keep month starts as playable files."""
import argparse
import csv
from datetime import date, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import shutil


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def pack_verified(path, expected):
    packed = path.with_suffix(".hoi4.gz")
    tmp = packed.with_suffix(".gz.partial")
    if path.resolve(strict=True) != path or packed.exists():
        raise ValueError(f"Ambiguous input {path}")
    with path.open("rb") as data, gzip.open(tmp, "xb", compresslevel=1) as gz:
        shutil.copyfileobj(data, gz, 1024 * 1024)
    with gzip.open(tmp, "rb") as gz:
        if digest(gz) != expected:
            raise ValueError(f"Compression round trip failed {path}")
    tmp.rename(packed)
    saved = path.stat().st_size - packed.stat().st_size
    with path.open("rb") as original:
        if digest(original) != expected:
            raise ValueError(f"Input modified during packing {path}")
    # Only release the uncompressed duplicate of the verified test autosave.
    path.unlink()
    return saved


def compact_scenario(run):
    from scenario_audit import verify
    from annual_metrics import saves, payload, stamp

    run = run.absolute()
    folder = run / "saves"
    if folder.resolve(strict=True) != folder or run.resolve(strict=True) != run:
        raise ValueError("Refusing a redirected archive")
    cfg = json.loads((run / "settings.json").read_text(encoding="utf-8"))
    report, _ = verify(run)
    if (not cfg.get("east_showdown") or cfg.get("mode") != "series" or
            not Path(cfg["profile"]).name.startswith("ESYear")):
        raise ValueError(f"Not an isolated scenario test: {run}")
    with (run.parent / "metrics" / (run.name + ".csv")).open(encoding="utf-8-sig") as stream:
        dates = [row["day"] for row in csv.DictReader(stream) if row["tag"] == "RUS"]
    series = saves(run)
    if dates != [date(*stamp(ts)[:3]).isoformat() for ts, _ in series]:
        raise ValueError(f"Missing scenario observations in {run}")
    # Branch points are direct inputs to matched comparisons. Leave them
    # playable even if a continuation starts in the middle of a month.
    seeds = set()
    for filename in run.parent.glob("*/settings.json"):
        seeds.add(json.loads(filename.read_text(encoding="utf-8-sig")).get("seed_sha256"))
    total = 0
    hashes = {}
    for ts, path in series:
        raw, actual, checksum = payload(path)
        if actual != ts:
            raise ValueError(path)
        hashes[ts] = checksum
        del raw
        if (path.suffix == ".hoi4" and ts not in (series[0][0], series[-1][0])
                and stamp(ts)[2] != 1 and ts != "2022.2.24.2" and checksum not in seeds):
            total += pack_verified(path, checksum)
    if hashes[series[-1][0]] != report["final"]:
        raise ValueError("Final hash mismatch")
    (run / "frames.sha256").write_text("".join(f"{h}  {ts}.hoi4\n" for ts, h in hashes.items()), encoding="utf-8")
    print(run.name, len(hashes), "verified", round(total / 1e9, 2), "GB saved", flush=True)


def compact(run):
    run = run.resolve(strict=True)
    src = run / "saves"
    if src.resolve() != src:
        raise ValueError("Do not archive a redirected directory")
    settings = json.loads((run / "settings.json").read_text())
    receipt = json.loads((run / "receipt.json").read_text(encoding="utf-8-sig"))
    with (run / "days.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    gaps = json.loads((run/"gaps.json").read_text()) if (run/"gaps.json").exists() else []
    if (not settings.get("east_showdown") or settings.get("mode") != "series" or
            receipt.get("status") != "captured" or not receipt.get("isolated_system_log") or
            len(rows)+len(gaps) != 365 or rows[-1]["sha"] != receipt["snapshot_sha256"] or
            not (run / "outcomes.csv").is_file()):
        raise ValueError(f"Unverified annual run {run}")
    saved = 0
    days = [i for i in range(1,366) if str(date(2022,1,1)+timedelta(i)) not in gaps]
    for i, record in zip(days,rows,strict=True):
        day = date(2022, 1, 1) + timedelta(i)
        if record["date"] != str(day) or record["hour"] != "2":
            raise ValueError(f"Unexpected date for {run}")
        if day.day == 1 or i == 1 or (day.month,day.day) in ((2,24),(3,26),(4,10),(7,11),(9,15),(11,15)):
            continue
        path = src / f"{day.year}.{day.month}.{day.day}.2.hoi4"
        packed = path.with_suffix(".hoi4.gz")
        if not path.exists() and packed.is_file():
            continue
        saved += pack_verified(path, record["sha"])
    print(run.name,round(saved/1e9,2),"GB saved",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs",nargs="+",type=Path)
    parser.add_argument("--scenario", action="store_true", help="Pack a completed, audited scenario experiment")
    args = parser.parse_args()
    for folder in args.runs:
        (compact_scenario if args.scenario else compact)(folder)
