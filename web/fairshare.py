#!/usr/bin/env python3
"""Shim: fairshare moved to core/fairshare.py. Do not edit here. Edit core/fairshare.py only."""
import sys as _sys_shim
from pathlib import Path as _Path_shim
try:
    _root_shim = str(_Path_shim(__file__).absolute().parents[1])
    if _root_shim not in _sys_shim.path:
        _sys_shim.path.insert(0, _root_shim)
except Exception:
    pass
from core.fairshare import FairShare, fair_limit, is_newcomer
