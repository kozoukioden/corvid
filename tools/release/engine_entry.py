"""Frozen entry point for the bundled engine (corvid-engine.exe)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from corvid.__main__ import app
    sys.exit(app())
