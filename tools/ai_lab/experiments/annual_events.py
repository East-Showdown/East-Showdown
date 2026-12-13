"""Audit each recorded day against the archive; extract dated battle and transfer evidence."""
from collections import Counter
import csv
from datetime import date, timedelta
import json
from pathlib import Path
import re
import sys
import argparse

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from experiments.annual_metrics import (SAMPLE, TAGS, get_map, stamp, section, numeric)
from experiments.movement import hour
from replay import payload
from campaign import map_tags

WAR = re.compile(rb'\n\t{5}war_relation=\{\s+first="(\w+)"\s+second="(\w+)"\s+start_date="(.+)"'
                 rb'\s+first_casualties=(\d+)\s+second_casualties=(\d+)')
LOG = re.compile(rb'\n\t\tdate="([\d.]+)"\s+province=(\d+)')
TAGS_OF = re.compile(rb'\n\t\t\ttags=\{([^}]+)\}')
LOSS = re.compile(rb'\n\t\t\tmanpower_lost=(\d+)')
FIELDS = ("logged","repelled","att_loss","def_loss","repeat","repeat_repelled")
BINS = ("kyiv","north","east","kharkiv","south","crimea","other")


def battles(raw, snapshot):
    """Yield only dated entries belonging to the 24 hours ending at the snapshot.

    RUS log may rotate when commanders change. Count a mixed entry only once.
    """
    tail = raw.find(b"\ncombat_data_entry={")
    if tail<0:
        return
    end = hour(snapshot)
    last = str(date(*stamp(snapshot)[:3]) - timedelta(days=1))
    prefixes = (snapshot.rsplit(".",1)[0].encode()+b".",
                ".".join(str(int(i)) for i in last.split("-")).encode()+b".")
    for m in LOG.finditer(raw,tail):
        if not m[1].startswith(prefixes):
            continue
        ts=m[1].decode()
        if not end-24 < hour(ts) <= end:
            continue
        i=raw.rfind(b"\ncombat_data_entry={",tail,m.start())
        j=raw.index(b"\n}",m.end())
        data=raw[i:j]
        tags=TAGS_OF.findall(data)
        if len(tags)!=2:
            continue
        defending,attacking=tags
        if b'"UKR"' in defending and b'"RUS"' in attacking:
            side="RUS"
        elif b'"RUS"' in defending and b'"UKR"' in attacking:
            side="UKR"
        else:
            continue
        defense,offense=data.split(b"\n\t\tattacker={",1)
        d,a=LOSS.search(defense),LOSS.search(offense)
        yield (ts, side, int(m[2]), int(b"\n\t\tdefensive_victory=yes" in data),
               int(a[1]) if a else 0, int(d[1]) if d else 0)


def aggregate(raw,ts,zones,history):
    row=Counter()
    records=[]
    for when,side,p,held,aloss,dloss in sorted(battles(raw,ts),key=lambda v:hour(v[0])):
        zone=zones.get(p,"other")
        hour_value=hour(when)
        prior=history.get((side,p))
        repeat=int(prior is not None and prior[1] and 0 < hour_value-prior[0] <= 72)
        history[side,p]=(hour_value,held)
        records.append((when,side,p,zone,held,aloss,dloss,repeat))
        for k,v in zip(FIELDS,(1,held,aloss,dloss,repeat,repeat*held)):
            row[f"{side}_{k}"]+=v
        row[f"{side}_logged_{zone}"]+=1
    result={f"{tag}_{k}":row[f"{tag}_{k}"] for tag in TAGS for k in (*FIELDS,*("logged_"+zone for zone in BINS))}
    return result,records


def positions(raw,tag):
    s=section(raw,tag.encode(),1,raw.index(b"\ncountries={"))
    txt=section(s,b"units",2)
    result={}
    for block in txt.split(b"\n\t\t\tdivision={")[1:]:
        i=block.find(b"\n\t\t\t\tid={ id=")
        j=block.find(b"\n\t\t\t\tlocation=")
        if i==-1 or j==-1:
            continue
        parts=block[i+13:block.index(b" }",i+13)].split(b" type=")
        uid=tuple(map(int,parts))
        pos=int(block[j+14:block.index(b"\n",j+14)])
        result[uid]=pos
    return result


def transfers(raw,state_of,before):
    result={}
    current={}
    for tag in TAGS:
        pos=positions(raw,tag)
        group={uid for uid,p in pos.items() if state_of.get(p) in SAMPLE}
        if tag in before:
            prior,prior_group=before[tag]
            changed=group-prior_group
            result[tag+"_in"]=len(changed & prior)
            result[tag+"_new"]=len(changed-prior)
            result[tag+"_out"]=len((prior_group-group)&pos.keys())
            result[tag+"_missing"]=len(prior_group-pos.keys())
        else:
            result.update({tag+"_"+key:0 for key in ("in","new","out","missing")})
        current[tag]=(pos.keys(),group)
        result[tag+"_n"]=len(pos)
        result[tag+"_near"]=len(group)
    return result,current


