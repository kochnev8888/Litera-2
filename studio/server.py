"""Local studio for building and inspecting TrueType fonts."""
import argparse
import getpass
import json
import math
import os
import subprocess
import sys
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor" / "fonttools.zip"))

from families import BASES, build
from importer import describe, transform
from style import default_provider, interpret

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
BOUNDS = {"weight": (300, 800), "width": (75, 125), "tracking": (-35, 100), "slant": (-12, 12), "roundness": (0, 1)}
DEFAULTS = {"weight": 500, "width": 100, "tracking": 0, "slant": 0, "roundness": 0.25}
FONT_LIMIT = 4 * 1024 * 1024


def parameters(raw, imported=False):
    allowed = set(BOUNDS) | {"name"}
    if not imported:
        allowed.add("base")
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise ValueError("Неизвестные параметры шрифта.")
    result = {}
    if not imported:
        base = raw.get("base", "display")
        if not isinstance(base, str) or base not in BASES:
            raise ValueError("Неизвестная базовая гарнитура.")
        result["base"] = base
    for key, (low, high) in BOUNDS.items():
        if imported and key in ("roundness", "weight") and key not in raw:
            continue
        if key == "weight":
            if imported:
                low, high = 1, 1000
            else:
                low, high = BASES[base]["weightMin"], BASES[base]["weightMax"]
        value = float(raw.get(key, DEFAULTS[key]))
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"Параметр {key} вне диапазона {low}…{high}.")
        result[key] = value
    name = raw.get("name", "Litera Studio")
    if not isinstance(name, str) or not name.strip() or len(name) > 60 or not name.isprintable():
        raise ValueError("Введите имя семейства длиной до 60 символов.")
    return dict(result, name=name.strip())


class Handler(BaseHTTPRequestHandler):
    def allow_api_request(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        return (host in {f"127.0.0.1:{port}", f"localhost:{port}"}
                and self.headers.get("Origin") in (None, f"http://{host}")
                and self.headers.get_content_type() == "application/json")

    def send_bytes(self, status, data, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def json(self, status, obj):
        self.send_bytes(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        item = ASSETS.get(urlsplit(self.path).path)
        if item is None:
            return self.json(404, {"error": "Страница не найдена."})
        self.send_bytes(200, (STATIC / item[0]).read_bytes(), item[1])

    def do_POST(self):
        path = urlsplit(self.path)
        try:
            size = int(self.headers.get("Content-Length", 0))
            binary = path.path in ("/api/import", "/api/transform")
            if not 0 < size <= (FONT_LIMIT if binary else 16384):
                raise ValueError("Некорректный размер запроса. Максимальный размер шрифта — 4 МиБ.")
            data = self.rfile.read(size)
            if path.path == "/api/import":
                return self.json(200, describe(data))
            if path.path == "/api/transform":
                params = parameters({k: v[-1] for k, v in parse_qs(path.query).items()}, imported=True)
                font = transform(data, params)
            elif path.path in ("/api/style", "/api/generate"):
                body = json.loads(data)
                if path.path == "/api/style":
                    provider = self.server.provider
                    if provider == "api" and not self.allow_api_request():
                        return self.json(403, {"error": "Откройте Литеру по адресу из терминала."})
                    prompt = body.get("prompt") if isinstance(body, dict) else None
                    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1000:
                        raise ValueError("Введите описание длиной до 1000 символов.")
                    # Automatic previews must never consume API credit.
                    mode = "rules" if provider == "api" and body.get("preview") is not False else provider
                    result = interpret(prompt.strip(), provider=mode, api_key=self.server.api_key)
                    return self.json(200, {**result, "provider": provider, "bases": BASES})
                font = build(parameters(body))
            else:
                return self.json(404, {"error": "Метод не найден."})
            self.send_bytes(200, font, "font/ttf")
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, TypeError) as exc:
            self.json(400, {"error": str(exc)})
        except Exception:
            self.log_error("Ошибка обработки шрифта")
            self.json(500, {"error": "Не удалось собрать шрифт."})


API_KEY_DIALOG = """
const app = Application.currentApplication();
app.includeStandardAdditions = true;
app.displayDialog("Ключ OpenAI API", {
    withTitle: "Литера",
    defaultAnswer: "",
    hiddenAnswer: true,
    buttons: ["Отмена", "Запустить"],
    defaultButton: "Запустить",
    cancelButton: "Отмена"
}).textReturned;
"""


def prompt_api_key(open_browser):
    if sys.platform == "darwin" and open_browser:
        print("Введите ключ только в отдельном окне «Литера».", flush=True)
        dialog = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", API_KEY_DIALOG],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        if dialog.returncode:
            raise EOFError
        return dialog.stdout.strip()
    with warnings.catch_warnings():
        # getpass otherwise falls back to reading the key with echo enabled.
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Ключ OpenAI API (ввод скрыт): ").strip()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Литера · Студия шрифтов", allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--ollama", dest="provider", action="store_const", const="ollama",
                       help="Локальная Ollama, по умолчанию qwen2.5:3b")
    modes.add_argument("--api", dest="provider", action="store_const", const="api",
                       help="OpenAI API, ключ из OPENAI_API_KEY или скрытого ввода")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args(argv)
    args.provider = args.provider or default_provider()
    args.api_key = None
    if args.provider == "api":
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key and sys.stdin.isatty():
            try:
                key = prompt_api_key(args.open_browser)
            except (KeyboardInterrupt, EOFError):
                parser.exit(1, "\nЗапуск отменён.\n")
            except (getpass.GetPassWarning, OSError):
                parser.error("Скрытый ввод недоступен. Запуск остановлен. Можно задать OPENAI_API_KEY.")
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            parser.error("Для --api нужен ключ OpenAI. Задайте OPENAI_API_KEY или введите ключ в терминале.")
        args.api_key = key
    return args


if __name__ == "__main__":
    args = parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.provider = args.provider
        server.api_key = args.api_key
        labels = {"api": "OpenAI API", "ollama": "Ollama", "rules": "локальные правила"}
        print(f"Режим подбора — {labels[args.provider]}")
        print(f"Литера · http://127.0.0.1:{server.server_port}", flush=True)
        if args.open_browser:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{server.server_port}")

        server.serve_forever()
