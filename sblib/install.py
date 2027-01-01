"""Finds an install of the game with the local Diamond Dynasty server in it, and where its parts are.

Fastball (Switch version):   <folder>/packages, <folder>/game/romfs, <folder>/profile/offline-packages
FastballX (PS5 version):     <folder>/engine/server/packages with <folder>/content, or the test kits' dd-kit/server/packages,
                             <folder>/game/app0, <folder>/game/profile/offline-packages
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

GAMES = ("mlb.exe", "mlb26.exe")                        # while one runs, its server holds the save
SKIP = {"romfs", "exefs", "app0", "profile", "logs", "content", "python", "engine", "node_modules", "windows",
        "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin", ".git", "steamapps"}


@dataclass(frozen=True)
class Install:
    root: Path
    packages: Path
    romfs: Path
    data: Path
    content: Path               # theshow.com's cards and pictures
    python: Path | None
    kind: str

    @property
    def save(self) -> Path:
        return self.data / "dd-state.json"

    @property
    def launcher(self) -> Path | None:
        kit = ("dd-start.cmd",) if "dd-kit" in self.packages.parts else ()      # it starts the server for FastballX
        names = (*kit, "FastballX.exe") if self.kind == "FastballX" else ("Fastball.exe", "mlb.exe")
        return next((self.root / name for name in names if (self.root / name).is_file()), None)


def first(paths, test=Path.is_file):
    return next((path for path in paths if test(path)), None)


def at(folder) -> Install | None:
    """The install in this very folder."""
    root = Path(folder)
    for kind, codes, romfs, data in (
            ("FastballX", ("engine/server/packages", "dd-kit/server/packages"), "game/app0", "game/profile/offline-packages"),
            ("Fastball", ("packages",), "game/romfs", "profile/offline-packages")):
        code = first((root / name for name in codes), lambda path: (path / "dd.py").is_file())
        if code and (root / romfs / "FRONTEND" / "STATS" / "PLAYERS_LIVE.BIN").is_file():
            python = first((code / "python" / "python.exe", root / "engine" / "python" / "python.exe",
                            code / "python" / "bin" / "python3"))
            content = root / "content" if code == root / "engine" / "server" / "packages" else code / "content"
            return Install(root, code, root / romfs, root / data, content, python, kind)
    return None


def find(folder) -> Install | None:
    """The install in the folder that was picked, in one above it (say, its game or packages folder), or right below."""
    if not str(folder or "").strip():
        return None
    folder = Path(os.path.expandvars(str(folder).strip().strip('"').strip()))
    try:
        if not folder.is_absolute() or not folder.is_dir():
            return None
        for place in (folder, *list(folder.parents)[:3]):
            if found := at(place):
                return found
        return first((at(place) for place in sorted(folder.iterdir()) if place.is_dir()), bool)
    except OSError:
        return None


def search(places=None, depth=4) -> list[Install]:
    """The installs on this PC, in the folders where people keep them."""
    if places is None:
        home = Path.home()
        places = [Path("C:/Games"), Path("D:/Games"), Path("E:/Games"), home / "Desktop", home / "Downloads", home / "Games"]
    found: dict[str, Install] = {}

    def look(folder, left):
        if install := at(folder):
            found.setdefault(os.path.normcase(str(install.root)), install)
            return
        if not left:
            return
        try:
            inside = [entry.path for entry in os.scandir(folder)
                      if entry.is_dir(follow_symlinks=False) and entry.name.lower() not in SKIP]
        except OSError:
            return
        for path in inside:
            look(Path(path), left - 1)

    for place in places:
        if place.is_dir():
            look(place, depth)
    return sorted(found.values(), key=lambda install: str(install.root).lower())


def game_running() -> str | None:
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                             timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return None
    return next((name for name in GAMES if f'"{name}"' in out), None)


def python_for(install: Install) -> str:
    """The Python that the install's server runs with, or the one that runs this app from its source."""
    if install.python:
        return str(install.python)
    if not getattr(sys, "frozen", False):
        return sys.executable
    raise FileNotFoundError(f"No Python found in {install.packages}. Run Fastball's setup again with Diamond Dynasty on.")
