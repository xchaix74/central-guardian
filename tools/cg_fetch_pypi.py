#!/usr/bin/env python3
"""CG Fetch PyPI - S2 multi-source fallback: PyPI JSON -> PyPI Simple HTML -> direct download.
No pool logic. No DB logic. No orchestration.
Timing: cg_timing shared, INTEGER ns only.
English only in code, comments, logs.
User-Agent version rule: version from config cg.version, never hardcoded CG/2.0.0.
Python version rule: Dockerfile decides target Python, dev.sh passes --python-version, PyPI picker filters wheel tags to target. Never use host Python to choose wheel. Never pick first wheel if it is win / macos / wrong cp tag / wrong arch / wrong libc.
Arch rule: wheel platform arch must match build container arch. x86_64 build must never take aarch64 wheel. aarch64 build must never take x86_64 wheel.
Libc rule: glibc build must never take musllinux wheel. musl build must never take manylinux wheel.
"""
from __future__ import annotations
import hashlib
import html
import json
import platform
import re
import sys
import urllib.request
from pathlib import Path
from cg_fetch_common import CG_CFG

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    import time
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

def _cg_version():
    try:
        v = str(CG_CFG.get("cg", {}).get("version", "") or "").strip()
        if v:
            return v
    except Exception:
        pass
    return "3.1.0"

def _parse_wheel_tags(wheel_name):
    try:
        name = str(wheel_name)
        if not name.endswith(".whl"):
            return ("", "", "")
        base = name[:-4]
        parts = base.split("-")
        if len(parts) < 5:
            return ("", "", "")
        python_tag = parts[-3]
        abi_tag = parts[-2]
        platform_tag = parts[-1]
        return (python_tag, abi_tag, platform_tag)
    except Exception:
        return ("", "", "")

def _parse_target_python(python_version):
    try:
        s = str(python_version or "").strip().lower()
        if not s:
            return None
        m = re.search(r"(\d+)\.(\d+)", s)
        if m:
            return (int(m.group(1)), int(m.group(2)))
        digits = re.sub(r"[^0-9]", "", s)
        if not digits:
            return None
        if len(digits) == 1:
            return (int(digits), 0)
        if len(digits) == 2:
            return (int(digits[0]), int(digits[1]))
        if len(digits) >= 3:
            return (int(digits[0]), int(digits[1:]))
        return None
    except Exception:
        return None

def _normalize_arch(machine):
    try:
        m = str(machine or "").strip().lower()
        if m in ("x86_64", "amd64", "x64", "x86-64"):
            return "x86_64"
        if m in ("aarch64", "arm64", "armv8", "armv8l"):
            return "aarch64"
        if m in ("armv7l", "armv7", "armv6l", "armv6"):
            return "armv7l"
        if m in ("ppc64le", "ppc64", "powerpc64le"):
            return "ppc64le"
        if m in ("s390x", "s390"):
            return "s390x"
        if m in ("i686", "i386", "i586", "x86"):
            return "i686"
        return m
    except Exception:
        return ""

def _current_is_musl():
    try:
        try:
            txt = Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore").lower()
            if "alpine" in txt:
                return True
        except Exception:
            pass
        try:
            lib, ver = platform.libc_ver()
            lib_low = str(lib or "").lower()
            if "musl" in lib_low:
                return True
            if lib_low == "" and ver == "":
                return False
        except Exception:
            pass
        return False
    except Exception:
        return False

def _is_platform_compatible(platform_tag):
    try:
        plat = str(platform_tag or "").strip().lower()
        if not plat:
            return True
        if plat == "any":
            return True
        if "win" in plat or "macosx" in plat or "macos" in plat:
            return False
        is_musl = _current_is_musl()
        if "musllinux" in plat and not is_musl:
            return False
        if "manylinux" in plat and is_musl:
            return False
        current = _normalize_arch(platform.machine())
        if current == "x86_64":
            if "aarch64" in plat or "arm64" in plat or "armv" in plat or "ppc64" in plat or "s390x" in plat or "riscv" in plat:
                return False
            if "x86_64" in plat or "amd64" in plat or "intel" in plat or "any" in plat:
                return True
            if "i686" in plat or "i386" in plat:
                return False
            if "linux" in plat:
                return False
            return True
        if current == "aarch64":
            if "x86_64" in plat or "amd64" in plat or "i686" in plat or "i386" in plat or "ppc64" in plat or "s390x" in plat:
                return False
            if "aarch64" in plat or "arm64" in plat or "any" in plat:
                return True
            if "linux" in plat:
                return False
            return True
        if current:
            if current in plat:
                return True
            if "any" in plat:
                return True
            if "linux" in plat:
                return False
            return True
        return True
    except Exception:
        return False

