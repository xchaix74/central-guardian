#!/usr/bin/env python3
"""cg-rewrite.py - Rewrite download sources to Central Guardian pool.

Modes:
- --file <path> [--dry-run|--check|--write] : full diff for ONE file.
- --dir <path> [--check] : concise report. Only infected files,
  each with line numbers. No diff, no compliant noise.
- --dir <path> --scanall : verbose legacy mode. All files + full diffs.
- --dir <path> --write : write changes with .bak backup.

Rules:
- Change download SOURCE only, never version.
- Backup before write. Backup files are NEVER scanned or written.
- One clean CG flag set per pip line: remove old --find-links /
  --cache-dir first, then add one --no-index --find-links /pool
  --cache-dir /pool. Never duplicate flags.
- Never put an inline comment after a line ending with backslash.
- A line already carrying # CG-REWRITE is DONE, not an issue.
- apt-get is a NOTE (manual harvest), not a rewritable issue.
  It never triggers a write or a diff.
- Never write a file when new text == old text. No empty backup.
- .lock files are generated snapshots, never rewritten.
- Bootstrap branch: a pip install that runs only when CG is NOT up
  (nearby lines say bootstrap / CG not up) is intentional internet
  fallback under the dev.sh contract (dev.sh decides, Dockerfile
  follows). Not a violation.
- CG own compose: build: in a compose that contains central-guardian
  builds CG itself. Intentional, not a client build.
- English only in code, comments and logs.
- v7: skip .lock, skip bootstrap-branch pip, skip CG own compose build.
- v8: dev.sh .cg-build-wheels lifecycle + pycache rules.
- v8.3: --write fixes 6/6 as parameter-only change, then re-checks in same swing.
"""
import argparse
import difflib
import re
import shutil
from pathlib import Path

POOL = "/pool"
CG_FLAGS = "--no-index --find-links /pool --cache-dir /pool"

EXCLUDE_DIRS = {
    ".git", ".venv", ".venv312", "venv", "__pycache__", ".pytest_cache",
    "node_modules", "backups", ".backup", "backups_old", "cache",
    ".mypy_cache", ".ruff_cache", "egg-info", ".eggs", "build", "dist",
    "archive", "archives", ".archive",
}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".so", ".o", ".a", ".whl", ".zip", ".tar", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".mp4", ".db", ".sqlite3", ".lock")
EXTERNAL_HOSTS = ["pypi.org", "files.pythonhosted.org", "github.com", "raw.githubusercontent.com", "dl.google.com", "packages.microsoft.com", "registry.npmjs.org", "deb.debian.org", "archive.ubuntu.com", "huggingface.co", "cdn.jsdelivr.net", "unpkg.com", "git+http", "git+https"]


def log(msg):
    print(f"[CG-REWRITE] {msg}")


def detect_type(path: Path):
    if path.suffix.lower() == ".lock":
        return None
    name = path.name
    low = name.lower()
    if name == "Dockerfile" or low.startswith("dockerfile."):
        return "dockerfile"
    if low in ("requirements.txt",) or low.startswith("requirements-") or low.startswith("requirements_") or low.startswith("constraints"):
        return "requirements"
    if low in ("pyproject.toml", "setup.py", "setup.cfg"):
        return "python-setup"
    if low in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml") or low.endswith((".yaml", ".yml")):
        return "compose"
    if low.endswith(".sh") or low.endswith(".bash"):
        return "shell"
    if low.endswith(".py"):
        return "python"
    return None


def is_backup_name(name: str):
    low = name.lower()
    return ".bak" in low or low.endswith("~") or low.endswith(".orig") or low.endswith(".old")


def is_excluded(path: Path, root: Path):
    if is_backup_name(path.name):
        return True
    if path.suffix.lower() == ".lock":
        return True
    try:
        rel = path.relative_to(root) if root else path
    except ValueError:
        rel = path
    for part in rel.parts:
        if part in EXCLUDE_DIRS:
            return True
        if is_backup_name(part):
            return True
        if part.endswith(".dist-info") or part.endswith(".egg-info"):
            return True
        if part.startswith(".venv") or part == "venv":
            return True
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    return False


