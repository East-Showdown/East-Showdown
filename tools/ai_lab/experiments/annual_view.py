"""Build a portable local side-by-side replay from verified annual summaries."""
import argparse
import base64
from datetime import date
import json
from pathlib import Path
import re
import sys
import zlib

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from replay import province_grid
from experiments.annual_report import rows_of, activity_windows, initiative_spells

# Same province IDs as map/provinces.bmp. Show only the campaign region.
WINDOW = (1420, 846, 3440, 2586)
CITIES = {
    94: "Киев",59: "Чернигов",72:"Сумы",103:"Харьков",237:"Мариуполь",253:"Херсон",
    145:"Северодонецк",246:"Мелитополь",208:"Запорожье"
}
KEYS = ["attacking","units","defending","es_ai_phase","near_capital","total","logged","repelled",
        "repeat_repelled","land","quiet_path","back","kyiv_pressure","gain","lost"]


def geometry(mod):
    grid,terrain=province_grid()
    x0,y0,x1,y1=WINDOW
    region=grid[y0:y1:2,x0:x1:2].copy()
    state_of={}
    names=mod / "localisation/russian/state_names_l_russian.yml"
    labels=dict(re.findall(r'(?m)^\s*STATE_(\d+):\d*\s+"([^"]+)"',names.read_text(encoding="utf-8-sig")))
    for p in (mod/"history/states").glob("*.txt"):
        s=re.sub(r"#.*","",p.read_text(encoding="utf-8-sig",errors="replace"))
        m=re.search(r"\bprovinces\s*=\s*\{([^}]+)\}",s)
        if m:
            state=int(re.search(r"\bid\s*=\s*(\d+)",s)[1])
            for prov in re.findall(r"\d+",m[1]):
                state_of[int(prov)]=state
    cities=[]
    for state,label in CITIES.items():
        # Use the central victory point, not the centroid, for split Kyiv.
        province_ids = [5220] if state == 94 else [p for p, v in state_of.items() if v == state]
        if state == 94 and (state_of.get(5220) != state or not np.any(region == 5220)):
            raise ValueError("Kyiv centre is missing from the replay map")
        ys, xs = np.where(np.isin(region, province_ids))
        if xs.size:
            cities.append([int(xs.mean()),int(ys.mean()),label,state])
    water=[p for p,t in terrain.items() if t in ("sea","lake")]
    region[np.isin(region,water)]=0
    info={p:[state_of[p],labels.get(str(state_of[p]),"")] for p in map(int,np.unique(region)) if p in state_of}
    return dict(grid=base64.b64encode(zlib.compress(region.astype("<u2").tobytes(),9)).decode(),
                w=region.shape[1],h=region.shape[0],cities=cities,states=info)


def day_data(folder):
    info=json.loads((folder/"settings.json").read_text())
    days=rows_of(folder)
    changes=json.loads((folder/"changes.json").read_text())
    result=[None]*365
    for d,diff in zip(days,changes,strict=True):
        record={tag:{k:None if d[tag+"_"+k] is None else int(d[tag+"_"+k]) for k in KEYS} for tag in ("UKR","RUS")}
        record.update(date=d["date"],diff=diff,withdraw=int(d["RUS_RUS_retreated_from_Kyiv"]),
                      cities={state:d["s"+str(state)] for state in CITIES})
        day=(date.fromisoformat(d["date"])-date(2022,1,2)).days
        result[day]=record
    switches = [step for step in initiative_spells(activity_windows(days, "UKR")) if step["switched"]]
    return dict(name=folder.name,variant=info["variant"],seed=int(days[0]["seed"]),days=result,
                switches=switches)


def build(root,runs,out):
    data=dict(map=geometry(root/"builds/v1"),runs=[day_data(root/r) for r in runs])
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
    fragment=Path(__file__).with_name("annual_view.html").read_text(encoding="utf-8")
    encoded=base64.b64encode(zlib.compress(raw,9)).decode()
    if fragment.count("DATA_HERE")!=1:
        raise ValueError("Expected one placeholder")
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(fragment.replace("DATA_HERE",encoded),encoding="utf-8")
    print(out,out.stat().st_size,"bytes")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("out",type=Path)
    ap.add_argument("runs",nargs="+")
    args=ap.parse_args()
    build(args.root,args.runs,args.out)
