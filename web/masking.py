#!/usr/bin/env python3
"""CG Masking - hide secrets in logs and errors for v300.

English only in code, comments, logs.
Chat with the owner is Malay, code is English.

Rules:
    1. Never log real token. Token value becomes ***.
    2. Never log absolute host path. /opt/04-my-apps/... becomes <ROOT>/...
    3. Never log full IP. 192.168.100.20 becomes ***.***.***.***.
    4. Never log header value for X-CG-Token.
    5. Never crash. Bad input returns masked empty string.
    6. This file only masks text. It does not serve HTTP.
"""

from __future__ import annotations

import re

_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_TOKEN_KV_RE = re.compile(r"(?i)(x-cg-token|client_token|CG_API_TOKEN|token)\s*[:=]\s*['\"]?[^'\"\s,}]+")
_TOKEN_BEARER_RE = re.compile(r"(?i)(bearer\s+)[^\s,}]+")
_ABS_PATH_RE = re.compile(r"/opt/04-my-apps/[^\s\"'}]+")
_HOME_PATH_RE = re.compile(r"/home/[^\s\"'}]+")
_MNT_PATH_RE = re.compile(r"/mnt/[^\s\"'}]+")

def mask_text(text: object) -> str:
    """Mask secrets in one text. Never crash, never return real secret."""
    try:
        s = str(text or "")
    except Exception:
        return "***"
    if not s:
        return ""
    try:
        s = _TOKEN_KV_RE.sub(r"\1=***", s)
        s = _TOKEN_BEARER_RE.sub(r"\1***", s)
        s = _IP_RE.sub("***.***.***.***", s)
        s = _ABS_PATH_RE.sub("<ROOT>/...", s)
        s = _HOME_PATH_RE.sub("<HOME>/...", s)
        s = _MNT_PATH_RE.sub("<MNT>/...", s)
        return s
    except Exception:
        return "***"

def mask_dict(data: dict) -> dict:
    """Return copy of dict with secret keys masked. Never mutate input."""
    try:
        out: dict = {}
        for k, v in dict(data or {}).items():
            lk = str(k).lower()
            if lk in ("client_token", "x-cg-token", "token", "cg_api_token", "authorization"):
                out[k] = "***"
            elif isinstance(v, dict):
                out[k] = mask_dict(v)
            elif isinstance(v, str):
                out[k] = mask_text(v)
            else:
                out[k] = v
        return out
    except Exception:
        return {}

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