def short(line, n=90):
    line = line.strip()
    return line if len(line) <= n else line[:n] + "..."


def is_bootstrap_pip(lines, i):
    window = "\n".join(lines[max(0, i - 4):i]).lower()
    return "bootstrap" in window or "cg not up" in window


def analyse(path: Path, text: str, ftype: str):
    issues = []
    notes = []
    lines = text.splitlines()
    if text.strip() == "":
        return issues, notes
    if ftype == "requirements":
        if CG_FLAGS not in text and any(l.strip() and not l.strip().startswith("#") for l in lines):
            first = next((i + 1, l) for i, l in enumerate(lines) if l.strip() and not l.strip().startswith("#"))
            issues.append((first[0], "missing CG header", first[1]))
        return issues, notes
    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "CG-REWRITE" in line:
            continue
        if ftype in ("dockerfile", "shell"):
            if re.search(r"\bpip3?\s+install\b", line):
                if is_bootstrap_pip(lines, i):
                    continue
                if "--find-links /tmp/cg-wheels" in line:
                    continue
                if "--no-index" not in line:
                    issues.append((i, "pip install without CG flags", line))
            elif re.search(r"\b(curl|wget)\b.*https?://", line) and "localhost" not in line and "127.0.0.1" not in line and "$PORT" not in line and "${PORT" not in line:
                host = next((h for h in EXTERNAL_HOSTS if h in line), "external URL")
                issues.append((i, f"external curl/wget to {host} - harvest to CG first", line))
            elif ftype == "dockerfile" and re.search(r"\bapt-get\s+install\b", line):
                notes.append((i, "apt-get install - package must come from CG pool (manual harvest)", line))
            elif "PIP_CACHE_DIR=" in line and "/pool" not in line and "$CG_ROOT" not in line and "CG_PIP" not in line:
                issues.append((i, "PIP_CACHE_DIR not pointing to /pool", line))
            elif "HF_HOME=" in line and "/pool" not in line and "$CG_ROOT" not in line and "CG_HF" not in line:
                issues.append((i, "HF_HOME not pointing to /pool", line))
        elif ftype == "compose":
            if re.match(r"\s*build\s*:", line):
                if "central-guardian" in text:
                    continue
                issues.append((i, "build: in compose - build may use internet, route via CG or prebuilt image", line))
        elif ftype in ("python", "python-setup"):
            if re.search(r"(pip\s+install|urlopen|requests\.get)", line) and any(h in line for h in EXTERNAL_HOSTS):
                host = next((h for h in EXTERNAL_HOSTS if h in line), "external URL")
                issues.append((i, f"external download to {host} - harvest to CG first", line))
    # --- v8: .cg-build-wheels lifecycle + pycache (dev.sh / Dockerfile) ---
    if ftype == "shell" and "BUILD_WHEELS" in text:
        for i, line in enumerate(lines, start=1):
            s = line.strip()
            if s.startswith("#"):
                continue
            if "trap" in line and "rm -rf" in line and "BUILD_WHEELS" in line:
                issues.append((i, "trap rm -rf BUILD_WHEELS_DIR deletes folder - must call cleanup_wheels, keep folder + .gitkeep", line))
            elif "rm -rf" in line and "BUILD_WHEELS" in line:
                issues.append((i, "rm -rf BUILD_WHEELS_DIR deletes folder - delete wheels only, keep folder + .gitkeep", line))
            if "touch" in line and "/.keep" in line:
                if ".gitkeep" not in line:
                    issues.append((i, ".keep used - must be .gitkeep so COPY .cg-build-wheels never fails", line))
        if "cleanup_pycache" not in text:
            issues.append((1, "missing cleanup_pycache - dev.sh must delete __pycache__ / *.pyc / *.pyo before rebuild", lines[0] if lines else ""))
    if ftype == "dockerfile" and ".cg-build-wheels" in text:
        for i, line in enumerate(lines, start=1):
            if "COPY" in line and ".cg-build-wheels" in line:
                notes.append((i, "COPY .cg-build-wheels requires folder to always exist with .gitkeep, else COPY fails on compose up", line))
    return issues, notes

