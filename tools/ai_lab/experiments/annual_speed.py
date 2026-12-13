"""Time equivalent July continuations without touching the regular player profile."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re

from annual import LAB, name, run, sha
from annual_metrics import saves, section
from annual_report import read_csv
from series import queue_lock


def measure(folder, seed_sha):
    r=json.loads((folder/"receipt.json").read_text(encoding="utf-8-sig"))
    seconds=(datetime.fromisoformat(r["finished_at"])-datetime.fromisoformat(r["started_at"])).total_seconds()
    log=(folder/"game.log").read_text(encoding="utf-8",errors="replace")
    saved=saves(folder)
    ts,last=saved[-1]
    assert r["status"]=="captured" and r["isolated_system_log"]
    assert ts==r["observed_date"] and sha(last)==r["snapshot_sha256"]
    assert ts.startswith("2022.8.1.") and seed_sha==r["probe"]["seed_sha256"]
    raw=last.read_bytes()
    current={}
    for tag in ("RUS","UKR"):
        c=section(raw,tag.encode(),1,raw.index(b"\ncountries={"))
        v=section(c,b"variables",2)
        m=re.search(rb"\n\t\t\tes_ai_war_days=(\d+)",v)
        if not m:
            raise ValueError(f"Scripted AI not running for {tag}")
        current[tag]=int(m[1])
    err=(folder/"error.log").read_text(encoding="utf8",errors="replace")
    if re.search(r"ES_adaptive_ai|es_ai_\w+",err,re.I):
        raise ValueError("Errors in adaptive AI in "+str(folder))
    launches=re.findall(r'(?m)^\[(\d+:\d+:\d+)\]\[2022\.0?7\.11\.\d+\]: End RestoreDeviceObjects',log)
    after=None
    if launches:
        mark=datetime.strptime(launches[-1],"%H:%M:%S")
        finish=datetime.fromisoformat(r["finished_at"])
        after=round((finish.replace(tzinfo=None)-mark.replace(year=finish.year,month=finish.month,day=finish.day)).seconds,1)
    return dict(preset=json.loads((folder/"settings.json").read_text())["preset"],
        total=round(seconds,2),after_restore=after,frames=len(saved),end=ts,
        size_mb=round(sum(p.stat().st_size for _,p in saved)/1e6,1),war_days=current,
        console="AI_LAB_HOUR_" in log,seed=seed_sha,final=r["snapshot_sha256"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--source",type=name,default="oldb")
    parser.add_argument("--version",type=name,default="v3")
    parser.add_argument("--prefix",type=name,default="speed")
    parser.add_argument("--modes",nargs="+",choices=("normal","fast","monthly","sparse","forward"),
                        default=["normal","fast","sparse"])
    args=parser.parse_args()
    root=args.root.resolve()
    cfg=json.loads((LAB/"series.json").read_text(encoding="utf8"))
    seed=root/args.source/"saves/2022.7.11.2.hoi4"
    seed_sha=sha(seed)
    assert seed_sha==next(r["sha"] for r in read_csv(root/args.source/"days.csv") if r["date"]=="2022-07-11")
    stats=[]
    with queue_lock():
        for preset in args.modes:
            key=f"{args.prefix}_{preset}"
            dest=root/key
            if not dest.exists():
                run(root,cfg,args.version,key,"2022.8.1",seed,preset,timeout=360)
            stats.append(measure(dest,seed_sha))
            print(stats[-1],flush=True)
            (root/f"{args.prefix}.json").write_text(json.dumps(stats,indent=2),encoding="utf8")


if __name__=="__main__":
    main()
