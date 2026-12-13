"""Summarize independent campaigns. No pooling of days across games."""
import argparse
import csv
import hashlib
from datetime import date
import json
from pathlib import Path

PERIODS = {
    "opening": ("02-25","03-26"),
    "withdrawal": ("03-27","04-09"),
    "spring": ("04-10","05-31"),
    "summer": ("06-01","07-10"),
    "late_summer": ("07-11","08-31"),
    "autumn": ("09-01","10-31"),
    "end": ("11-01","12-31"),
    "late": ("07-11","12-31"),
    "post": ("04-10","12-31"),
}
TAGS=("RUS","UKR")


def read_csv(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def rows_of(folder):
    days=read_csv(folder/"days.csv")
    events=read_csv(folder/"outcomes.csv")
    missing=folder/"gaps.json"
    gaps=json.loads(missing.read_text()) if missing.exists() else []
    if len(days)!=len(events) or len(days)+len(gaps)!=365:
        raise ValueError("Mismatch between the calendar, verified dates and missing frames")
    for d,e in zip(days,events):
        assert d["date"]==e["date"]
        d.update(e)
        for k,v in d.items():
            if k not in ("date","start","sha") and not k.startswith("s"):
                d[k]=float(v) if v else None
    return days


def frac(x,y):
    return round(100*x/y,2) if y else None


def transitions(days,k):
    return [(day["date"][5:],day[k]) for i,day in enumerate(days) if not i or day[k]!=days[i-1][k]]


def total(days,k):
    return sum(d[k] or 0 for d in days)


def episode(days):
    """Best 14-day UKR attacking share, plus the best one with net control gains."""
    windows=[]
    for i in range(13,len(days)):
        seg=days[i-13:i+1]
        if (date.fromisoformat(seg[-1]["date"])-date.fromisoformat(seg[0]["date"])).days!=13:
            continue
        ru,ua=[total(seg,t+"_attacking") for t in TAGS]
        share=frac(ua,ru+ua)
        delta=seg[-1]["UKR_land"]-seg[0].get("prior_land",seg[0]["UKR_land"])
        if share is not None and ua+ru>=14*10:
            windows.append((share,int(delta),seg[0]["date"][5:],seg[-1]["date"][5:]))
    return max(windows,default=(None,)*4),max((w for w in windows if w[0]>50 and w[1]>0),default=(None,)*4)


def activity_windows(days,tag,span=14):
    """Rolling windows after April, excluding the scripted mass transfer.

    A high rate of attacking observations with no territorial gain is a signal
    to review a phase, not proof that all attacks in that period were futile.
    """
    other="RUS" if tag=="UKR" else "UKR"
    windows=[]
    for end in range(span,len(days)):
        start=end-span
        if days[start+1]["date"]<"2022-04-10" or days[end]["date"]>"2022-12-31":
            continue
        chunk=days[start+1:end+1]
        if (date.fromisoformat(days[end]["date"])-date.fromisoformat(days[start]["date"])).days!=span:
            continue
        if any(d["RUS_RUS_retreated_from_Kyiv"]!=days[start]["RUS_RUS_retreated_from_Kyiv"] for d in chunk):
            continue
        attacks=total(chunk,tag+"_attacking")
        opponent=total(chunk,other+"_attacking")
        exposure=frac(attacks,total(chunk,tag+"_units"))
        progress=int(days[end][tag+"_land"]-days[start][tag+"_land"])
        before,after=days[start][tag+"_total"],days[end][tag+"_total"]
        loss=int(after-before) if before is not None and after is not None else None
        windows.append(dict(first=chunk[0]["date"],last=chunk[-1]["date"],attack_pct=exposure,
                            share=frac(attacks,attacks+opponent),net=progress,loss=loss,
                            quiet=attacks+opponent<span*10))
    return windows


def initiative_spells(windows, cutoff=60, held=7):
    """Confirm a change only after consecutive non-quiet 14-day windows.

    Input shares refer to UKR. A gap also resets the last confirmed side, so
    missing observations and scripted mass transfers cannot manufacture a flip.
    """
    if not 50 < cutoff <= 100 or held < 1:
        raise ValueError("Invalid lead threshold")
    history = []
    previous = last_leader = current = None
    count = 0
    for window in windows:
        day = date.fromisoformat(window["last"])
        if previous and (day - previous).days != 1:
            last_leader = current = None
            count = 0
        previous = day
        portion = window["share"]
        candidate = None
        if not window["quiet"] and portion is not None:
            if portion >= cutoff:
                candidate = "UKR"
            elif portion <= 100 - cutoff:
                candidate = "RUS"
        if candidate != current:
            current, count = candidate, 0
        if current is None:
            continue
        if not count:
            first = window["last"]
        count += 1
        if count == held and current != last_leader:
            history.append(dict(side=current, first=first, confirmed=window["last"],
                                switched=last_leader is not None, ukr_net=window["net"]))
            last_leader = current
    return history


def performance(days,tag):
    windows=activity_windows(days,tag)
    high=[w for w in windows if (w["attack_pct"] or 0)>=15]
    high_no_gain=[w for w in high if w["net"]<=0]
    best=max((w for w in windows if (w["share"] or 0)>50 and not w["quiet"]),
             key=lambda w:w["net"],default=None)
    streak=current=0
    previous=None
    for window in windows:
        day=date.fromisoformat(window["last"])
        if previous and (day-previous).days!=1:
            current=0
        current=current+1 if (window["share"] or 0)>=70 and not window["quiet"] else 0
        streak=max(streak,current)
        previous=day
    return dict(windows=len(windows),high=len(high),high_no_gain=len(high_no_gain),dominant_streak=streak,
                quiet=sum(w["quiet"] for w in windows),strongest=best,
                costly=max(high_no_gain,key=lambda w:w["loss"] or 0,default=None))


def relative(days,marker):
    """Windows around first observed flag. The day of the transfer is separate."""
    index=next((i for i,d in enumerate(days) if d[marker]),None)
    if index is None:
        return None
    result={"at":days[index]["date"]}
    for key,low,high in (("before",-7,-1),("event",0,0),("week1",1,7),("week2",8,14),("week4",22,28)):
        a,b=index+low,index+high
        if a<1 or b>=len(days):
            continue
        seg=days[a:b+1]
        result[key]={"days":len(seg),"net":int(seg[-1]["UKR_land"]-days[a-1]["UKR_land"]),
                     "ukr_pct":frac(total(seg,"UKR_attacking"),sum(total(seg,t+"_attacking") for t in TAGS))}
        for t in TAGS:
            result[key][t+"_daily"]=round(total(seg,t+"_attacking")/len(seg),1)
            result[key][t+"_near"]=round(total(seg,t+"_near_capital")/len(seg),1)
    return result


def summarize(days,period):
    a,b=PERIODS[period]
    indices=[i for i,d in enumerate(days) if "2022-"+a<=d["date"]<="2022-"+b]
    if not indices:
        return {}
    seg=[days[i] for i in indices]
    before=days[indices[0]-1]
    def get(field):
        return total(seg,field)
    result=dict(days=len(seg),net=int(seg[-1]["UKR_land"]-before["UKR_land"]))
    for tag in TAGS:
        def n(k):
            return get(tag+"_"+k)
        loss=seg[-1][tag+"_total"]
        start=before[tag+"_total"]
        fields=dict(att=round(n("attacking")/len(seg),1),attack_pct=frac(n("attacking"),n("units")),
                    logged=int(n("logged")),blocked=frac(n("repelled"),n("logged")),
                    failed_repeat=int(n("repeat_repelled")),repeats=int(n("repeat")),
                    repeat_rate=frac(n("repeat_repelled"),n("logged")),
                    losses=int(loss-(start or 0)) if loss is not None and (period=="opening" or start is not None) else None,
                    back=int(n("back")),back_rate=frac(n("back"),n("persistent")),
                    moving=frac(n("quiet_path"),n("units")),coverage=frac(n("covered"),n("line")),
                    dug=frac(n("front_dug"),n("front_units")),
                    supply=frac(n("supply_low"),n("supply_seen")),near=round(n("near_capital")/len(seg),1))
        result.update({tag+"_"+k:v for k,v in fields.items()})
    for suffix in ("attacking","logged","fresh"):
        result["ukr_share_"+suffix]=frac(get("UKR_"+suffix),get("RUS_"+suffix)+get("UKR_"+suffix))
    result["ukr_ratio"]=frac(result["UKR_attack_pct"],result["UKR_attack_pct"]+result["RUS_attack_pct"]) if all(result[t+"_attack_pct"] is not None for t in TAGS) else None
    return result


def report(folder):
    days=rows_of(folder)
    calendar={p:summarize(days,p) for p in PERIODS}
    settings=json.loads((folder/"settings.json").read_text())
    receipt=json.loads((folder/"receipt.json").read_text(encoding="utf-8-sig"))
    assert days[-1]["sha"] == receipt["snapshot_sha256"]
    assert receipt["status"]=="captured" and receipt["isolated_system_log"]
    assert receipt["probe"]["variant"]==settings["variant"]
    assert not receipt["probe"]["seed_sha256"] and not receipt["probe"]["declare_wars"]
    assert not receipt["probe"].get("front_control") and not receipt["probe"].get("defines")
    assert len({r["seed"] for r in days})==1
    manifest_file=folder.parent/"builds"/(settings["variant"]+".json")
    assert hashlib.sha256(manifest_file.read_bytes()).hexdigest()==settings["snapshot"]
    assert days[0]["date"].startswith("2022-01-") and days[-1]["date"]=="2023-01-01"
    data=dict(id=folder.name,variant=settings["variant"],seed=int(days[0]["seed"]),
              start=next((d["start"] for d in days if d["start"]),None),
              build=receipt["executable_sha256"],snapshot=settings["snapshot"],
              bookmark=settings["bookmark_sha256"],final_sha=days[-1]["sha"],
              periods=calendar,trajectory={},final={},milestones={},performance={})
    data["missing"]=json.loads((folder/"gaps.json").read_text()) if (folder/"gaps.json").exists() else []
    for tag in TAGS:
        data["performance"][tag]=performance(days,tag)
        data["trajectory"][tag]=transitions(days,tag+"_es_ai_phase")
        data["final"][tag]={k:days[-1][tag+"_"+k] for k in ("total","units","land","current_casualties_k")}
    for flag in ("RUS_RUS_failure_of_SMO","RUS_RUS_retreated_from_Kyiv","UKR_kyiv_pressure",
                 "RUS_shortage","UKR_shortage","s94","s95","s103","s107","s133","s237","s253"):
        data["milestones"][flag]=transitions(days,flag)
    windows = activity_windows(days, "UKR")
    data["initiative"] = initiative_spells(windows)
    data["initiative_sensitivity"] = {
        str(cut): sum(w["switched"] for w in initiative_spells(windows, cutoff=cut))
        for cut in (55, 60, 65)
    }
    data["failure"]=relative(days,"RUS_RUS_failure_of_SMO")
    data["withdrawal"]=relative(days,"RUS_RUS_retreated_from_Kyiv")
    data["reviews"]={}
    for tag in TAGS:
        weeks=[d for d in days if "2022-04-10"<=d["date"]<="2022-12-31" and d[tag+"_es_ai_review_in"]==7]
        comparisons=list(zip(weeks,weeks[1:]))
        data["reviews"][tag]=dict(intervals=len(comparisons),
            different=sum(a[tag+"_controlled"]!=b[tag+"_controlled"] for a,b in comparisons),
            missed=sum(a[tag+"_controlled"]!=b[tag+"_controlled"] and b[tag+"_es_ai_delta"]==0 for a,b in comparisons))
    late=[dict(d,prior_land=days[i-1]["UKR_land"]) for i,d in enumerate(days) if "2022-07-11"<=d["date"]<="2022-12-31"]
    data["best"],data["positive"]=episode(late)
    start=next((i for i,d in enumerate(days) if d["RUS_near_capital"]),None)
    leave=next((i for i,d in enumerate(days) if d["RUS_RUS_retreated_from_Kyiv"]),None)
    if start and (leave is None or start<leave):
        ref=days[start-1]["UKR_near_capital"]
        span=days[start:leave or start+42]
        data["kyiv"]=dict(contact=days[start]["date"],base=int(ref),
            peak_enemy=int(max(d["RUS_near_capital"] for d in span)),
            first_reinforcement=next((i for i,d in enumerate(span)
                                      if d["UKR_near_capital"]>=ref+10 and i+1<len(span) and span[i+1]["UKR_near_capital"]>=ref+10),None),
            max_local=int(max(d["UKR_near_capital"] for d in span)),
            exits=int(total(span[:7],"UKR_out")),arrivals=int(total(span[:7],"UKR_in")),
            displacement=int(days[leave]["UKR_land"]-days[leave-1]["UKR_land"]) if leave else None,
            after=int(days[leave+7]["UKR_near_capital"]) if leave and leave+7<len(days) else None)
    else:
        data["kyiv"]=None
    return data


def export(root, runs):
    items=[report(root/r) for r in runs]
    assert len({(i["build"],i["bookmark"]) for i in items})==1
    print("build",items[0]["build"],"seeds",len({x["seed"] for x in items}))
    for x in items:
        print(x["id"], x["seed"],"UKR % by period",*(x["periods"][p]["ukr_share_attacking"] for p in list(PERIODS)[:7]),
              "best",x["positive"],"final",x["final"]["UKR"]["land"])
    return items


def save(root,items):
    (root/"summary.json").write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding="utf-8")
    rows=[]
    for item in items:
        for period,s in item["periods"].items():
            rows.append(dict(variant=item["variant"],id=item["id"],period=period,**s))
    with (root/"periods.csv").open("w",newline="",encoding="utf-8") as out:
        writer=csv.DictWriter(out,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("runs",nargs="+")
    args=parser.parse_args()
    save(args.root,export(args.root,args.runs))