def clean_pip_line(line: str) -> str:
    line = re.sub(r"--find-links[=\s]+[^\s\\]+", "", line)
    line = re.sub(r"--cache-dir[=\s]+[^\s\\]+", "", line)
    line = re.sub(r"--no-index\s*", "", line)
    line = re.sub(r"[ \t]{2,}", " ", line)
    line = re.sub(r"(pip3?\s+install)", r"\1 " + CG_FLAGS, line, count=1)
    return line


def add_comment_safe(line: str, comment: str) -> str:
    if "CG-REWRITE" in line:
        return line
    if line.rstrip().endswith("\\"):
        return line
    return line + "  # " + comment


def rewrite_dockerfile(text):
    out = []
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if "CG-REWRITE" in line:
            out.append(line)
            continue
        if re.search(r"\bpip3?\s+install\b", line) and "--no-index" not in line and "--find-links /tmp/cg-wheels" not in line and not is_bootstrap_pip(lines, idx + 1):
            line = clean_pip_line(line)
            line = add_comment_safe(line, "CG-REWRITE: source -> CG only")
        elif re.search(r"\b(curl|wget)\b.*https?://", line) and "localhost" not in line and "127.0.0.1" not in line:
            line = add_comment_safe(line, "CG-REWRITE: check - direct download must come from CG pool")
        if "PIP_CACHE_DIR=" in line and "/pool" not in line:
            line = re.sub(r"PIP_CACHE_DIR=[^\s\\]+", "PIP_CACHE_DIR=/pool", line)
        if "HF_HOME=" in line and "/pool" not in line:
            line = re.sub(r"HF_HOME=[^\s\\]+", "HF_HOME=/pool", line)
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def rewrite_requirements(text):
    if CG_FLAGS in text:
        return text
    if not any(l.strip() and not l.strip().startswith("#") for l in text.splitlines()):
        return text
    return CG_FLAGS + "\n" + text


