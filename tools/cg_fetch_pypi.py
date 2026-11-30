#!/usr/bin/env python3
"""CG Fetch PyPI - S2 multi-source fallback: PyPI JSON -> PyPI Simple HTML -> direct download.
No pool logic. No DB logic. No orchestration.
Timing: cg_timing shared, INTEGER ns only.
English only in code, comments, logs.
"""
from __future__ import annotations
import hashlib
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    import time
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

def _pick_wheel_from_files(files, norm, ver):
    prefix = f"{norm}-{ver}-"
    for f in files or []:
        fn = f.get("filename", "") or ""
        if not fn.lower().endswith(".whl"):
            continue
        if not fn.lower().startswith(prefix):
            continue
        file_url = f.get("url", "") or ""
        digests = f.get("digests", {}) or {}
        sha256 = digests.get("sha256", "") or ""
        if file_url:
            return {"url": file_url, "sha256": sha256, "filename": fn, "source": "pypi-json"}
    return None

def _pypi_json_wheel(name, ver):
    """Ask PyPI JSON for exact wheel. Try version endpoint files, then general endpoint releases[ver]. Return dict or None."""
    t_start = now_ns()
    try:
        norm = name.lower().replace("-", "_")
        headers = {"User-Agent": "CG/2.0.0", "Accept": "application/json"}
        try:
            url = f"https://pypi.org/pypi/{name}/{ver}/json"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8", errors="ignore"))
            hit = _pick_wheel_from_files(data.get("files", []) or [], norm, ver)
            if hit:
                log_timing("cg-fetch", "pypi_json", f"{name}=={ver}", t_start, now_ns(), "HIT", 0, "")
                return hit
        except Exception as e1:
            print(f"[CG-FETCH] S2 JSON version-endpoint miss {name}=={ver}: {e1}", flush=True)
        try:
            url2 = f"https://pypi.org/pypi/{name}/json"
            req2 = urllib.request.Request(url2, headers=headers)
            with urllib.request.urlopen(req2, timeout=30) as r:
                data2 = json.loads(r.read().decode("utf-8", errors="ignore"))
            releases = data2.get("releases", {}) or {}
            hit2 = _pick_wheel_from_files(releases.get(ver, []) or [], norm, ver)
            if hit2:
                log_timing("cg-fetch", "pypi_json", f"{name}=={ver}", t_start, now_ns(), "HIT", 0, "")
                return hit2
        except Exception as e2:
            print(f"[CG-FETCH] S2 JSON general-endpoint miss {name}=={ver}: {e2}", flush=True)
        log_timing("cg-fetch", "pypi_json", f"{name}=={ver}", t_start, now_ns(), "MISS", 0, "")
        return None
    except Exception as e:
        print(f"[CG-FETCH] S2 JSON miss {name}=={ver}: {e}", flush=True)
        log_timing("cg-fetch", "pypi_json", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
        return None

def _pypi_simple_wheel(name, ver):
    """Parse PyPI Simple HTML for exact wheel. Return dict url/sha256/filename/source or None."""
    t_start = now_ns()
    try:
        from urllib.parse import urljoin
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        base = f"https://pypi.org/simple/{name}/"
        req = urllib.request.Request(base, headers={"User-Agent": "CG/2.0.0", "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=30) as r:
            txt = r.read().decode("utf-8", errors="ignore")
        pattern = re.compile(r'<a\s+[^>]*href="([^"]+\.whl[^"]*)"[^>]*>([^<]+\.whl)</a>', re.IGNORECASE)
        for href, fname in pattern.findall(txt):
            if not fname.lower().startswith(prefix):
                continue
            href_clean = html.unescape(href)
            sha256 = ""
            if "#sha256=" in href_clean:
                sha256 = href_clean.split("#sha256=")[1].split("&")[0].split('"')[0]
                href_clean = href_clean.split("#")[0]
            if href_clean.startswith("http"):
                file_url = href_clean
            elif href_clean.startswith("/"):
                file_url = f"https://pypi.org{href_clean}"
            else:
                file_url = urljoin(base, href_clean)
            log_timing("cg-fetch", "pypi_simple", f"{name}=={ver}", t_start, now_ns(), "HIT", 0, "")
            return {"url": file_url, "sha256": sha256, "filename": fname, "source": "pypi-simple"}
        log_timing("cg-fetch", "pypi_simple", f"{name}=={ver}", t_start, now_ns(), "MISS", 0, "")
        return None
    except Exception as e:
        print(f"[CG-FETCH] S2 SIMPLE miss {name}=={ver}: {e}", flush=True)
        log_timing("cg-fetch", "pypi_simple", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
        return None

def _download_wheel_direct(info, tmp_path, want_sha256):
    """Download one wheel URL direct, verify sha256 if given. Return True/False."""
    t_start = now_ns()
    try:
        req = urllib.request.Request(info["url"], headers={"User-Agent": "CG/2.0.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            with open(tmp_path, "wb") as f:
                while True:
                    b = r.read(1024 * 1024)
                    if not b:
                        break
                    f.write(b)
        if want_sha256:
            h = hashlib.sha256()
            with open(tmp_path, "rb") as f:
                while True:
                    b = f.read(1024 * 1024)
                    if not b:
                        break
                    h.update(b)
            got = h.hexdigest().lower()
            if got != want_sha256.lower():
                print(f"[CG-FETCH] S2 SHA256 mismatch got={got} want={want_sha256}", flush=True)
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
                log_timing("cg-fetch", "wget", Path(tmp_path).name, t_start, now_ns(), "FAIL", 0, "")
                return False
        log_timing("cg-fetch", "wget", Path(tmp_path).name, t_start, now_ns(), "OK", tmp_path.stat().st_size if tmp_path.exists() else 0, "")
        return True
    except Exception as e:
        print(f"[CG-FETCH] S2 DIRECT fail {info.get('url', '')}: {e}", flush=True)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass
        log_timing("cg-fetch", "wget", Path(tmp_path).name, t_start, now_ns(), "FAIL", 0, "")
        return False

def _fetch_via_pypi_direct(name, ver, wheels_dir, tmpdir):
    """Try JSON then Simple, download direct. Return Path in wheels_dir or None."""
    t_start = now_ns()
    try:
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        info = _pypi_json_wheel(name, ver)
        if info is None:
            print(f"[CG-FETCH] S2 JSON miss, try SIMPLE {name}=={ver}", flush=True)
            info = _pypi_simple_wheel(name, ver)
        else:
            print(f"[CG-FETCH] S2 JSON hit {info['filename']} via pypi-json", flush=True)
        if info is None:
            print(f"[CG-FETCH] S2 SIMPLE miss, fallback to pip {name}=={ver}", flush=True)
            log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "MISS", 0, "")
            return None
        print(f"[CG-FETCH] S2 DIRECT {info['source']} {info['filename']}", flush=True)
        tmp_path = Path(tmpdir) / info["filename"]
        if not _download_wheel_direct(info, tmp_path, info.get("sha256", "")):
            log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
            return None
        if not tmp_path.name.lower().startswith(prefix):
            try:
                tmp_path.unlink()
            except Exception:
                pass
            log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
            return None
        dest = Path(wheels_dir) / tmp_path.name
        if dest.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass
            log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "OK", dest.stat().st_size, "")
            return dest
        import os
        os.rename(tmp_path, dest)
        log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "OK", dest.stat().st_size, "")
        return dest
    except Exception as e:
        print(f"[CG-FETCH] S2 DIRECT error {name}=={ver}: {e}", flush=True)
        log_timing("cg-fetch", "pypi_direct", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
        return None