def audit(folder,geography,partial=False):
    state_of,_,zones=geography
    history,previous={},{}
    observations=list(csv.DictReader((folder/"days.csv").open(encoding="utf8")))
    meta=json.loads((folder/"settings.json").read_text())
    resume=meta.get("seed_sha256")
    if not partial:
        receipt=json.loads((folder/"receipt.json").read_text(encoding="utf-8-sig"))
        if receipt["status"]!="captured" or receipt["snapshot_sha256"]!=observations[-1]["sha"]:
            raise ValueError(f"Invalid receipt: {folder}")
        if not resume:
            # The simulation must start on Jan 1, even when the console hook
            # attached too late to archive all prewar frames.
            log=(folder/"game.log").read_text(encoding="utf-8",errors="replace")
            assert re.search(r"Start-date:\s*2022\.0?1\.0?1\.",log)
            assert "2022-01-02"<=observations[0]["date"]<"2022-02-01"
        assert date.fromisoformat(observations[-1]["date"])==date(*stamp(meta["end"]))
    calendar=[]
    changes=[]
    last_control={}
    with (folder/"battles.csv").open("w",newline="",encoding="utf8") as log:
        writer=csv.writer(log)
        writer.writerow("end side province zone defensive_victory attacking_loss defending_loss repeat_72h".split())
        prior_day=(date.fromisoformat(observations[0]["date"])-timedelta(days=1)
                   if resume else date(2022,1,1))
        gaps=[]
        for obs in observations:
            day=date.fromisoformat(obs["date"])
            assert day>prior_day
            if day-prior_day!=timedelta(days=1):
                gaps.extend(str(prior_day+timedelta(days=i)) for i in range(1,(day-prior_day).days))
                history.clear()
                previous.clear()
            prior_day=day
            ts=f"{day.year}.{day.month}.{day.day}.{obs['hour']}"
            file=folder/"saves"/(ts+".hoi4")
            raw,when,sha=payload(file if file.is_file() else file.with_suffix(".hoi4.gz"))
            assert when==ts and sha==obs["sha"]
            if meta.get("preset")!="forward":
                assert obs["hour"]=="2" and obs["speed"]=="4"
            metrics,records=aggregate(raw,ts,zones,history)
            writer.writerows(records)
            trans,previous=transfers(raw,state_of,previous)
            for tag in TAGS:
                assert trans[tag+"_n"]==int(obs[tag+"_units"])
                assert trans[tag+"_near"]==int(obs[tag+"_near_capital"])
            counts={"RUS":None,"UKR":None}
            start=None
            for a,b,d,x,y in WAR.findall(raw):
                if {a,b}=={b"UKR",b"RUS"}:
                    counts={a.decode():int(x),b.decode():int(y)}
                    start=d.decode()
            owners=map_tags(raw,b"states",b"owner")
            states=Counter({**owners,**map_tags(raw,b"states",b"controller")}.values())
            for tag in TAGS:
                metrics[tag+"_controlled"]=states[tag]
                variables=section(section(raw,tag.encode(),1,raw.index(b"\ncountries={")),b"variables",2)
                for key in ("es_ai_pressure","es_ai_control","es_ai_losses","es_ai_strain",
                            "es_ai_tempo","es_ai_capacity","es_ai_fatigue",
                            "ammunition_divisions_off","ammunition_divisions_def","ammunition_divisions"):
                    metrics[tag+"_"+key]=numeric(variables,key.encode())
            pp=map_tags(raw,b"provinces",b"controller")
            control={}
            for p,state in state_of.items():
                value=pp.get(p,owners[state])
                value="RUS" if value in ("DPR","LPR") else value
                if value in TAGS:
                    control[p]=value
            diff={t:[p for p,v in control.items() if v==t and last_control.get(p)!=t] for t in TAGS}
            diff["other"]=[p for p in last_control if p not in control]
            changes.append(diff)
            last_control=control
            for tag in TAGS:
                assert sum(t==tag for t in control.values())==int(obs[tag+"_land"])
            calendar.append(dict(date=obs["date"],start=start,RUS_total=counts["RUS"],UKR_total=counts["UKR"],
                                 **metrics,**trans))
    with (folder/"outcomes.csv").open("w",newline="",encoding="utf8") as stream:
        out=csv.DictWriter(stream,fieldnames=list(calendar[0]))
        out.writeheader()
        out.writerows(calendar)
    (folder/"changes.json").write_text(json.dumps(changes,separators=(",",":")),encoding="utf8")
    (folder/"gaps.json").write_text(json.dumps(gaps),encoding="utf8")
    print(folder.name,len(calendar),"verified",sum(r["RUS_logged"]+r["UKR_logged"] for r in calendar),"entries, gaps",gaps,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("runs",nargs="+")
    parser.add_argument("--partial",action="store_true")
    args=parser.parse_args()
    geography=get_map(args.root)
    for r in args.runs:
        audit(args.root/r,geography,args.partial)