def rewrite_shell(text):
    # v8.3 full-fix: parameter-only, logic flow unchanged.
    # rm -rf in cleanup_wheels / collect_specs is manual - owner must review.
    text = text.replace('trap \'rm -rf "${BUILD_WHEELS_DIR}"\' EXIT', "trap 'cleanup_wheels' EXIT")
    import re as _re
    text = _re.sub(r"touch([^\n]*)/\.keep", r"touch\1/.gitkeep", text)

    # v8.3 full-fix: cleanup_wheels rm -rf folder -> rm -f wheels only
    old_cw = 'cleanup_wheels() {\n  rm -rf "${BUILD_WHEELS_DIR}"\n  log "Cleanup: .cg-build-wheels removed."\n}'
    new_cw = 'cleanup_wheels() {\n  mkdir -p "${BUILD_WHEELS_DIR}"\n  rm -f "${BUILD_WHEELS_DIR}"/*.whl "${BUILD_WHEELS_DIR}"/*.pieces 2>/dev/null || true\n  touch "${BUILD_WHEELS_DIR}/.gitkeep"\n  log "Cleanup: wheels removed, .gitkeep kept, folder kept."\n}\ncleanup_pycache() {\n  log "Cleanup pycache: deleting __pycache__ / *.pyc / *.pyo under ${ROOT}"\n  find "${ROOT}" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true\n  find "${ROOT}" -type f \\( -name "*.pyc" -o -name "*.pyo" \\) -delete 2>/dev/null || true\n  log "Cleanup pycache: done."\n}'
    if old_cw in text:
        text = text.replace(old_cw, new_cw)
    elif "cleanup_pycache" not in text and "cleanup_wheels" in text:
        # cleanup_wheels dah versi baru tapi pycache belum ada - tambah selepasnya
        marker = '  log "Cleanup: wheels removed, .gitkeep kept, folder kept."\n}'
        add = marker + '\ncleanup_pycache() {\n  log "Cleanup pycache: deleting __pycache__ / *.pyc / *.pyo under ${ROOT}"\n  find "${ROOT}" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true\n  find "${ROOT}" -type f \\( -name "*.pyc" -o -name "*.pyo" \\) -delete 2>/dev/null || true\n  log "Cleanup pycache: done."\n}'
        text = text.replace(marker, add, 1)
    # collect_specs: panggil cleanup_pycache dulu, padam isi saja
    old_cs = 'collect_specs() {\n  log "Collect specs: CG_AVAILABLE=${CG_AVAILABLE}"\n  rm -rf "${BUILD_WHEELS_DIR}"\n  mkdir -p "${BUILD_WHEELS_DIR}"'
    new_cs = 'collect_specs() {\n  log "Collect specs: CG_AVAILABLE=${CG_AVAILABLE}"\n  cleanup_pycache\n  mkdir -p "${BUILD_WHEELS_DIR}"\n  rm -f "${BUILD_WHEELS_DIR}"/*.whl "${BUILD_WHEELS_DIR}"/*.pieces 2>/dev/null || true'
    if old_cs in text:
        text = text.replace(old_cs, new_cs)

    out = []
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "CG-REWRITE" in line:
            out.append(line)
            continue
        if re.search(r"\bpip3?\s+install\b", line) and "--no-index" not in line and "--find-links /tmp/cg-wheels" not in line and not is_bootstrap_pip(lines, idx + 1):
            line = clean_pip_line(line)
            line = add_comment_safe(line, "CG-REWRITE: source -> CG only")
        elif re.search(r"\b(curl|wget)\b.*https?://", line) and "localhost" not in line and "127.0.0.1" not in line and "$PORT" not in line and "${PORT" not in line:
            line = add_comment_safe(line, "CG-REWRITE: check - direct download must come from CG pool")
        if "PIP_CACHE_DIR=" in line and "/pool" not in line and "$CG_ROOT" not in line:
            line = re.sub(r'PIP_CACHE_DIR="[^"]*"', 'PIP_CACHE_DIR=/pool', line)
            line = re.sub(r"PIP_CACHE_DIR=[^\s;]+", "PIP_CACHE_DIR=/pool", line)
        if "HF_HOME=" in line and "/pool" not in line and "$CG_ROOT" not in line:
            line = re.sub(r'HF_HOME="[^"]*"', 'HF_HOME=/pool', line)
            line = re.sub(r"HF_HOME=[^\s;]+", "HF_HOME=/pool", line)
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def rewrite_python(text):
    out = []
    for line in text.splitlines():
        if "CG-REWRITE" in line:
            out.append(line)
            continue
        if re.search(r"(pip\s+install|urllib|requests\.get|urlopen|wget|curl)", line) and "http" in line:
            line = add_comment_safe(line, "CG-REWRITE: check - direct download must come from CG pool")
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def rewrite_compose(text):
    out = []
    for line in text.splitlines():
        if "CG-REWRITE" in line:
            out.append(line)
            continue
        if re.match(r"\s*build\s*:", line) and "central-guardian" not in text:
            line = add_comment_safe(line, "CG-REWRITE: check - build may use internet, route via CG or prebuilt image")
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


REWRITERS = {"dockerfile": rewrite_dockerfile, "requirements": rewrite_requirements, "shell": rewrite_shell, "python": rewrite_python, "compose": rewrite_compose, "python-setup": rewrite_python}


