"""Local app: a small web server on 127.0.0.1 that shows the page and passes its requests on.

    python -m sblib
"""
from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import APP_NAME, DATA_FOLDER, __version__, install as installs, window
from .client import Worker

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
HOST, PORT = "127.0.0.1", 8766                      # League Builder has 8765
FILES = {"/": (HERE / "ui" / "index.html", "text/html; charset=utf-8"),
         "/font": (HERE / "ui" / "fonts" / "Anton-Regular.ttf", "font/ttf"),
         "/icon": (ASSETS / "icon.png", "image/png"), "/banner": (ASSETS / "banner.svg", "image/svg+xml")}
CHANGES = {"assign", "move", "best", "undo", "use", "new", "copy", "rename", "delete", "team", "uniform", "gear"}
FIELDS = {"item", "group", "index", "from", "to", "order", "name", "values", "side", "slot"}
THEMES = ("dark", "light", "cb")
UUID = re.compile(r"[a-f0-9]{32}")
GAME_PICTURE = re.compile(r"[A-Z0-9_-]{1,80}")
OWN_PICTURES = "kits"
PICTURE_TYPES = {".png": "image/png", ".webp": "image/webp"}


def data_dir() -> Path:
    folder = Path(os.environ.get("APPDATA") or Path.home()) / DATA_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def own_pictures() -> dict[str, Path]:
    """The user's pictures of uniforms by the game's names for them, UNI_SEA-CC1H. A .png goes before a .webp."""
    try:
        files = sorted((data_dir() / OWN_PICTURES).iterdir(), key=lambda file: file.suffix.lower(), reverse=True)
    except OSError:
        return {}
    return {file.stem.upper(): file for file in files if file.suffix.lower() in PICTURE_TYPES}


def item_file(install, name: str) -> Path | None:
    """The picture of a uniform or piece of equipment: "own/NAME" is the user's, "game/NAME" the game's own, "site/<uuid>"
    from theshow.com."""
    kind, _, name = name.partition("/")
    if kind == "own":
        return own_pictures().get(name)
    if kind == "game" and GAME_PICTURE.fullmatch(name):
        return install.romfs / "CROSS" / "LIVE" / f"{name}.WEBP"
    if kind == "site" and UUID.fullmatch(name):
        return install.content / "cosmetics" / "pictures" / "equipment" / f"{name}_img.webp"
    return None


def with_pictures(install, lists: dict) -> dict:
    """The worker's lists with the user's own pictures first, and each address with the file's date and size in it, so
    that the browser takes a replaced picture for a new one."""
    own = own_pictures()
    for row in lists.get("uniforms", ()):
        if row["file"] in own:
            row["art"] = f"own/{row['file']}"
    for row in (*lists.get("uniforms", ()), *(row for rows in lists.get("gear", {}).values() for row in rows)):
        if row["art"]:
            try:
                stat = item_file(install, row["art"]).stat()
                row["art"] += f"?{stat.st_mtime_ns:x}-{stat.st_ctime_ns:x}-{stat.st_size:x}"
            except (OSError, AttributeError):
                row["art"] = ""
    return lists


def picture(content: Path, uuid: str) -> bytes | None:
    """A card's picture as fetch-cards.bat stored it: the packed one that the game gets, or else the download."""
    if not UUID.fullmatch(uuid):
        return None
    art = content / "PPSA30630" / "card-art"
    try:
        with zipfile.ZipFile(art / "packages" / f"{uuid}.zip") as z:
            return z.read(next(name for name in z.namelist() if name.endswith(".webp")))
    except (OSError, zipfile.BadZipFile, StopIteration):
        pass
    try:
        return (art / f"{uuid}.webp").read_bytes()
    except OSError:
        return None


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.worker: Worker | None = None
        try:
            self.settings = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.settings = self.settings if isinstance(self.settings, dict) else {}
        self.install = installs.find(self.settings.get("game_folder"))

    def store(self) -> None:
        (data_dir() / "settings.json").write_text(json.dumps(self.settings, indent=2), encoding="utf-8")

    def backups(self) -> Path:
        """Each install has a folder of its own: the last two parts of its path."""
        name = " ".join(self.install.root.parts[-2:]) if self.install else ""
        return data_dir() / "backups" / re.sub(r"[^\w .-]+", "", name).strip()

    def about(self) -> dict:
        found = self.install
        return dict(version=__version__, theme=self.settings.get("theme", "dark"),
                    folder=str(found.root) if found else "", kind=found.kind if found else "",
                    launch=bool(found and found.launcher), running=bool(installs.game_running()),
                    backups=str(self.backups()) if found else "")

    def close(self) -> None:
        if self.worker:
            self.worker.close()
            self.worker = None

    def ask(self, op: str, **rest) -> dict:
        if not self.install:
            return dict(error="Pick your game folder first.", setup=True)
        if not self.install.save.is_file():
            return dict(error="There is no Diamond Dynasty team in this install yet. Make one in the game first.")
        if op in CHANGES and installs.game_running():
            return dict(error="The game is running. Close it first: it keeps the squads in memory and would undo your change.")
        if self.worker and not self.worker.alive:
            self.close()
        if not self.worker:
            self.worker = Worker(self.install, str(self.backups()), str(data_dir() / "server-code.log"))
            if op != "load":        # it was closed in between: the page starts over with what is in the save
                return dict(self.worker.ask("load"), stale=True)
        return self.worker.ask(op, **rest)

    def pick(self, folder: str) -> dict:
        found = installs.find(folder)
        if not found:
            return dict(error="No Diamond Dynasty install found there. Pick the folder with mlb.exe or FastballX.exe in it; "
                              "Diamond Dynasty has to be installed.")
        self.close()
        self.install = found
        self.settings["game_folder"] = str(found.root)
        self.store()
        return dict(ok=True)

    def launch(self) -> dict:
        if installs.game_running():
            return dict(error="The game is already running.")
        exe = self.install.launcher if self.install else None
        if not exe:
            return dict(error="Couldn't find the game's launcher.")
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE" if exe.suffix == ".cmd" else "DETACHED_PROCESS", 0)
        command = ["cmd", "/c", str(exe)] if exe.suffix == ".cmd" else [str(exe)]
        subprocess.Popen(command, cwd=str(exe.parent), close_fds=True, creationflags=flags)
        return dict(ok=True)

    @staticmethod
    def show(folder: Path) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            return dict(error=f"The folder is {folder}")
        os.startfile(folder)
        return dict(ok=True)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"       # on Windows it would let a second copy of the app take the same port


