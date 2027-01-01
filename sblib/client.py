"""The program that has the save open (worker.py), and how the app talks to it: one JSON line each way."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

from .install import Install, python_for

WORKER = Path(__file__).resolve().with_name("worker.py")
PATIENCE = 180          # seconds: a full card list takes a few


class Worker:
    def __init__(self, install: Install, backups: str, log: str):
        self.install, self.lock = install, threading.Lock()
        self.log = open(log, "w", encoding="utf-8")
        try:
            self.run = subprocess.Popen(
                [python_for(install), "-I", "-B", "-X", "utf8", str(WORKER), str(install.packages), str(install.romfs),
                 str(install.data), str(backups)],
                env={**os.environ, "DD_CONTENT": str(install.content)}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
        except OSError:
            self.log.close()
            raise

    @property
    def alive(self) -> bool:
        return self.run.poll() is None

    def ask(self, op: str, **rest) -> dict:
        with self.lock:
            stop = threading.Timer(PATIENCE, self.run.kill)
            stop.start()
            try:
                self.run.stdin.write(json.dumps({"op": op, **rest}) + "\n")
                self.run.stdin.flush()
                line = self.run.stdout.readline()
            except (OSError, ValueError):
                line = ""
            finally:
                stop.cancel()
        if not line:
            self.close()
            raise RuntimeError("The game's Diamond Dynasty code stopped. Press Refresh to open the save again.")
        return json.loads(line)

    def close(self) -> None:
        for step in (self.run.stdin.close, self.run.kill, self.run.wait, self.run.stdout.close, self.log.close):
            try:
                step()
            except (OSError, ValueError):
                pass
