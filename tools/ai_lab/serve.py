"""Run the local HOI4 AI scenario lab with Python 3.10 or newer."""

import argparse
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import socket
import webbrowser
from urllib.request import urlopen
from urllib.parse import parse_qs, unquote, urlsplit
import comparison
import series_web

from model import CATALOG, ScenarioError, evaluate


HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "docs" / "ai"
PUBLIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/series": ("series-editor.html", "text/html"),
    "/series-editor.js": ("series-editor.js", "text/javascript"),
    "/series-editor.css": ("series-editor.css", "text/css"),
    "/compare": ("compare.html", "text/html"),
    "/compare.js": ("compare.js", "text/javascript"),
    "/compare.css": ("compare.css", "text/css"),
}
DOCUMENTS = {
    "README.md": "Оглавление",
    "fronts.md": "Фронты и театры",
    "positions.md": "Позиция дивизии",
    "template-selection.md": "Смена шаблонов",
    "adaptive.md": "Фазы ИИ",
    "scenarios.md": "Сценарии мода",
    "scenario-results.md": "Прогоны сценариев",
    "offensive.md": "Наступление и оборона",
    "modding.md": "Скрипты",
    "playtests.md": "Прогоны",
    "replay.md": "Карта прогона",
    "series.md": "Серии прогонов",
}
MAX_BODY = 64 * 1024
HEADING = re.compile(r"^(#{1,6}) (.+)$")
RULE_ID = re.compile(r"^[A-Z]{2}-[A-Z0-9]+\b")


def document_page(source):
    """Provide stable rule anchors in a safe, readable Markdown source view."""
    parts = []
    pending = []
    fenced = False
    for line in source.splitlines():
        heading = HEADING.fullmatch(line) if not fenced else None
        if heading:
            if pending:
                text = "\n".join(pending).strip()
                parts.append(f"<pre>{escape(text)}</pre>")
                pending.clear()
            level = len(heading[1])
            title = heading[2]
            rule_id = RULE_ID.match(title)
            anchor = f' id="{rule_id[0].lower()}"' if rule_id else ""
            parts.append(f"<h{level}{anchor}>{escape(title)}</h{level}>")
        else:
            pending.append(line)
        if line.startswith("```"):
            fenced = not fenced
    if pending:
        text = "\n".join(pending).strip()
        parts.append(f"<pre>{escape(text)}</pre>")
    body = "\n".join(parts)
    links = " ".join(f'<a href="/docs/{name}">{escape(title)}</a>' for name, title in DOCUMENTS.items())
    return f'''<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Справочник ИИ HOI4</title><link rel="stylesheet" href="/style.css">
<main class="reference"><nav class="reference-nav" aria-label="Главы справочника">
<a href="/">← Модель сценариев</a> {links}</nav>{body}</main></html>'''


class LabServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LabHandler(BaseHTTPRequestHandler):
    def reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reply_json(self, status, value):
        self.reply(status, json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"), "application/json")

    def local_request(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts}):
            return True
        self.reply_json(403, {"error": "Откройте локальный адрес из сообщения сервера."})
        return False

    def do_GET(self):
        if not self.local_request():
            return
        url = urlsplit(self.path)
        route = url.path
        if route == "/api/catalog":
            self.reply_json(200, CATALOG)
        elif route == "/scenarios" and (DOCS / "scenario-review.html").is_file():
            self.reply(200, (DOCS / "scenario-review.html").read_bytes(), "text/html")
        elif route == "/api/series/options":
            try:
                self.reply_json(200, series_web.options())
            except (OSError, ValueError) as exc:
                self.reply_json(500, {"error": str(exc)})
        elif route == "/api/compare/runs":
            self.reply_json(200, [entry for entry, _ in comparison.available_runs()])
        elif route == "/api/compare":
            query = parse_qs(url.query)
            try:
                left = query.get("left", [""])[0]
                right = query.get("right", [""])[0]
                self.reply_json(200, comparison.compare(left, right, include_map=query.get("map") != ["0"]))
            except (OSError, ValueError, KeyError) as exc:
                self.reply_json(400, {"error": str(exc)})
        elif match := series_web.RESULT.fullmatch(route):
            path = series_web.result_file(match)
            if path and path.suffix == ".hoi4":
                with path.open("rb") as save:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
                    self.send_header("Content-Length", str(path.stat().st_size))
                    self.end_headers()
                    shutil.copyfileobj(save, self.wfile)
            elif path:
                self.reply(200, path.read_bytes(), series_web.MIME[path.suffix])
            else:
                self.reply_json(404, {"error": "Файл результата ещё не создан."})
        elif route in PUBLIC:
            name, mime = PUBLIC[route]
            self.reply(200, (HERE / name).read_bytes(), mime)
        elif route.startswith("/docs/") and (name := unquote(route[6:])) in DOCUMENTS and (DOCS / name).is_file():
            source = (DOCS / name).read_text(encoding="utf-8")
            self.reply(200, document_page(source).encode("utf-8"), "text/html")
        else:
            self.reply_json(404, {"error": "Страница не найдена."})

    def do_POST(self):
        if not self.local_request():
            return
        launching = self.path == "/api/series/start"
        finishing = self.path == "/api/series/finish"
        if (launching or finishing) and self.headers.get("Origin") != "http://" + self.headers["Host"]:
            self.reply_json(403, {"error": "Запускайте серию с локальной страницы лаборатории."})
            return
        if self.path != "/api/evaluate" and not (launching or finishing):
            self.reply_json(404, {"error": "Команда не найдена."})
            return
        if self.headers.get_content_type() != "application/json":
            self.reply_json(415, {"error": "Ожидается сценарий в JSON."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ScenarioError("Размер сценария должен быть от 1 до 65 536 байт.")
            payload = json.loads(self.rfile.read(size))
            if launching:
                result = {"url": series_web.launch(payload)}
            elif finishing:
                if not isinstance(payload, dict):
                    raise ValueError("Выберите текущий прогон.")
                result = series_web.finish(payload)
            else:
                result = evaluate(payload)
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
            message = str(exc) if launching or finishing or isinstance(exc, ScenarioError) else "Некорректный JSON."
            self.reply_json(400, {"error": message})
        else:
            self.reply_json(200, result)

    def log_message(self, format, *args):
        # Moment-to-moment changes in the local form should not flood the terminal.
        if len(args) >= 2 and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open-series", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    try:
        listener = LabServer(("127.0.0.1", args.port), LabHandler)
    except OSError:
        if not args.open_series:
            raise
        with urlopen(url + "/api/series/options", timeout=5) as response:
            if "defines" not in json.load(response):
                raise
        webbrowser.open(url + "/series")
        return
    with listener as server:
        print(f"HOI4 AI Lab - http://127.0.0.1:{server.server_port}/", flush=True)
        if args.open_series:
            webbrowser.open(url + "/series")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