def process_single_file(path: Path, mode: str):
    ftype = detect_type(path)
    if ftype is None:
        log(f"SKIP: {path} - type not recognised or lock file, no change")
        return
    if is_backup_name(path.name):
        log(f"SKIP BACKUP: {path} - backup files are never rewritten")
        return
    try:
        text = path.read_text(encoding="utf-8", errors="strict")
    except Exception as e:
        log(f"SKIP UNREADABLE: {path} - {e}")
        return
    if text.strip() == "":
        log(f"{path} [{ftype}] already CG-compliant, nothing to change")
        return
    issues, notes = analyse(path, text, ftype)
    for ln, reason, _ in notes:
        log(f"  NOTE line {ln}: {reason}")
    if not issues:
        log(f"{path} [{ftype}] already CG-compliant, nothing to change")
        return
    new_text = REWRITERS[ftype](text)
    if new_text == text:
        log(f"{path} [{ftype}] no rewritable change (issues are manual-only), nothing to change")
        return
    label = "DRY-RUN" if mode in ("dry-run", "check") else "WRITE"
    log(f"{label} diff for {path} [{ftype}] - {len(issues)} issue(s):")
    for ln, reason, _ in issues:
        log(f"  line {ln}: {reason}")
    diff = difflib.unified_diff(text.splitlines(), new_text.splitlines(), fromfile=f"{path} (original)", tofile=f"{path} (rewritten)", lineterm="")
    for d in diff:
        print(d)
    if mode == "write":
        backup = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup)
        path.write_text(new_text, encoding="utf-8")
        log(f"REWROTE: {path} (backup: {backup})")
        # v8.3: double-check sendiri dalam swing yang sama
        issues2, _ = analyse(path, new_text, ftype)
        if not issues2:
            log(f"{path} [{ftype}] already CG-compliant after rewrite, nothing left to change")
        else:
            log(f"{path} [{ftype}] still has {len(issues2)} issue(s) after rewrite:")
            for ln, reason, _ in issues2:
                log(f"  line {ln}: {reason}")
    else:
        log("Dry-run done. No file changed." if mode == "dry-run" else "Check done. No file changed.")


def process_dir(root: Path, mode: str, scanall: bool):
    files = sorted([p for p in root.rglob("*") if p.is_file() and not is_excluded(p, root)])
    scanned = 0
    need = 0
    compliant = 0
    notes_total = 0
    for p in files:
        ftype = detect_type(p)
        if ftype is None:
            continue
        scanned += 1
        try:
            text = p.read_text(encoding="utf-8", errors="strict")
        except Exception:
            continue
        issues, notes = analyse(p, text, ftype)
        notes_total += len(notes)
        if not issues:
            compliant += 1
            if scanall:
                log(f"CHECK: {p} [{ftype}] already CG-compliant, nothing to change")
            for ln, reason, line in notes:
                log(f"{p} [{ftype}] NOTE line {ln}: {reason} - {short(line)}")
            continue
        new_text = REWRITERS[ftype](text)
        if new_text == text:
            compliant += 1
            log(f"{p} [{ftype}] no rewritable change (manual-only), nothing to change")
            continue
        need += 1
        log(f"{p} [{ftype}] - {len(issues)} issue(s):")
        for ln, reason, line in issues:
            log(f"  line {ln}: {reason} - {short(line)}")
        for ln, reason, line in notes:
            log(f"  NOTE line {ln}: {reason} - {short(line)}")
        if scanall:
            diff = difflib.unified_diff(text.splitlines(), new_text.splitlines(), fromfile=f"{p} (original)", tofile=f"{p} (rewritten)", lineterm="")
            for d in diff:
                print(d)
        if mode == "write":
            backup = p.with_suffix(p.suffix + ".bak")
            shutil.copy2(p, backup)
            p.write_text(new_text, encoding="utf-8")
            log(f"  REWROTE (backup: {backup})")
    log(f"Done. Scanned: {scanned}, Need change: {need}, Compliant: {compliant}, Notes (manual): {notes_total}")
    if mode == "write":
        log("Write done. Backups created with .bak suffix. Backup files were skipped.")
    else:
        log("Check done. No file changed. Use --file <path> to see full diff for one file.")


def main():
    ap = argparse.ArgumentParser(description="cg-rewrite - rewrite download sources to CG pool")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", help="Single file: show full diff")
    g.add_argument("--dir", help="Directory: concise infected-files report with line numbers")
    ap.add_argument("--check", action="store_true", help="Check only, no change")
    ap.add_argument("--dry-run", action="store_true", help="Dry-run, no change")
    ap.add_argument("--write", action="store_true", help="Actually write changes (with backup)")
    ap.add_argument("--scanall", action="store_true", help="Verbose: all files + full diffs (use with --dir)")
    args = ap.parse_args()
    mode = "write" if args.write else ("check" if args.check else "dry-run")
    if args.file:
        process_single_file(Path(args.file), mode)
    else:
        process_dir(Path(args.dir), mode, args.scanall)


if __name__ == "__main__":
    main()
