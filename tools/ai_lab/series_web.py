"""HTTP-facing settings and restricted result files for the local series editor."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from series import DEFAULT_BOOKMARK, EXAMPLE, bookmarks, numeric_defines, validate_config

BASE_FIELDS = {"variants", "country", "target", "after", "end", "repeats", "timeout_seconds"}
SERIES_ID = re.compile(r"[0-9]{14}[0-9a-f]{6}")
RUN_ID = re.compile(r"run[0-9]{3,}")
RESULT = re.compile(r"/runs/([0-9]{14}[0-9a-f]{6})/(index\.html|status\.js|run[0-9]{3,}/"
                    r"(?:live\.html|replay\.html|movement\.jsonl|receipt\.json|runner\.log|saves/\d{1,4}(?:\.\d{1,2}){3}\.hoi4))")
MIME = {".html":"text/html", ".js":"text/javascript", ".jsonl":"application/x-ndjson",
        ".json":"application/json", ".log":"text/plain"}


def defaults():
    return json.loads(EXAMPLE.read_text(encoding="utf-8-sig"))


def directory(cfg, key):
    return (EXAMPLE.parent / cfg[key]).resolve()


def read_status(folder):
    prefix = "window.seriesUpdate("
    data = (folder / "status.js").read_text(encoding="utf-8").strip()
    if data.startswith(prefix) and data.endswith(");"):
        return json.loads(data[len(prefix):-2])
    return []


def finish(settings):
    series, run = settings.get("series", ""), settings.get("run", "")
    if not (isinstance(series, str) and SERIES_ID.fullmatch(series)
            and isinstance(run, str) and RUN_ID.fullmatch(run)):
        raise ValueError("Выберите текущий прогон.")
    output = directory(defaults(), "output")
    folder = (output / series / run).resolve()
    if not folder.is_relative_to(output) or not folder.is_dir():
        raise ValueError("Прогон недоступен.")
    row = next((r for r in read_status(folder.parent) if r["id"] == run), {})
    if not row.get("continuous") or row.get("status") not in ("Запуск игры", "Идёт прогон"):
        raise ValueError("Этот прогон уже завершён или остановится в выбранную дату.")
    (folder / "finish.request").touch()
    return {"ok": True}


def options():
    cfg = defaults()
    output = directory(cfg, "output")
    previous = sorted((p.name for p in output.glob("*") if re.fullmatch(r"[0-9]{14}[0-9a-f]{6}",p.name)
                       and (p/"index.html").is_file()), reverse=True)
    settings = {k: cfg[k] for k in BASE_FIELDS}
    settings["cadence"] = cfg.get("cadence", "daily")
    settings["bookmark"] = cfg.get("bookmark", DEFAULT_BOOKMARK)
    seed = directory(cfg, "seed") if cfg.get("seed") else None
    return {"settings": settings, "defines": sorted(numeric_defines(directory(cfg, "game"))),
            "bookmarks": bookmarks(), "seed": seed.name if seed and seed.is_file() else None,
            "recent": previous[:10]}


def result_file(match):
    folder = directory(defaults(), "output")
    path = (folder / match[1] / match[2]).resolve()
    if path.is_relative_to(folder) and path.is_file():
        return path
    return None


def launch(settings):
    if (not isinstance(settings, dict) or not BASE_FIELDS <= settings.keys() <= (BASE_FIELDS | {"bookmark", "cadence"})
            or not isinstance(settings.get("bookmark", ""), str)):
        raise ValueError("Форма серии содержит неполный или неизвестный набор полей.")
    if not isinstance(settings["variants"],list) or type(settings["repeats"]) is not int:
        raise ValueError("Проверьте варианты и число повторов.")
    for key in ("after", "end"):
        if key == "end" and settings[key] is None:
            continue
        if not isinstance(settings[key], str) or not re.fullmatch(r"\d{1,4}\.\d{1,2}\.\d{1,2}", settings[key]):
            raise ValueError("Введите игровую дату в формате год.месяц.день.")
    if len(settings["variants"])*settings["repeats"] > 10000:
        raise ValueError("За один запуск через браузер доступно до 10 000 прогонов.")
    spec,_ = validate_config({**defaults(), **settings},EXAMPLE.parent)
    processes = subprocess.run(["tasklist.exe", "/FI", "IMAGENAME eq hoi4.exe", "/FO", "CSV", "/NH"],
                               capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if b'"hoi4.exe",' in processes.stdout.lower():
        raise ValueError("HOI4 уже запущена. Дождитесь завершения текущей партии или серии и повторите запуск.")
    with tempfile.TemporaryDirectory(prefix="hoi4series") as folder:
        config = Path(folder)/"launch.json"
        config.write_text(json.dumps(spec,default=str,ensure_ascii=False),encoding="utf-8")
        process = subprocess.Popen([sys.executable, "-X", "utf8", "-B", str(EXAMPLE.with_name("series.py")), str(config)],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace")
        # The worker prints its index only after locking the queue and copying the configuration.
        with process.stdout as output:
            line = output.readline().strip()
        index = Path(line)
        if index.parent.parent != spec["output"] or index.name != "index.html" or not index.is_file():
            process.wait()
            raise ValueError(line or "Не удалось запустить серию.")
        return "/runs/" + index.parent.name + "/index.html"
