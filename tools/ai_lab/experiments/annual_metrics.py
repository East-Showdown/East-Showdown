"""Daily East Showdown campaign metrics. Only reads completed text autosaves.
Counts are observations of roles, not attacks ordered or resolved by a country's AI.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import csv
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import land_map, map_tags
from experiments.inspect_snapshot import order_states
from replay import payload

TAGS = ("RUS", "UKR")
REGIONS = dict(kyiv=[23, 68, 146, 147], north=[26, 65, 148, 149, 150],
               east=[31, 63, 116, 117, 118, 119, 120], kharkiv=[44, 121, 122],
               south=[24, 27, 56, 57, 58, 106, 107, 108, 109, 110, 111, 112, 155, 156],
               crimea=[28, 113, 114, 115])
POINTS = [59, 72, 73, 83, 86, 87, 94, 95, 98, 103, 107, 133, 145, 208, 233, 237, 242, 246, 253]
SAMPLE = {73, 83, 86, 87, 94, 95, 98}
STAMPS = ("RUS_start_SMO", "RUS_failure_of_SMO", "RUS_retreated_from_Kyiv", "SMO_full_scale_invasion",
          "SMO_offensive_on_kyiv", "SMO_concentrated_attack_on_kyiv", "SMO_send_troops_to_the_republic_of_donbass",
          "SMO_offensive_on_the_dnieper", "SMO_offensive_towards_novorossia", "russian_border_is_no_longer_safe")
UNIT = re.compile(rb"\n\t\t\t\t(id|location|dig_in|organisation|army_current_supply_ratio|path|retreat|strategic_redeployment|last_combat_date|execute_order|move_priority)=([^\n\r]+)")
ID = re.compile(rb"\{\s*id=(\d+)\s+type=(\d+)\s*\}")
SIDE = re.compile(rb'\n\t\t\tunit=' + ID.pattern)


def stamp(value):
    return tuple(map(int,value.split(".")))


def saves(folder):
    files={}
    for pattern in ("*.hoi4.gz","*.hoi4"):
        for f in (folder/"saves").glob(pattern):
            key=f.name.split(".hoi4")[0]
            files[key]=f
    return sorted(files.items(),key=lambda item:stamp(item[0]))


def region_map(mod):
    codes = {n:k for k, ids in REGIONS.items() for n in ids}
    result = {}
    for p in (mod / "map/strategicregions").glob("*.txt"):
        s = re.sub(r"#.*", "", p.read_text(encoding="utf-8-sig",errors="replace"))
        m = re.search(r"\bprovinces\s*=\s*\{([^}]+)\}", s)
        if not m:
            continue
        code = int(re.search(r"\bid\s*=\s*(\d+)",s)[1])
        for q in re.findall(r"\d+",m[1]):
            result[int(q)] = codes.get(code,"other")
    return result


def section(text, key, tabs, start=0):
    marker = b"\n" + b"\t"*tabs
    a = text.find(marker + key + b"={", start)
    if a == -1:
        return b""
    b = text.index(marker + b"}", a+1)
    return text[a:b]


def unit_data(text):
    assignments = defaultdict(list)
    theatres = section(text, b"theatres",2).decode("utf8","replace").replace("\r\n","\n")
    for theatre in theatres.split("\n\t\t\ttheatre={")[1:]:
        tid = re.search(r"\n\t\t\t\tid=\{ id=(\d+)",theatre)
        for o in order_states(theatre, True):
            if o["front"]:
                key = (tid[1] if tid else "",o["front"][0],o["root_section"],o["instance"])
                for uid,typ in o["scheduled_members"]:
                    assignments[uid,typ].append(key)
    units = {}
    for block in section(text,b"units",2).split(b"\n\t\t\tdivision={")[1:]:
        fields = dict(UNIT.findall(block.partition(b"\n\t\t\t}")[0]))
        m = ID.fullmatch(fields.get(b"id",b""))
        if not m or not fields.get(b"location",b"").isdigit():
            continue
        uid = int(m[1]),int(m[2])
        pos = int(fields[b"location"])
        units[uid] = (pos, b"path" in fields and fields[b"path"].replace(b" ",b"")!=b"{}",
                      float(fields.get(b"dig_in",-1)), fields.get(b"retreat")==b"yes",
                      fields.get(b"strategic_redeployment")==b"yes", fields.get(b"last_combat_date"),
                      frozenset(assignments[uid]),float(fields.get(b"organisation",0)),
                      float(fields.get(b"army_current_supply_ratio",-1)))
    return units


def roles(raw, tag_of):
    attacks, defends, fresh = {}, set(), set()
    for fight in section(raw,b"combat",0).split(b"\n\tland_combat={")[1:]:
        location = int(re.search(rb"\n\t\tlocation=(\d+)",fight)[1])
        duration = re.search(rb"\n\t\tduration=(\d+)",fight)
        group = section(fight,b"attacker",2)
        for unit,typ in SIDE.findall(group):
            uid = int(unit),int(typ)
            if uid in tag_of:
                attacks[uid] = location
                if duration and int(duration[1]) <= 24:
                    fresh.add(uid)
        defends.update((int(unit),int(typ)) for unit,typ in SIDE.findall(section(fight,b"defender",2)))
    return attacks,defends,fresh


def numeric(text, field, default=None):
    m = re.search(rb"\n\t*" + field + rb'="?(-?[\d.]+)',text)
    return float(m[1]) if m else default


def country_data(text, tag, row):
    flags = section(text,b"flags",2)
    variables = section(text,b"variables",2)
    if tag == "RUS":
        for k in STAMPS:
            row[k] = int(b"\n\t\t\t"+k.encode()+b"={" in flags)
    for key in ("es_ai_kyiv_pressure","es_ai_shortage","es_ai_running"):
        row[key[6:]]=int(b"\n\t\t\t"+key.encode()+b"={" in flags)
    for key in ("current_casualties_k","es_ai_phase","es_ai_phase_days","es_ai_active","es_ai_recover",
                "es_ai_stable","es_ai_reserves","es_ai_delta","es_ai_war_days","es_ai_review_in"):
        row[key] = numeric(variables,key.encode())
    return unit_data(text)


def units_day(tag, units, attacks, defends, fresh, row, zones, state_of, line, prior, prior_pos):
    c = Counter()
    orders = {}
    front_tiles = set()
    for uid,(pos,path,dug,retreat,rail,last,order,org,supply) in units.items():
        c["units"]+=1
        c["org_sum"]+=org
        c["supply_low"]+=0<=supply<50
        c["supply_seen"]+=supply>=0
        c["dig_positive"]+=dug>0
        c["dig_absent"]+=dug<0
        c["attacking"]+=uid in attacks
        c["defending"]+=uid in defends
        c["fresh"]+=uid in fresh
        c["retreat"]+=retreat
        c["rail"]+=rail
        c["paths"]+=path
        c["near_capital"]+=state_of.get(pos) in SAMPLE
        if pos in line:
            front_tiles.add(pos)
            c["front_units"]+=1
            c["front_dug"]+=dug>0
        c["at_"+zones.get(pos,"other")]+=1
        if uid in attacks:
            c["att_"+zones.get(attacks[uid],"other")]+=1
        if uid in attacks or uid in defends or rail or retreat:
            continue
        c["quiet_path"]+=path
        if not order:
            continue
        orders[uid] = (pos,order,last)
        if uid in prior and prior[uid][1:] == (order,last):
            c["persistent"]+=1
            if prior[uid][0]!=pos:
                c["moved"]+=1
                if prior_pos.get(uid)==(pos,order,last):
                    c["back"]+=1
    row.update({k:c[k] for k in ("units org_sum supply_low supply_seen dig_positive dig_absent attacking defending "
        "fresh retreat rail paths near_capital front_units front_dug quiet_path persistent moved back").split()})
    row["line"]=len(line)
    row["covered"]=len(front_tiles)
    for zone in [*REGIONS, "other"]:
        row["at_"+zone]=c["at_"+zone]
        row["att_"+zone]=c["att_"+zone]
    return orders


def sample_day(raw, ts, digest, geography, past):
    state_of,neighbors,zones=geography
    meta=raw[:65536]
    assert b'historical=1' in meta and b'difficulty="normal"' in meta and b'start_date="2022.1.1.1"' in meta
    owners=map_tags(raw,b"states",b"owner")
    state_control={**owners,**map_tags(raw,b"states",b"controller")}
    overrides=map_tags(raw,b"provinces",b"controller")
    country_at=raw.index(b"\ncountries={")
    territory={tag:set() for tag in TAGS}
    for prov,state in state_of.items():
        who=overrides.get(prov,owners[state])
        if who in ("DPR","LPR"):
            who="RUS"
        if who in territory:
            territory[who].add(prov)
    day=date(*stamp(ts)[:3])
    if past and (day-past[-1][0]).days!=1:
        past.clear()
    row=dict(date=day.isoformat(),hour=stamp(ts)[3],sha=digest,
             seed=int(numeric(meta,b"game_unique_seed")),speed=int(numeric(meta,b"speed")))
    for state in POINTS:
        row["s"+str(state)]=state_control.get(state,"")
    details={tag:{} for tag in TAGS}
    units={tag:country_data(section(raw,tag.encode(),1,country_at),tag,details[tag]) for tag in TAGS}
    tag_of={uid:tag for tag in TAGS for uid in units[tag]}
    assert len(tag_of)==sum(map(len,units.values()))
    attacks,defends,fresh=roles(raw,tag_of)
    orders={}
    for tag,enemy in (TAGS,TAGS[::-1]):
        fields=details[tag]
        ours,other=territory[tag],territory[enemy]
        line={p for p in ours if not neighbors[p].isdisjoint(other)}
        orders[tag]=units_day(tag,units[tag],attacks,defends,fresh,fields,zones,state_of,line,
                              past[-1][1][tag] if past else {},past[-2][1][tag] if len(past)>1 else {})
        fields["land"]=len(ours)
        fields["gain"]=len(ours & past[-1][2][enemy]) if past else 0
        fields["lost"]=len(other & past[-1][2][tag]) if past else 0
        owned=Counter(zones.get(p,"other") for p in ours)
        for zone in [*REGIONS,"other"]:
            fields["land_"+zone]=owned[zone]
        row.update({tag+"_"+k:v for k,v in fields.items()})
    past.append((day, orders,territory))
    del past[:-2]
    return row


def get_map(root):
    state_of,neighbors=land_map()
    return state_of,neighbors,region_map(root/"builds/v1")


def analyze(folder, geography, follow=False):
    out = folder / "days.csv"
    past=[]
    seen=set()
    with out.open("w",newline="",encoding="utf8") as stream:
        while True:
            complete = (folder / "receipt.json").exists()
            for key,f in saves(folder):
                if key in seen:
                    continue
                raw,ts,digest=payload(f)
                assert ts == key
                row=sample_day(raw,ts,digest,geography,past)
                if not seen:
                    writer=csv.DictWriter(stream,fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
                seen.add(ts)
                if row["date"].endswith("-01") or len(seen)==1:
                    print(folder.name, ts, "attacking",row["RUS_attacking"],row["UKR_attacking"],
                          "land",row["UKR_land"],"phases",row["RUS_es_ai_phase"],row["UKR_es_ai_phase"],flush=True)
            if complete or not follow:
                break
            time.sleep(3)
    if complete:
        receipt=json.loads((folder/"receipt.json").read_text(encoding="utf-8-sig"))
        if not seen or receipt.get("snapshot_sha256") != digest:
            raise ValueError(f"Missing verified final save for {folder}")
    print(folder.name,len(seen),"days",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("runs",nargs="+")
    parser.add_argument("--follow",action="store_true")
    parser.add_argument("--audit",action="store_true",help="Recheck all saves and extract logged results after each run")
    args=parser.parse_args()
    geography=get_map(args.root)
    for run in args.runs:
        folder=args.root/run
        if args.follow:
            deadline=time.monotonic()+7400
            while not (folder/"settings.json").is_file():
                if time.monotonic()>deadline:
                    raise TimeoutError(f"Game did not start: {folder}")
                time.sleep(3)
        analyze(folder,geography,args.follow)
        if args.audit:
            from experiments.annual_events import audit
            audit(folder,geography)


if __name__=="__main__":
    main()
