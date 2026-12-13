"""Pack verified AI Lab comparisons, including controlled script versions, without save files."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

if __package__:
    from .annual import AI, REPO
    from .annual_report import report as annual_report
    from .scenario_audit import digest, verify
else:
    from annual import AI, REPO
    from annual_report import report as annual_report
    from scenario_audit import digest, verify


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")


def check_archive(path):
    with zipfile.ZipFile(path) as archive:
        lines = archive.read("SHA256SUMS").decode("utf-8").splitlines()
        expected = {name: checksum for checksum, name in (line.split("  ", 1) for line in lines)}
        if (len(expected) != len(lines) or "SHA256SUMS" in expected or
                len(archive.namelist()) != len(expected) + 1 or
                set(archive.namelist()) != set(expected) | {"SHA256SUMS"}):
            raise ValueError("Archive inventory mismatch")
        for name, checksum in expected.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != checksum:
                raise ValueError(f"Hash mismatch: {name}")
    return expected


def build(root, previous, runs, out):
    metrics = root / "metrics"
    seen = {}
    contents = set()
    index = {}
    snapshots = {}
    if len(set(runs)) != len(runs):
        raise ValueError("Repeated run in bundle")
    out.parent.mkdir(exist_ok=True, parents=True)
    temp = out.with_suffix(".zip.partial")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=7) as bundle:
        def add(name, data):
            if name in seen:
                raise ValueError(name)
            bundle.writestr(name, data)
            seen[name] = hashlib.sha256(data).hexdigest()

        add("README.md", (REPO / "docs/ai/scenario-evidence.md").read_bytes())
        for name in ("scenarios.md", "scenario-results.md", "scenario-review.html", "formation-decisions.md", "template-selection.md",
                     "positions.md", "adaptive.md", "annual-method.md", "annual-results.md", "annual-review.html"):
            add("docs/ai/" + name, (REPO / "docs/ai" / name).read_bytes())
        for name in ("scenario_view.json", "scenario_metrics.py", "scenario_audit.py", "scenario_runs.py",
                     "scenario_checks.py", "scenario_supply.py", "scenario_cohorts.py", "scenario_mobilization.py", "scenario_decisions.py", "scenario_view.py", "scenario_view.html", "scenario_routes.py",
                     "annual.py", "annual_metrics.py", "annual_events.py", "annual_report.py",
                     "scenario_evidence.py", "annual_view.py", "annual_view.html"):
            add("tools/ai_lab/experiments/" + name, Path(__file__).with_name(name).read_bytes())
        for rel in ("position-study/ai-position-evidence.txt", "position-study/ally-front-evidence.txt",
                    "template-study/evidence.txt",
                    "template-study/template-study.md"):
            add(rel, (root / rel).read_bytes())
        for name in runs:
            folder = root / name
            if not folder.exists():
                folder = previous / name
            report, trace = verify(folder)
            settings = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
            base = folder.parent / "builds" / settings["variant"]
            if base not in snapshots:
                snapshots[base] = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))["files"]
            paths = {}
            for rel in sorted(set(AI) | set(report["overlay"])):
                overridden = rel in report["overlay"]
                path = (folder / "overlay" if overridden else base) / rel
                expected = report["overlay"].get(rel) if overridden else snapshots[base].get(rel)
                if expected is None:
                    continue
                if digest(path) != expected:
                    raise ValueError(f"Changed input: {path}")
                ref = f"scripts/{expected}{path.suffix}"
                if ref not in contents:
                    add(ref, path.read_bytes())
                    contents.add(ref)
                paths[rel] = ref
            index[name] = dict(files=paths, seed=report["seed"], start=report["start"], end=report["end"],
                               series="scenario" if folder.parent == root else "annual",
                               variant=settings["variant"], cadence=report["cadence"],
                               frames=report["count"], gaps=report["gaps"],
                               warnings=len(report["relevant_errors"]), snapshot=report["snapshot"],
                               final=report["final"])
            add(f"runs/{name}/verification.json", encode(report))
            if (folder / "frames.sha256").is_file():
                add(f"runs/{name}/frames.sha256", (folder / "frames.sha256").read_bytes())
            add(f"runs/{name}/decisions.log", ("\n".join(trace) + "\n").encode("utf-8"))
            if report["end"] == "2023-01-01" and not report["seed"] and report["count"] >= 360:
                summary = annual_report(folder)
                if summary["final_sha"] != report["final"] or len(summary["missing"]) != report["gaps"]:
                    raise ValueError(f"Unverified yearly series for {name}")
                add(f"runs/{name}/year.json", encode(summary))
                for yearly in ("days.csv", "outcomes.csv", "changes.json"):
                    add(f"runs/{name}/annual/{yearly}", (folder / yearly).read_bytes())
                # Early full calendars did not write a separate empty gap list.
                # Include it only after checking the raw and annual frame counts.
                if report["count"] + len(summary["missing"]) != 365:
                    raise ValueError(f"Incomplete annual frame inventory for {name}")
                add(f"runs/{name}/annual/gaps.json", encode(summary["missing"]))
            elif report["seed"] and (folder / "outcomes.csv").is_file():
                for filename in ("days.csv", "outcomes.csv", "gaps.json"):
                    add(f"runs/{name}/continuation/{filename}", (folder / filename).read_bytes())
            data = (metrics / f"{name}.csv").read_bytes()
            rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
            if (len(rows) != report["count"] * 3 or rows[-1]["day"] != report["end"]
                    or rows[0]["day"] != report["start"]
                    or any({r["tag"] for r in rows[i:i+3]} != {"RUS", "UKR", "WGN"} or
                           len({r["day"] for r in rows[i:i+3]}) != 1
                           for i in range(0, len(rows), 3))):
                raise ValueError(f"Metrics out of date for {name}")
            add(f"runs/{name}/daily.csv", data)
            if (folder / "movement.json").is_file():
                add(f"runs/{name}/movement.json", (folder / "movement.json").read_bytes())
            for tail in ("mobilization", "mob-entry", "mob-weekly", "decisions", "decision-events", "eligibility", "cohort", "supply", "monthly-status"):
                special = metrics / f"{name}-{tail}.csv"
                if special.is_file():
                    add(f"runs/{name}/{tail}.csv", special.read_bytes())
            city = metrics / f"{name}-city.csv"
            if city.is_file():
                add(f"runs/{name}/city.csv", city.read_bytes())
            weekly = metrics / f"{name}-weekly.csv"
            if weekly.is_file():
                add(f"runs/{name}/weekly.csv", weekly.read_bytes())
            routes = metrics / f"{name}-routes.csv"
            if routes.is_file():
                add(f"runs/{name}/routes.csv", routes.read_bytes())
        for path in sorted(metrics.glob("kursk-*.csv")):
            sources = {r["run"] for r in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))}
            if sources and sources.issubset(index):
                add("border/" + path.name, path.read_bytes())
        add("inputs.json", encode(index))
        catalog = io.StringIO(newline="")
        rows = [dict(run=label, **{k: v for k, v in entry.items() if k != "files"}) for label, entry in index.items()]
        output = csv.DictWriter(catalog, fieldnames=rows[0].keys())
        output.writeheader()
        output.writerows(rows)
        add("runs.csv", catalog.getvalue().encode("utf-8-sig"))
        bundle.writestr("SHA256SUMS", "".join(f"{h}  {n}\n" for n, h in sorted(seen.items())).encode("utf-8"))
    if check_archive(temp) != seen:
        raise ValueError("Archive manifest changed")
    temp.replace(out)
    print(f"{len(index)} runs, {len(seen)} verified entries, {out.stat().st_size} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("previous", type=Path)
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    build(args.root, args.previous, args.runs, args.out or args.root / "scenario-evidence.zip")