class Windows:
    """How many windows show the page. Each keeps a connection open (/api/open) that ends with it, however it is closed."""
    START, RELOAD = 120, 8                      # seconds that the first one may take to come up, and a reload

    def __init__(self):
        self.lock, self.count, self.until = threading.Lock(), 0, time.monotonic() + self.START

    def change(self, by: int) -> None:
        with self.lock:
            self.count += by
            self.until = time.monotonic() + self.RELOAD

    def stay(self, connection) -> None:
        """Returns when the other end is gone."""
        self.change(1)
        try:
            while not (select.select([connection], [], [], 5)[0] and not connection.recv(1024)):
                pass
        except OSError:
            pass
        finally:
            self.change(-1)

    def wait(self, stop) -> None:
        while self.count or time.monotonic() < self.until:
            time.sleep(0.5)
        stop()


def make_handler(state: State, port: int = PORT, windows: Windows | None = None):
    hosts = (f"{HOST}:{port}", f"localhost:{port}")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json", keep=False):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=3600" if keep else "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass                                    # the page moved on before the answer arrived

        def local(self):
            """Only this PC, by name (no DNS rebinding), and only this page (no other site in the browser)."""
            return (self.headers.get("Host") in hosts
                    and self.headers.get("Origin") in (None, *(f"http://{host}" for host in hosts)))

        def do_GET(self):
            path = self.path.split("?")[0]
            if not self.local():
                return self.send(403, dict(error="forbidden"))
            if path in FILES:
                file, ctype = FILES[path]
                try:
                    return self.send(200, file.read_bytes(), ctype)
                except OSError:
                    return self.send(404, b"", ctype)
            if path.startswith("/art/") and state.install:
                data = picture(state.install.content, path[5:])
                return self.send(200 if data else 404, data or b"", "image/webp", keep=bool(data))
            if path.startswith("/item/") and state.install:
                file = item_file(state.install, path[6:])
                try:
                    return self.send(200, file.read_bytes(), PICTURE_TYPES[file.suffix.lower()])
                except (OSError, AttributeError):
                    return self.send(404, b"", "image/webp")
            if path == "/api/open" and windows:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return windows.stay(self.connection)
            if path == "/api/about":
                return self.send(200, state.about())
            self.send(404, dict(error="not found"))

        def do_POST(self):
            if not self.local():
                return self.send(403, dict(error="forbidden"))
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                op = self.path.removeprefix("/api/")
                if op == "find":
                    return self.send(200, dict(found=[dict(folder=str(i.root), kind=i.kind, team=i.save.is_file())
                                                      for i in installs.search()]))
                with state.lock:
                    self.send(200, self.answer(op, body))
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as e:
                self.send(200, dict(error=str(e) or type(e).__name__))

        def answer(self, op, body):
            if op == "lists":
                return with_pictures(state.install, state.ask(op))
            if op in CHANGES or op in ("load", "state"):
                return state.ask(op, **{key: value for key, value in body.items() if key in FIELDS})
            if op == "folder":
                return state.pick(str(body.get("folder", "")))
            if op == "theme" and body.get("theme") in THEMES:
                state.settings["theme"] = body["theme"]
                state.store()
                return dict(ok=True)
            if op == "launch":
                return state.launch()
            if op == "backups":
                return state.show(state.backups())
            if op == "kits":
                return state.show(data_dir() / OWN_PICTURES)
            return dict(error="not found")

    return Handler


def answering(url: str) -> str:
    """The version of the Squad Builder that has the port already, or "" when it is something else."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "api/about", timeout=5) as answer:
            return str(json.load(answer).get("version", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def run(open_browser: bool = True) -> None:
    """Runs until the last window with the page is closed; without opening one, until it is stopped."""
    if sys.stdout is None or sys.stderr is None:            # started without a console
        sys.stdout = sys.stderr = open(data_dir() / "app.log", "w", encoding="utf-8", buffering=1)
    url = f"http://{HOST}:{PORT}/"
    state, windows = State(), Windows()
    try:
        server = Server((HOST, PORT), make_handler(state, windows=windows))
    except OSError:
        version = answering(url)
        print(f"{url} is in use: {version or 'another program'}")
        if version == __version__:
            if open_browser:
                window.show(url)
        elif open_browser:
            window.message(APP_NAME, f"Squad Builder {version} is still open. Close its window, then start this one again."
                           if version else f"Another program uses port {PORT}, which Squad Builder needs.")
        return
    print(f"{APP_NAME} {__version__} running at {url}")
    if open_browser:
        window.show(url)
        threading.Thread(target=windows.wait, args=(server.shutdown,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with state.lock:                                    # a change that is being saved gets done first
            server.server_close()
            state.close()


if __name__ == "__main__":
    run("--no-browser" not in sys.argv)
