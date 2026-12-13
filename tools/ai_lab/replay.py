"""Build a standalone HOI4 replay or archive rotating text saves during a run."""
import argparse
import base64
from collections import defaultdict
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import time

from experiments.inspect_snapshot import ID, atoms, blocks, fields, object_id, order_states

HERE = Path(__file__).resolve().parent
DATE = re.compile(rb'(?m)^date="(\d+\.\d+\.\d+\.\d+)"\r?$')
UNIT_FIELDS = ("organisation", "strength", "dig_in", "dig_in_cap", "army_current_supply_ratio",
               "out_of_supply_days", "fuel", "move_priority", "movement_progress", "last_combat_date",
               "retreat", "strategic_redeployment", "str_damage_from_air", "army_manpower",
               "disrupted_supply", "support_attack", "execute_order")


def payload(path):
    data = gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")
    with data:
        raw = data.read()
    stamp = DATE.search(raw[:4096])
    if not raw.startswith(b"HOI4txt") or not stamp or not re.search(rb'checksum="[0-9a-f]+"\s*$', raw[-256:]):
        raise ValueError(f"Нужен полный текстовый сейв: {path.name}")
    return raw, stamp[1].decode(), hashlib.sha256(raw).hexdigest()


def archive(source, dest):
    dest.mkdir(parents=True, exist_ok=True)
    if dest.resolve() == source.resolve() or not source.is_dir():
        raise ValueError("Укажите каталог сохранений и отдельный каталог прогона.")
    seen = {}
    while True:
        for path in source.glob("autosave*.hoi4"):
            try:
                stat = path.stat()
                signature = (stat.st_mtime_ns, stat.st_size)
                if seen.get(path) == signature:
                    continue
                raw, stamp, digest = payload(path)
                after = path.stat()
                if signature != (after.st_mtime_ns, after.st_size):
                    continue
            except (OSError, ValueError):
                continue
            target = dest / f"{stamp}-{digest}.hoi4.gz"
            if not target.exists():
                with tempfile.NamedTemporaryFile(dir=dest, delete=False) as tmp:
                    partial = Path(tmp.name)
                try:
                    with gzip.open(partial, "wb", compresslevel=1) as output:
                        output.write(raw)
                    partial.replace(target)
                finally:
                    partial.unlink(missing_ok=True)
                print(stamp, target.name, flush=True)
            seen[path] = signature
        time.sleep(2)


def block(text, key, level):
    item = next(blocks(text, key, level), None)
    return item[3] if item else ""


def unit_id(value):
    pair = object_id(value)
    return f"{pair[0]}/{pair[1]}" if pair else None


def records(text, depth):
    tabs = "\t" * depth
    pattern = rf'^{tabs}"?(\d+)"?=\{{\n(.*?)^{tabs}\}}'
    for match in re.finditer(pattern, text, re.M | re.S):
        yield int(match[1]), match[2]


