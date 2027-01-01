"""python -m sblib"""
import sys

from .app import run

run("--no-browser" not in sys.argv)
