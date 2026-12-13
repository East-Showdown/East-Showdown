"""Continue the same saves under multiple AI versions. Never change the source save."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path
import re
from statistics import mean

from annual import LAB, name, run, sha
from annual_metrics import get_map, analyze
from annual_events import audit
from annual_report import read_csv, frac
from series import queue_lock

def dotted(day):
    return f"{day.year}.{day.month}.{day.day}"


def branch_id(source, version, day):
    return name(f"from{day.month:02d}{day.day:02d}_{source}_{version}")


def logged_activity(folder,day,end):
    raw=(folder/"game.log").read_text(encoding="utf8",errors="replace")
    activity={"RUS":{},"UKR":{}}
    for stamp,tag,off,defending,count in re.findall(
            r"\[([\d.]+)\]: ES-OBS (RUS|UKR) off=(\d+) def=(\d+) all=(\d+)",raw):
        dt=date(*map(int,stamp.split(".")[:3]))
        if day<=dt<end:
            if dt in activity[tag]:
                raise ValueError(f"Duplicate observation: {tag} {dt}")
            activity[tag][dt]=int(off)
    if any(len(s)!=(end-day).days for s in activity.values()):
        raise ValueError(f"Incomplete daily counters for {folder}")
    return activity


def execute(root, sources, versions, day, end, preset):
    cfg = json.loads((LAB / "series.json").read_text(encoding="utf-8"))
    geography = get_map(root)
    for source in sources:
        save = root / source / "saves" / (dotted(day)+".2.hoi4")
        start = next(row for row in read_csv(root / source / "days.csv") if row["date"] == str(day))
        if sha(save) != start["sha"]:
            raise ValueError("Wrong source save")
        for v in versions:
            key = branch_id(source,v,day)
            dst = root / key
            if not dst.exists():
                run(root,cfg,v,key,dotted(end),save,preset)
            if json.loads((dst/"settings.json").read_text(encoding="utf-8")).get("preset","normal")!=preset:
                raise ValueError("Cannot mix rendering presets in a comparison")
            receipt = json.loads((dst / "receipt.json").read_text(encoding="utf-8-sig"))
            if (receipt["probe"]["seed_sha256"] != start["sha"] or receipt["probe"]["variant"]!=v or
                receipt["status"]!="captured" or receipt["requested_day"]!=dotted(end)):
                raise ValueError(f"Unexpected trial receipt: {key}")
            if not (dst / "gaps.json").exists():
                analyze(dst,geography)
                audit(dst,geography)


def compare(root,sources,versions,day,end,preset="normal"):
    results=[]
    for source in sources:
        start = next(row for row in read_csv(root/source/"days.csv") if row["date"]==str(day))
        initial = next(row for row in read_csv(root/source/"outcomes.csv") if row["date"]==str(day))
        frames = {}
        builds=set()
        for v in versions:
            f=root/branch_id(source,v,day)
            receipt=json.loads((f/"receipt.json").read_text(encoding="utf-8-sig"))
            builds.add(receipt["executable_sha256"])
            assert receipt["probe"]["seed_sha256"] == start["sha"]
            assert receipt["observed_date"].rsplit(".",1)[0] == dotted(end)
            days=read_csv(f/"days.csv")
            if preset!="forward":
                assert (date.fromisoformat(days[0]["date"])-day).days==1
            assert days[-1]["sha"]==receipt["snapshot_sha256"]
            frames[v]={}
            for d,e in zip(days,read_csv(f/"outcomes.csv"),strict=True):
                assert d["date"]==e["date"]
                frames[v][d["date"]]={**d,**e}
        shared=sorted(set.intersection(*(set(r) for r in frames.values())))
        if len(builds)!=1 or not shared or shared[-1]!=str(end):
            raise ValueError("Inconsistent branches")
        for v in versions:
            days=[frames[v][day] for day in shared]
            def total(k):
                return sum(int(d[k]) for d in days)
            record=dict(source=source,version=v,start=str(day),end=str(end),days=len(days),source_sha=start["sha"],end_sha=days[-1]["sha"],
                        start_land=int(start["UKR_land"]),net=int(days[-1]["UKR_land"])-int(start["UKR_land"]),
                        ukr_pct=frac(total("UKR_attacking"),total("RUS_attacking")+total("UKR_attacking")))
            if preset=="forward":
                activity=logged_activity(root/branch_id(source,v,day),day,end)
                record["days"]=(end-day).days
                record["ukr_pct"]=frac(sum(activity["UKR"].values()),sum(sum(s.values()) for s in activity.values()))
            for t in ("RUS","UKR"):
                if not initial[t+"_total"] and initial["start"]:
                    raise ValueError("Missing wartime baseline")
                record[t+"_loss"]=int(days[-1][t+"_total"])-int(initial[t+"_total"] or 0)
                if preset=="forward":
                    record[t+"_att"]=round(mean(activity[t].values()),1)
                    continue
                record[t+"_repeat"]=total(t+"_repeat_repelled")
                record[t+"_rate"]=frac(record[t+"_repeat"],total(t+"_logged"))
                record[t+"_back"]=total(t+"_back")
                record[t+"_att"]=round(mean(int(d[t+"_attacking"]) for d in days),1)
                record[t+"_changes"]=sum(a[t+"_es_ai_phase"]!=b[t+"_es_ai_phase"] for a,b in zip(days,days[1:]))
            results.append(record)
            print(source,v,{k:val for k,val in record.items() if not k.endswith("sha")},flush=True)
    with (root/f"branches-{day}.csv").open("w",newline="",encoding="utf8") as out:
        writer=csv.DictWriter(out,fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("--sources",nargs="+",type=name,required=True)
    ap.add_argument("--versions",nargs="+",type=name,required=True)
    ap.add_argument("--day",type=date.fromisoformat,default=date(2022,7,11))
    ap.add_argument("--end",type=date.fromisoformat,default=date(2022,10,1))
    ap.add_argument("--preset",choices=("normal","fast","forward"),default="normal")
    ap.add_argument("--report-only",action="store_true")
    args=ap.parse_args()
    if not args.report_only:
        with queue_lock():
            execute(args.root,args.sources,args.versions,args.day,args.end,args.preset)
    compare(args.root,args.sources,args.versions,args.day,args.end,args.preset)
