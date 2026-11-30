#!/usr/bin/env python3
"""Shim only. Canonical file is cg-timing.py (dash). Do not edit logic here."""
import importlib.util
from pathlib import Path
_spec = importlib.util.spec_from_file_location("cg_timing_dash", Path(__file__).resolve().parent / "cg-timing.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
now_ns = _mod.now_ns
log_timing = _mod.log_timing
