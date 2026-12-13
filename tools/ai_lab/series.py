"""Run a queue of isolated East-Showdown experiments on Windows."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from uuid import uuid4
import webbrowser

from experiments.prepare_probe import prepare
from replay import HERE, atlas, frame, payload, publish_file, write_journal, write_map

REPO = HERE.parents[1]
EXAMPLE = HERE / "series.json"
DEFAULT_BOOKMARK = "EAST_SHOWDOWN_2022_04_15"
BOOKMARKS = REPO / "common/bookmarks"


def game_date(value):
    return date(*map(int, value.split(".")))


def dotted(day):
    return f"{day.year}.{day.month}.{day.day}"


def bookmarks():
    result = {}
    for path in sorted(BOOKMARKS.glob("EAST_SHOWDOWN_????_??_??.txt")):
        match = re.search(r"(?m)^\s*date\s*=\s*(\d+\.\d+\.\d+)\.\d+\b",
                          path.read_text(encoding="utf-8-sig"))
        if match:
            result[path.stem] = dotted(game_date(match[1]))
    return result


def numeric_defines(game):
    vanilla = (game/"common/defines/00_defines.lua").read_text(encoding="utf-8-sig", errors="replace")
    sections = re.split(r"(?m)^\s*(N\w+)\s*=\s*\{", vanilla)
    return {f"{group}.{key}" for group, values in zip(sections[1::2], sections[2::2])
            for key in re.findall(r"(?m)^\s*([A-Z0-9_]+)[ \t]*=[ \t]*[+-]?(?:\d|\.\d)", values)}


def read_config(path):
    return validate_config(json.loads(path.read_text(encoding="utf-8-sig")), path.resolve().parent)


def validate_config(config, base):
    spec = dict(config)
    allowed = {"game", "working_directory", "seed", "bookmark", "output", "country", "target", "after", "end",
               "repeats", "timeout_seconds", "variants", "cadence"}
    if extra := spec.keys() - allowed:
        raise ValueError(f"Неизвестные поля серии: {sorted(extra)}")
    for name in ("game", "working_directory", "output"):
        spec[name] = (base / spec[name]).resolve()
    if not (spec["game"] / "hoi4.exe").is_file() or not spec["working_directory"].is_dir():
        raise ValueError("Проверьте пути к игре и её рабочему каталогу.")
    end = game_date(spec["end"]) if spec["end"] is not None else None
    if spec.get("cadence", "daily") not in ("daily", "hourly", "monthly", "forward"):
        raise ValueError("Неизвестный режим записи.")
    if spec.get("cadence") == "forward" and end is None:
        raise ValueError("Ускоренная перемотка требует конечной даты.")
    if spec.get("cadence") == "monthly" and end and end.day != 1:
        raise ValueError("Для ежемесячной записи укажите первое число месяца.")
    game_date(spec["after"])
    for name in ("country", "target"):
        if not re.fullmatch(r"[A-Z][A-Z0-9]{2}", spec[name]):
            raise ValueError(f"Некорректный тег {name}")
    if spec["country"] == spec["target"]:
        raise ValueError("Задайте разные страны.")
    for key, minimum in (("repeats", 1), ("timeout_seconds", 30)):
        if type(spec[key]) is not int or not minimum <= spec[key] <= 2147483647:
            raise ValueError(f"Недопустимое значение {key}")
    if not isinstance(spec["variants"], list) or not spec["variants"]:
        raise ValueError("Нужен хотя бы один вариант.")
    if spec.get("bookmark"):
        start = bookmarks().get(spec["bookmark"])
        if start is None:
            raise ValueError("Выберите стартовую дату East-Showdown из списка.")
        spec["seed"] = None
        digest = None
        earliest = game_date(start) + timedelta(days=1)
        if len(spec["variants"]) * spec["repeats"] > 1:
            earliest += timedelta(days=1)
        if end and end < earliest:
            raise ValueError(f"Выберите день окончания начиная с {earliest:%d.%m.%Y}.")
    else:
        spec["seed"] = (base / spec["seed"]).resolve()
        _, stamp, digest = payload(spec["seed"])
        if end and end <= game_date(stamp.rsplit(".", 1)[0]):
            raise ValueError("День окончания должен быть позже исходного сейва.")
    names = set()
    known = numeric_defines(spec["game"])
    for variant in spec["variants"]:
        if not isinstance(variant, dict) or any(
            not isinstance(variant.get(key, {}), dict) for key in ("defines", "front_control")
        ):
            raise ValueError("Вариант, defines и front_control должны быть объектами JSON.")
        if variant.keys() - {"name","defines","front_control"}:
            raise ValueError("Неизвестное поле варианта.")
        name = variant["name"]
        if not isinstance(name,str) or not name.strip() or name in names:
            raise ValueError("Имена вариантов должны быть непустыми и уникальными.")
        names.add(name)
        for key, value in variant.get("defines", {}).items():
            if key == "NMilitary.PLAN_COHESION_WEIGHTS":
                if not (isinstance(value, list) and len(value) == 4 and
                        all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in value)):
                    raise ValueError("Для PLAN_COHESION_WEIGHTS нужны четыре положительных числа.")
                continue
            if key not in known or type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"Ожидается имя базового define и конечное число: {key}")
        for key, value in variant.get("front_control", {}).items():
            choices = {"execute_order": ("yes","no"), "manual_attack": ("yes","no"),
                       "execution_type": ("careful","balanced","rush","rush_weak")}
            if key=="priority" and type(value) is int and -2147483648 <= value <= 2147483647:
                continue
            if key not in choices or value not in choices[key]:
                raise ValueError(f"Некорректное поле front_control: {key}")
    return spec, digest


def publish(folder, rows):
    target = folder / "status.js"
    temp = target.with_suffix(".tmp")
    temp.write_text("window.seriesUpdate("+json.dumps(rows,ensure_ascii=True)+");",encoding="utf-8")
    publish_file(temp, target)


def record_positions(folder, observed):
    # Publish one complete frame at a time for live comparison.
    file = folder / (observed["date"] + ".json")
    temp = file.with_suffix(".tmp")
    data = {key: {field: unit[field] for field in ("tag", "pos", "dig_in", "name") if field in unit}
            for key, unit in observed["units"].items()}
    for key, unit in observed["units"].items():
        if unit["path"]:
            data[key]["next"] = unit["path"][0]
    temp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    publish_file(temp, file)


def check_loaded_mods(profile):
    text = (profile / "logs/system.log").read_text(encoding="utf-8-sig", errors="replace")
    loaded = {name.strip() for name in re.findall(r"(?m)Active Mod: (.+)$", text)}
    for filename in ("ai_lab_east.mod", "ai_lab_probe.mod"):
        descriptor = (profile / "mod" / filename).read_text(encoding="utf-8-sig")
        name = re.search(r'(?m)^name\s*=\s*"([^"]+)"', descriptor)
        if not name or name[1] not in loaded:
            raise ValueError(f"Журнал игры не подтвердил загрузку {filename}.")


def latest_game_stamp(profile):
    """A log timestamp is progress only, never publish it as a complete frame."""
    try:
        with (profile / "logs/game.log").open("rb") as log:
            log.seek(max(0,log.seek(0,2)-16384))
            found = re.findall(rb'\[(\d{4}\.\d+\.\d+\.\d+)\]',log.read())
    except OSError:
        return None
    return found[-1].decode("ascii") if found else None


def check_bookmark(profile, expected):
    log = (profile / "logs/game.log").read_text(encoding="utf-8-sig", errors="replace")
    dates = re.findall(r"Start-date:\s*(\d+\.\d+\.\d+)\.\d+", log)
    if not dates or dotted(game_date(dates[-1])) != expected:
        raise ValueError(f"Игра не подтвердила старт с {expected}.")


@contextmanager
def queue_lock():
    import msvcrt
    path = Path(os.environ["LOCALAPPDATA"])/"Temp"/"Hoi4AiSeries.lock"
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:
            raise ValueError("Уже запущена серия HOI4.") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def run_bookmark(spec):
    if spec.get("bookmark"):
        return spec["bookmark"]
    # Use the campaign's original bookmark for a saved-game continuation.
    # Its current date can be months after the scenario start.
    with spec["seed"].open("rb") as stream:
        start = re.search(rb'(?m)^start_date="(\d+\.\d+\.\d+)\.\d+"', stream.read(65536))
    if start:
        day = dotted(game_date(start[1].decode()))
        for name, stamp in bookmarks().items():
            if stamp == day:
                return name
    return DEFAULT_BOOKMARK


def run_variant(spec, digest, result, profile, row, notify, terrain):
    variant = row["settings"]
    tags = [spec["country"], spec["target"]]
    args = SimpleNamespace(profile=profile, mode="series",variant="run",country=tags[0],target=tags[1],
        other=None,request_state=None,seed=spec["seed"],east=REPO,east_version="1.20.*",
        only_bookmark=BOOKMARKS/f"{run_bookmark(spec)}.txt",after=spec["after"],
        declare_wars=False,front_control=variant.get("front_control",{}),defines=variant.get("defines",{}))
    result.mkdir()
    manifest = prepare(args)
    manifest["cadence"] = spec.get("cadence", "daily")
    (profile/"ai-lab-probe.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    if manifest["seed_sha256"] != digest:
        raise ValueError("Исходный сейв изменился во время серии.")
    (result/"settings.json").write_text(json.dumps(manifest,indent=2), encoding="utf-8")
    archive = result/"saves"
    archive.mkdir()
    positions = result / "positions"
    positions.mkdir()
    runner = HERE/"experiments/run_probe.ps1"
    shell = shutil.which("pwsh") or "powershell.exe"
    command = [shell,"-NoProfile","-ExecutionPolicy","Bypass","-File",str(runner),
               "-GameDirectory",str(spec["game"]),"-WorkingDirectory",str(spec["working_directory"]),
               "-Profile",str(profile),"-ArchiveDirectory",str(archive),
               "-TimeoutSeconds",str(spec["timeout_seconds"])]
    if spec["end"] is None:
        command += ["-FinishSignal", str(result / "finish.request")]
    else:
        command += ["-CaptureDay", spec["end"]]
    hourly = spec.get("cadence") == "hourly"
    if hourly:
        command += ["-HourRecorderPython", sys.executable]
    elif spec.get("cadence") == "monthly":
        command += ["-AutosaveInterval", "MONTHLY"]
    elif spec.get("cadence") == "forward":
        command += ["-DisplayHelperPython", sys.executable, "-FastForward"]
    row["status"]="Запуск игры"
    notify()
    frames = []
    seen = set()
    first_hour = previous_hour = None
    with (result/"runner.log").open("w",encoding="utf-8") as log:
        proc = subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        try:
            while True:
                finished = proc.poll() is not None
                if not finished and spec.get("cadence") in ("forward","monthly"):
                    observed_time=latest_game_stamp(profile)
                    if observed_time and observed_time!=row.get("simulation_date"):
                        row["simulation_date"]=observed_time
                        row["status"]="Идёт прогон"
                        notify()
                for path in sorted(archive.glob("*.hoi4"),key=lambda p:tuple(map(int,p.stem.split(".")))):
                    if path.name in seen:
                        continue
                    raw, stamp, sha = payload(path)
                    observed = frame(raw,stamp,sha,tags)
                    frames.append(observed)
                    seen.add(path.name)
                    row["date"] = stamp
                    row["count"] = len(frames)
                    row["status"] = "Идёт прогон"
                    row["metrics"] = {}
                    for tag in tags:
                        units = [u for u in observed["units"].values() if u["tag"]==tag]
                        row["metrics"][tag] = [len(units),sum(bool(u["path"]) for u in units),
                            sum(float(u.get("dig_in",0))>0 for u in units),sum(bool(u.get("battles")) for u in units)]
                    write_map(result/"live.html",terrain,[observed],tags)
                    record_positions(positions, observed)
                    if hourly and previous_hour is not None:
                        if previous_hour != first_hour and not previous_hour.stem.endswith(".2"):
                            previous_hour.unlink()
                    if hourly:
                        if previous_hour is None:
                            first_hour = path
                        previous_hour = path
                    notify()
                if finished:
                    break
                # Hourly capture waits for acknowledgement before advancing.
                time.sleep(0.1 if hourly else 1)
        finally:
            if proc.poll() is None:
                (profile/"stop.request").touch()
                proc.wait()
            receipt_path = profile/"probe-result.json"
            if receipt_path.is_file():
                shutil.copyfile(receipt_path,result/"receipt.json")
    if proc.returncode or not receipt_path.is_file():
        if hourly and frames:
            write_map(result/"replay.html",terrain,frames,tags)
            write_journal(frames,result/"movement.jsonl")
            row["partial"] = True
        raise ValueError(f"Игра завершилась с ошибкой. Подробности в {result/'runner.log'}")
    receipt=json.loads(receipt_path.read_text(encoding="utf-8-sig"))
    if receipt["status"] == "stopped":
        row["status"] = "Остановлен"
        notify()
        return
    frames.sort(key=lambda f:tuple(map(int,f["date"].split("."))))
    if (receipt["status"]!="captured" or not receipt["isolated_system_log"] or not frames or
            frames[-1]["sha256"]!=receipt["snapshot_sha256"]):
        raise ValueError("Не совпали конечный кадр, квитанция игры или каталог журнала.")
    check_loaded_mods(profile)
    if args.seed is None and spec.get("bookmark"):
        check_bookmark(profile, bookmarks()[spec["bookmark"]])
    write_map(result/"replay.html",terrain,frames,tags)
    write_journal(frames,result/"movement.jsonl")
    row["status"]="Готово"
    notify()
    return archive / f"{receipt['observed_date']}.hoi4", receipt["snapshot_sha256"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",nargs="?",type=Path,default=EXAMPLE)
    parser.add_argument("--open",action="store_true",help="Open the progress page")
    parser.add_argument("--check",action="store_true",help="Validate without running HOI4")
    args=parser.parse_args()
    spec,digest=read_config(args.config)
    if args.check:
        print(len(spec["variants"])*spec["repeats"], "runs;", digest or spec["bookmark"])
        return
    with queue_lock():
        key=datetime.now().strftime("%Y%m%d%H%M%S")+uuid4().hex[:6]
        root=spec["output"]/key
        root.mkdir(parents=True)
        profiles=Path(os.environ["LOCALAPPDATA"])/"Temp"/("Hoi4AiSeries"+key)
        shutil.copyfile(args.config,root/"series.json")
        shutil.copyfile(HERE/"series.html",root/"index.html")
        rows=[]
        for repeat in range(1,spec["repeats"]+1):
            for variant in spec["variants"]:
                rows.append(dict(id=f"run{len(rows)+1:03d}",repeat=repeat,settings=variant,
                                 status="В очереди",count=0,continuous=spec["end"] is None,
                                 cadence=spec.get("cadence", "daily")))
        if spec["seed"] is None and len(rows) > 1:
            rows.insert(0, dict(id="run000", repeat=None, settings={"name": "Общий исходный сейв"},
                                status="В очереди", count=0))
        def notify():
            publish(root,rows)
        notify()
        print(root/"index.html",flush=True)
        if args.open:
            webbrowser.open((root/"index.html").as_uri())
        terrain=atlas()
        errors=[]
        for row in rows:
            try:
                if row["id"] == "run000":
                    first_day = game_date(bookmarks()[spec["bookmark"]]) + timedelta(days=1)
                    start_spec = {**spec, "end": dotted(first_day), "cadence": "daily"}
                    spec["seed"], digest = run_variant(
                        start_spec, None, root/row["id"], profiles/row["id"], row, notify, terrain)
                else:
                    run_variant(spec,digest,root/row["id"],profiles/row["id"],row,notify,terrain)
            except (OSError,ValueError,KeyError) as exc:
                row.update(status="Ошибка",error=str(exc))
                errors.append(str(exc))
                if row["id"] == "run000":
                    for pending in rows[1:]:
                        pending["status"] = "Отменён"
                    notify()
                    break
                notify()
            except KeyboardInterrupt:
                row.update(status="Остановлен")
                for pending in rows:
                    if pending["status"]=="В очереди":
                        pending["status"]="Отменён"
                notify()
                raise
        if errors:
            raise ValueError("\n".join(errors))


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
