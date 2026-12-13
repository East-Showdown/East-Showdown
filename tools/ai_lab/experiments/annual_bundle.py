"""Package the comparison evidence, without private profiles, account fields or game binaries."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

from annual import AI, REPO, sha
from annual_report import export, save, rows_of


def evidence(root, runs, out, tests=()):
    items = export(root, runs)
    save(root, items)
    variants = sorted({x["variant"] for x in items})
    builds = root / "builds"
    baseline = json.loads((builds / "v1.json").read_text(encoding="utf-8"))["files"]
    common = {f: digest for f, digest in baseline.items() if f not in AI}
    hashes = {}
    out.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=8) as z:
        def add(key, value):
            data = value.read_bytes() if isinstance(value,Path) else value.encode("utf-8")
            hashes[key] = hashlib.sha256(data).hexdigest()
            z.writestr(key,data)

        add("method.md", REPO / "docs/ai/annual-method.md")
        add("periods.csv", root / "periods.csv")
        add("summary.json", root / "summary.json")
        add("builds/shared.sha256", "".join(f"{digest}  {f}\n" for f,digest in sorted(common.items())))
        for name in variants:
            manifest = builds / f"{name}.json"
            hashes_by_file = json.loads(manifest.read_text(encoding="utf-8"))["files"]
            if {k:v for k,v in hashes_by_file.items() if k not in AI} != common:
                raise ValueError(f"Change outside controlled files in {name}")
            add(f"builds/{name}/manifest.json",manifest)
            for rel in AI:
                if rel not in hashes_by_file:
                    continue
                p = builds / name / rel
                if sha(p)!=hashes_by_file[rel]:
                    raise ValueError(f"AI snapshot changed: {p}")
                add(f"builds/{name}/"+rel,p)
        for r in items:
            folder = root / r["id"]
            if sha(builds / (r["variant"]+".json")) != r["snapshot"]:
                raise ValueError("Build mismatch")
            days = rows_of(folder)
            checks = [(d["date"],d["UKR_land"],d["RUS_attacking"],d["UKR_attacking"],
                       d["RUS_total"],d["UKR_total"]) for d in days]
            add(f"{folder.name}/trajectory.sha256",
                hashlib.sha256(json.dumps(checks).encode()).hexdigest()+"\n")
            for key in ("days.csv","outcomes.csv","battles.csv","receipt.json","changes.json"):
                add(f"{folder.name}/{key}",folder/key)
            log = (folder/"game.log").read_text(encoding="utf-8",errors="replace")
            select = [line for line in log.splitlines()
                      if re.search(r"ES-AI |rus\.(?:158|11|157|1)\.[ab] executed|ai_technical\.[12]|Start-date:|SMO_\w+_timeout:",line)]
            add(f"{folder.name}/transitions.log","\n".join(select)+"\n")
        for table in sorted(root.glob("branches-*.csv")):
            add("branches/"+table.name,table)
        for folder in sorted(root.glob("from*_*_*")):
            if not (folder/"outcomes.csv").is_file():
                continue
            for k in ("days.csv","outcomes.csv","receipt.json"):
                add(f"branches/{folder.name}/{k}",folder/k)
            lines=(folder/"game.log").read_text(encoding="utf8",errors="replace").splitlines()
            selected = [line for line in lines if re.search("ES-OBS |ES-AI |Start-date:|AI_LAB_HOUR_",line)]
            add(f"branches/{folder.name}/signals.log","\n".join(selected)+"\n")
        for f in ("speed.json","render2.json"):
            if (root/f).is_file():
                add("speed/"+f,root/f)
        for test in tests:
            receipt=json.loads((test/"probe-result.json").read_text(encoding="utf-8-sig"))
            if receipt["status"]!="captured" or not receipt["isolated_system_log"]:
                raise ValueError(f"Not a completed test: {test}")
            lines=(test/"logs/game.log").read_text(encoding="utf8",errors="replace").splitlines()
            selected=[line for line in lines if re.search("ES-TEST |ES-CONTROL |ES-CHECK ",line)]
            if not selected:
                raise ValueError("Missing native checks")
            add(f"checks/{test.name}/observations.log","\n".join(selected)+"\n")
            add(f"checks/{test.name}/receipt.json",test/"probe-result.json")
            add(f"checks/{test.name}/overlay.txt",test/"mod/ai_lab_probe/common/on_actions/zz_es_tests.txt")
        add("SHA256SUMS","".join(f"{digest}  {key}\n" for key,digest in hashes.items()))
    with zipfile.ZipFile(out) as z:
        if z.testzip() is not None:
            raise ValueError("Corrupt comparison package")
    print(out,out.stat().st_size)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("runs",nargs="+")
    parser.add_argument("--tests",nargs="*",type=Path,default=[])
    args=parser.parse_args()
    evidence(args.root,args.runs,args.output,args.tests)
