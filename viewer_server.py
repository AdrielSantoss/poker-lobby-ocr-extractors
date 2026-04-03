import json
import subprocess
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pygetwindow as gw

ROOT_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8765

SCRIPT_MAP = {
    "pokerstars": ROOT_DIR / "pokerstars.py",
    "ggpoker": ROOT_DIR / "ggpoker.py",
}

OUTPUT_JSON_MAP = {
    "pokerstars": ROOT_DIR / "mesas.json",
    "ggpoker": ROOT_DIR / "mesas_ggpoker.json",
}

WINDOW_VALIDATORS = {
    "pokerstars": {
        "title_part": "Lobby PokerStars",
        "exclude_title_parts": ["Visual Studio Code", "Code"],
    },
    "ggpoker": {
        "title_part": "GGPoker",
        "exclude_title_parts": ["Visual Studio Code", "Code"],
    },
}


def is_window_available(source: str) -> bool:
    config = WINDOW_VALIDATORS[source]
    windows = gw.getWindowsWithTitle(config["title_part"])
    excludes = [x.lower() for x in config.get("exclude_title_parts", []) if x]

    for window in windows:
        title = (window.title or "").lower()
        if any(ex in title for ex in excludes):
            continue
        return True

    return False


def minimize_app_window(source: str) -> bool:
    config = WINDOW_VALIDATORS[source]
    windows = gw.getWindowsWithTitle(config["title_part"])
    excludes = [x.lower() for x in config.get("exclude_title_parts", []) if x]

    for window in windows:
        title = (window.title or "").lower()
        if any(ex in title for ex in excludes):
            continue
        try:
            if not window.isMinimized:
                window.minimize()
            return True
        except Exception:
            return False

    return False


def get_health_payload() -> dict:
    apps = {}
    for source in WINDOW_VALIDATORS:
        apps[source] = {
            "open": is_window_available(source),
        }
    return {"ok": True, "apps": apps}


def run_extractor(source: str):
    script_path = SCRIPT_MAP[source]
    process = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    minimized = minimize_app_window(source)
    return {
        "source": source,
        "returncode": process.returncode,
        "stdout": process.stdout,
        "stderr": process.stderr,
        "ok": process.returncode == 0,
        "skipped": False,
        "window_minimized": minimized,
    }


def clear_output_jsons() -> None:
    for output_path in OUTPUT_JSON_MAP.values():
        output_path.write_text("[]\n", encoding="utf-8")


class ViewerHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT_DIR), **kwargs)

    def end_json(self, payload: dict, status: int = HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/health":
            self.end_json(get_health_payload())
            return

        super().do_GET()

    def do_POST(self):
        if self.path != "/api/refresh":
            self.end_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
            return

        content_length = int(self.headers.get("Content-Length", "0") or 0)
        raw_body = self.rfile.read(content_length) if content_length else b"{}"

        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.end_json({"ok": False, "error": "JSON inválido"}, HTTPStatus.BAD_REQUEST)
            return

        source = payload.get("source", "all")
        if source == "all":
            targets = ["pokerstars", "ggpoker"]
        elif source in SCRIPT_MAP:
            targets = [source]
        else:
            self.end_json({"ok": False, "error": "Fonte inválida"}, HTTPStatus.BAD_REQUEST)
            return

        # Always start from clean files to avoid stale rows from previous runs.
        clear_output_jsons()

        results = []
        for target in targets:
            if not is_window_available(target):
                results.append(
                    {
                        "source": target,
                        "returncode": 0,
                        "stdout": "",
                        "stderr": "",
                        "ok": True,
                        "skipped": True,
                        "reason": "app fechado",
                    }
                )
                continue

            try:
                results.append(run_extractor(target))
            except subprocess.TimeoutExpired:
                results.append(
                    {
                        "source": target,
                        "returncode": -1,
                        "stdout": "",
                        "stderr": "Tempo limite excedido durante a extração.",
                        "ok": False,
                        "skipped": False,
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "source": target,
                        "returncode": -1,
                        "stdout": "",
                        "stderr": str(exc),
                        "ok": False,
                        "skipped": False,
                    }
                )

        executed = [item for item in results if not item.get("skipped")]
        ok = bool(executed) and all(item["ok"] for item in executed)
        self.end_json({"ok": ok, "results": results})


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), ViewerHandler)
    print(f"Viewer disponível em http://{HOST}:{PORT}/viewer/index.html")
    server.serve_forever()
