"""The app's window: the page in a browser window of its own, without tabs or address bar. Edge, Chrome, Brave and Vivaldi
can do that; with another default browser Edge does it, which every Windows has. Else it is an ordinary browser tab."""
from __future__ import annotations

import os
import re
import subprocess
import webbrowser
from pathlib import Path

APP_BROWSERS = {"msedge.exe", "chrome.exe", "brave.exe", "vivaldi.exe"}


def program(command: str) -> Path | None:
    """The program in a command line from the registry, if it is one of those."""
    found = re.match(r'\s*(?:"([^"]+)"|(\S+))', command or "")
    path = Path(found[1] or found[2]) if found else None
    return path if path and path.name.lower() in APP_BROWSERS and path.is_file() else None


def default_browser() -> Path | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as key:
            kind = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{kind}\shell\open\command") as key:
            return program(winreg.QueryValueEx(key, None)[0])
    except (ImportError, OSError):
        return None


def edge() -> Path | None:
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        path = Path(os.environ.get(name) or "-", "Microsoft", "Edge", "Application", "msedge.exe")
        if path.is_file():
            return path
    return None


def show(url: str) -> None:
    browser = default_browser() or edge()
    if browser:
        try:
            subprocess.Popen([str(browser), f"--app={url}", "--window-size=1600,1000"], close_fds=True)
            return
        except OSError:
            pass
    webbrowser.open(url)


def message(title: str, text: str) -> None:
    """Without a console there is nowhere else to say it."""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except (AttributeError, OSError):
        print(text)
