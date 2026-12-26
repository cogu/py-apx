#!/usr/bin/env python3
"""Standalone CLI wrapper for generating static C APX nodes from .apx files."""
from __future__ import annotations

from pathlib import Path
import sys

# Ensure local src is on python path when invoked directly from a git checkout
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from apx.generator.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