def frame(raw, stamp, digest, tags):
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    version = re.search(r'^version="([^"]+)"', text[:8192], re.M)
    countries = block(text, "countries", 0)
    result = dict(date=stamp, sha256=digest, version=version[1] if version else None,
                  units={}, fronts={}, countries={})
    for tag in tags:
        country = block(countries, tag, 1)
        if not country:
            raise ValueError(f"{stamp}: страна {tag} отсутствует")
        summary = fields(country, 2)
        result["countries"][tag] = {key: summary[key] for key in ("stability", "war_support") if key in summary}
        result["countries"][tag]["fuel"] = fields(block(country, "fuel_status", 2), 3).get("fuel")
        ai = block(country, "ai", 2)
        result["countries"][tag]["ai_strategy_records"] = re.findall(r"^\t{3}ai_strategy=(\{[^\n]*\})$", ai, re.M)
        result["countries"][tag]["flags"] = list(fields(block(country, "flags", 2), 3))
        assignments = defaultdict(list)
        for _, _, _, theatre in blocks(block(country, "theatres", 2), "theatre", 3):
            tid = unit_id(fields(theatre, 4).get("id"))
            for _, _, _, front in blocks(theatre, "front", 4):
                fid = unit_id(fields(front, 5).get("id"))
                result["fronts"][f"{tag} {fid}"] = [int(v) for v in atoms(front, "provinces", 5)]
            for order in order_states(theatre, movement=True):
                for member in order["scheduled_members"]:
                    assignments[tuple(member)].append(dict(theatre=tid, front=order["front"],
                        section=order["root_section"], order=order["instance"], cohesion=order["cohesion_type"],
                        state=order["state"], group=order["group"]))
        for _, _, _, unit in blocks(block(country, "units", 2), "division", 3):
            f = fields(unit, 4)
            uid = unit_id(f.get("id"))
            if uid is None or not f.get("location", "").isdigit():
                continue
            name = fields(block(unit, "division_name", 4), 5).get("override", "").strip('"')
            result["units"][f"{tag} {uid}"] = dict(tag=tag, name=name, pos=int(f["location"]),
                template=unit_id(f.get("division_template_id")), path=list(map(int, atoms(unit, "path", 4))),
                orders=assignments[tuple(object_id(f["id"]))], **{k:f[k] for k in UNIT_FIELDS if k in f})
    combat = block(text, "combat", 0)
    for _, _, _, battle in blocks(combat, "land_combat", 1):
        info = fields(battle, 2)
        for side in ("attacker", "defender"):
            group = block(battle, side, 2)
            for a, b in re.findall(rf"^\t{{3}}unit={ID}", group, re.M):
                for tag in tags:
                    unit = result["units"].get(f"{tag} {a}/{b}")
                    if unit:
                        unit.setdefault("battles", []).append(dict(side=side, province=info.get("location"),
                            duration=info.get("duration"), losses=fields(group, 3).get("losses")))
    occupied = {u["pos"] for u in result["units"].values()}
    environment = {p:{} for p in occupied}
    for pid, province in records(block(text, "provinces", 0), 1):
        if pid in occupied:
            f = fields(province, 2)
            environment[pid].update({k:f[k] for k in ("controller", "vicious_weather", "victory_points") if k in f})
            buildings = block(province, "buildings", 2)
            environment[pid]["buildings"] = dict(re.findall(r"^\t{3}(\w+)=\{\n\t{4}level=(\d+)", buildings, re.M))
    weather = block(block(text, "weather", 0), "provinces", 1)
    for pid, province in records(weather, 2):
        if pid in occupied:
            environment[pid]["weather"] = {k:v for k,v in fields(province,3).items() if k != "province"}
    result["environment"] = environment
    return result


def province_grid():
    import numpy as np
    from PIL import Image
    root = HERE.parents[1] / "map"
    rgb = np.array(Image.open(root / "provinces.bmp").convert("RGB"))
    lookup = np.zeros(1 << 24, dtype=np.uint16)
    terrain = {}
    with (root / "definition.csv").open(encoding="utf-8-sig", errors="replace") as stream:
        for row in csv.reader(stream, delimiter=";"):
            if len(row) >= 7 and row[0].isdigit():
                pid,r,g,b = map(int,row[:4])
                lookup[(r << 16) + (g << 8) + b] = pid
                terrain[pid] = row[6] if row[4]=="land" else row[4]
    ids = lookup[(rgb[:,:,0].astype("uint32") << 16) + (rgb[:,:,1].astype("uint32") << 8) + rgb[:,:,2]]
    return ids, terrain


