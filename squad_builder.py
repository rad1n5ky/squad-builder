"""Entry point for the packaged Windows app (SquadBuilder.exe)."""
import sys

from sblib.app import run

if __name__ == "__main__":
    run("--no-browser" not in sys.argv)