def _is_wheel_compatible(wheel_name, python_version):
    try:
        target = _parse_target_python(python_version)
        if target is None:
            return True
        target_major, target_minor = target
        target_num = target_major * 100 + target_minor
        python_tag, abi_tag, platform_tag = _parse_wheel_tags(wheel_name)
        if not python_tag:
            return True
        if not _is_platform_compatible(platform_tag):
            return False
        tags = python_tag.split(".")
        for tag in tags:
            t = tag.lower()
            if t.startswith("py"):
                rest = t[2:]
                if rest == "" or rest == "3" or rest == "2.py3" or rest == "2":
                    return True
                try:
                    v = int(rest)
                    if v == 3 or v == target_major:
                        return True
                except Exception:
                    pass
                if rest.startswith("3"):
                    return True
            elif t.startswith("cp"):
                rest = t[2:]
                try:
                    v = int(rest)
                    if abi_tag.lower() == "abi3":
                        if v <= target_num:
                            return True
                        else:
                            continue
                    else:
                        if v == target_num:
                            return True
                        else:
                            continue
                except Exception:
                    continue
            elif t.startswith("pp") or t.startswith("ip") or t.startswith("jy"):
                continue
            else:
                continue
        return False
    except Exception:
        return False

def _pick_wheel_from_files(files, norm, ver, python_version=""):
    prefix = f"{norm}-{ver}-"
    for f in files or []:
        fn = f.get("filename", "") or ""
        if not fn.lower().endswith(".whl"):
            continue
        if not fn.lower().startswith(prefix):
            continue
        if python_version and not _is_wheel_compatible(fn, python_version):
            continue
        file_url = f.get("url", "") or ""
        digests = f.get("digests", {}) or {}
        sha256 = digests.get("sha256", "") or ""
        if file_url:
            return {"url": file_url, "sha256": sha256, "filename": fn, "source": "pypi-json"}
    return None

def _pypi_json_wheel(name, ver, python_version=""):
    """Ask PyPI JSON for exact wheel. Try version endpoint files, then general endpoint releases[ver]. Return dict or None."""
    t_start = now_ns()
    try:
        norm = re.sub(r"[-_.]+", "_", name.lower())
        headers = {"User-Agent": f"CG/{_cg_version()}", "Accept": "application/json"}
        try:
            url = f"https://pypi.org/pypi/{name}/{ver}/json"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8", errors="ignore"))
            hit = _pick_wheel_from_files(data.get("files", []) or [], norm, ver, python_version)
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
            hit2 = _pick_wheel_from_files(releases.get(ver, []) or [], norm, ver, python_version)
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

def _pypi_simple_wheel(name, ver, python_version=""):
    """Parse PyPI Simple HTML for exact wheel. Return dict url/sha256/filename/source or None."""
    t_start = now_ns()
    try:
        from urllib.parse import urljoin
        norm = re.sub(r"[-_.]+", "_", name.lower())
        prefix = f"{norm}-{ver}-"
        base = f"https://pypi.org/simple/{name}/"
        req = urllib.request.Request(base, headers={"User-Agent": f"CG/{_cg_version()}", "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=30) as r:
            txt = r.read().decode("utf-8", errors="ignore")
        pattern = re.compile(r'<a\s+[^>]*href="([^"]+\.whl[^"]*)"[^>]*>([^<]+\.whl)</a>', re.IGNORECASE)
        for href, fname in pattern.findall(txt):
            if not fname.lower().startswith(prefix):
                continue
            if python_version and not _is_wheel_compatible(fname, python_version):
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
        req = urllib.request.Request(info["url"], headers={"User-Agent": f"CG/{_cg_version()}"})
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

def _fetch_via_pypi_direct(name, ver, wheels_dir, tmpdir, python_version=""):
    """Try JSON then Simple, download direct. Return Path in wheels_dir or None."""
    t_start = now_ns()
    try:
        norm = re.sub(r"[-_.]+", "_", name.lower())
        prefix = f"{norm}-{ver}-"
        info = _pypi_json_wheel(name, ver, python_version)
        if info is None:
            print(f"[CG-FETCH] S2 JSON miss, try SIMPLE {name}=={ver}", flush=True)
            info = _pypi_simple_wheel(name, ver, python_version)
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