def atlas():
    import numpy as np
    from PIL import Image
    root = HERE.parents[1] / "map"
    ids, terrain = province_grid()
    h, w = ids.shape
    flat = ids.ravel()
    count = np.bincount(flat)
    xs = np.bincount(flat, weights=np.tile(np.arange(w), h))
    ys = np.bincount(flat, weights=np.repeat(np.arange(h), w))
    locations = {int(i):[round(xs[i]/count[i]),round(ys[i]/count[i]),terrain.get(i,"")] for i in np.flatnonzero(count)}
    colors = {"sea":"#233e50","lake":"#294957","forest":"#586858","marsh":"#596e66",
              "urban":"#92877a","mountain":"#79776d","hills":"#83826c"}
    palette = np.zeros((max(terrain)+1,3),dtype=np.uint8)
    for pid,t in terrain.items():
        palette[pid] = list(bytes.fromhex(colors.get(t,"#80846f")[1:]))
    raster = palette[ids]
    edges = ids[:,1:] != ids[:,:-1]
    raster[:,1:][edges] = raster[:,1:][edges] * 0.70
    edges = ids[1:] != ids[:-1]
    raster[1:][edges] = raster[1:][edges] * 0.70
    buffer = io.BytesIO()
    Image.fromarray(raster).resize((w//2,h//2),Image.Resampling.LANCZOS).save(buffer,"PNG",optimize=True)
    names_file = root.parent/"localisation/russian/victory_points_l_russian.yml"
    names = dict(re.findall(r'VICTORY_POINTS_(\d+):\d*\s+"([^"]+)"', names_file.read_text(encoding="utf-8-sig")))
    return dict(w=w,h=h,loc=locations,names=names,image=base64.b64encode(buffer.getvalue()).decode())


def build(args):
    frames = {}
    paths = []
    for source in args.saves:
        if source.is_dir():
            paths.extend(source.glob("*.hoi4.gz"))
        else:
            paths.append(source)
    if not paths:
        raise ValueError("В архиве нет записанных кадров.")
    for path in paths:
        raw, stamp, digest = payload(path)
        if stamp in frames:
            if frames[stamp]["sha256"] != digest:
                raise ValueError(f"Два разных сейва на {stamp}. Соберите варианты A и B отдельно.")
            continue
        frames[stamp] = frame(raw, stamp, digest, args.tags)
    ordered = sorted(frames.values(),key=lambda f:tuple(map(int,f["date"].split("."))))
    if len({f["version"] for f in ordered}) != 1:
        raise ValueError("Входные сейвы имеют разные версии или контрольные суммы игры.")
    write_map(args.out, atlas(), ordered, args.tags)
    if args.journal:
        write_journal(ordered, args.journal)
    print(args.out, len(ordered), "frames")


def publish_file(temporary, destination):
    # Windows can deny replacement while the dashboard is reading the old file.
    for attempt in range(21):
        try:
            temporary.replace(destination)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == 20:
                raise
            time.sleep(0.1)


def write_map(out, terrain, ordered, tags):
    data = dict(map=terrain, frames=ordered, tags=tags)
    encoded = json.dumps(data, ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    page = (HERE/"replay.html").read_text(encoding="utf-8").replace("/* REPLAY_SCRIPT */",(HERE/"replay.js").read_text(encoding="utf-8")).replace("<!-- REPLAY_DATA -->",encoded)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as tmp:
        tmp.write(page.encode("utf-8"))
    publish_file(Path(tmp.name), out)


def write_journal(frames, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    previous = {}
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, mode="w", encoding="utf-8") as stream:
        for frame_data in frames:
            current = frame_data["units"]
            for key in sorted(previous.keys() | current.keys()):
                old, new = previous.get(key), current.get(key)
                if not old or not new:
                    changes = {"record": "present" if new else "absent", "pos": (new or old)["pos"]}
                else:
                    watched = ("pos", "orders", "path", "battles", "organisation", "strength",
                               "dig_in", "army_current_supply_ratio", "retreat", "strategic_redeployment")
                    changes = {k: {"before": old.get(k), "after": new.get(k)} for k in watched if old.get(k) != new.get(k)}
                if changes:
                    row = dict(date=frame_data["date"], sha256=frame_data["sha256"], unit=key, changes=changes)
                    stream.write(json.dumps(row, ensure_ascii=False)+"\n")
            previous = current
    Path(stream.name).replace(dest)

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="mode",required=True)
    record = commands.add_parser("record")
    record.add_argument("source",type=Path)
    record.add_argument("dest",type=Path)
    replay = commands.add_parser("build")
    replay.add_argument("saves",type=Path,nargs="+")
    replay.add_argument("--tags",nargs="+",default=["RUS","UKR"])
    replay.add_argument("--out",type=Path,required=True)
    replay.add_argument("--journal",type=Path,help="Write observed changes to JSON Lines")
    options = cli.parse_args()
    try:
        if options.mode=="record":
            archive(options.source,options.dest)
        else:
            outputs = [p.resolve() for p in (options.out,options.journal) if p]
            if len(set(outputs)) != len(outputs) or any(p.suffix.lower() in (".gz",".hoi4") for p in outputs):
                cli.error("Для HTML и журнала нужны разные выходные файлы за пределами форматов сейва.")
            build(options)
    except (OSError,ValueError) as exc:
        cli.exit(1,f"{exc}\n")
    except KeyboardInterrupt:
        cli.exit(0)
