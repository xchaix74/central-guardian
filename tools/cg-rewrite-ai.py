#!/usr/bin/env python3
# cg-rewrite-ai.py - mediator only, NOT a rewriter.
# Flow: read original file -> backup -> send to Ollama LLM -> receive new script -> validate -> write -> release model.
# NO REGEX rewrite in this file. The brain is the LLM in config.yaml.
# Usage: python3 cg-rewrite-ai.py --file scripts/dev.sh
#        python3 cg-rewrite-ai.py --file Dockerfile --model qwen2.5-coder:7b
import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

CG_ROOT = Path(__file__).resolve().parent.parent
ROOT = CG_ROOT  # CG project root (config.yaml, prompts/, templates/, backups/ live here)

DEFAULT_CONFIG = {
    "ollama_url": "http://127.0.0.1:11434",
    "keep_alive": "5m",
    "temperature": "0.1",
    "backup_dir": "backups",
    "model": "qwen2.5-coder:14b",
    "fallback_model": "qwen2.5-coder:7b",
    "third_model": "deepseek-coder-v2:16b",
}

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    cfg_path = ROOT / "config.yaml"
    if not cfg_path.exists():
        print(f"[cg-rewrite-ai] WARN: config not found: {cfg_path.name}, using built-in defaults.")
        return cfg
    for line in cfg_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            cfg[key.strip()] = val.strip()
    return cfg

def ollama_post(base, path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode())

def ollama_get(base, path):
    req = urllib.request.Request(base + path)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())

def extract_code_block(text):
    start = text.find("```")
    if start == -1:
        return None
    first_nl = text.find("\n", start)
    if first_nl == -1:
        return None
    end = text.find("```", first_nl + 1)
    if end == -1:
        return None
    return text[first_nl + 1:end].rstrip() + "\n"

SCAN_NAMES = ["scripts/dev.sh", "dev.sh", "Dockerfile", "Dockerfile.dev", "docker-compose.yml", "compose.yml", "requirements.txt", "pyproject.toml", "setup.py", "package.json", "package-lock.json", "go.mod", "Cargo.toml", "CMakeLists.txt", ".dockerignore"]

def do_scan(folder):
    base = Path(folder)
    if not base.is_absolute():
        base = Path.cwd() / folder
    print(f"[cg-rewrite-ai][scan] Project: {base}")
    for name in SCAN_NAMES:
        f = base / name
        print(f"  {'ADA ' if f.exists() else 'TIADA'} {name}")
    for f in sorted(base.glob("requirements*.lock")):
        print(f"  ADA  {f.name} (reference only, do not change)")
    for f in sorted(base.glob("requirements*.txt")):
        print(f"  ADA  {f.name}")
    print("[cg-rewrite-ai][scan] Pick 1 file only: --file <fail> --write  atau  --file <fail> --remake")
    return 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=False, help="original file, e.g. scripts/dev.sh")
    ap.add_argument("--model", default="", help="override model from config.yaml")
    ap.add_argument("--dry-run", action="store_true", help="show new script only, do not write")
    ap.add_argument("--scan", default="", help="scan project folder, list CG-involved files, do not send to LLM")
    ap.add_argument("--write", action="store_true", help="WRITE mode: change PATH+PARAM+VALUE only, do not change logic (default)")
    ap.add_argument("--prompt", default="", help="choose prompt manually, e.g. prompts/cg-rewrite-cpp.txt")
    ap.add_argument("--remake", action="store_true", help="REMAKE mode: force to follow CG Dockerfile+dev.sh template")
    args = ap.parse_args()

    if args.scan:
        return do_scan(args.scan)
    if not args.file:
        print('[cg-rewrite-ai] ERROR: --file is required except with --scan. Example: --file scripts/dev.sh --write')
        return 1

    cfg = load_config()
    target = Path(args.file) if args.file else Path('')
    # Relative path follows user cwd, not CG ROOT. So --file Dockerfile from melotts reads melotts Dockerfile.
    # Absolute path is used as-is.

    base = cfg.get("ollama_url", "http://127.0.0.1:11434")
    keep_alive = cfg.get("keep_alive", "5m")
    temp = float(cfg.get("temperature", "0.1"))
    backup_dir = ROOT / cfg.get("backup_dir", "backups")
    if args.remake:
        prompt_path = ROOT / "prompts/cg-rewrite-remake.txt"
    elif args.prompt:
        prompt_path = Path(args.prompt)
        if not prompt_path.is_absolute():
            prompt_path = ROOT / args.prompt
    else:
        name = target.name
        if "Dockerfile" in name:
            prompt_path = ROOT / "prompts/cg-rewrite-dockerfile.txt"
        elif "requirements" in name:
            prompt_path = ROOT / "prompts/cg-rewrite-requirements.txt"
        elif name.endswith(".toml") or name == "Cargo.toml":
            prompt_path = ROOT / "prompts/cg-rewrite-toml.txt"
        elif name in ("CMakeLists.txt",) or name.endswith((".cpp", ".h", ".cmake")):
            prompt_path = ROOT / "prompts/cg-rewrite-cpp.txt"
        elif name in ("package.json", "package-lock.json") or name.endswith((".js", ".ts")):
            prompt_path = ROOT / "prompts/cg-rewrite-node.txt"
        elif name in ("go.mod",) or name.endswith(".go"):
            prompt_path = ROOT / "prompts/cg-rewrite-go.txt"
        elif name.endswith(".rs"):
            prompt_path = ROOT / "prompts/cg-rewrite-rust.txt"
        elif name in ("docker-compose.yml", "compose.yml"):
            prompt_path = ROOT / "prompts/cg-rewrite-compose.txt"
        elif target.suffix == ".sh":
            prompt_path = ROOT / "prompts/cg-rewrite-write.txt"
        else:
            prompt_path = ROOT / "prompts/cg-rewrite-generic.txt"
        if name == "Cargo.toml":
            prompt_path = ROOT / "prompts/cg-rewrite-rust.txt"
    print(f"[cg-rewrite-ai] Mode: {'REMAKE' if args.remake else 'WRITE'} Prompt: {prompt_path.name}")

    if not target.exists():
        print(f"[cg-rewrite-ai] ERROR: file not found: {target}")
        return 1

    original = target.read_text()
    if not prompt_path.exists():
        print(f"[cg-rewrite-ai] ERROR: prompt not found: {prompt_path}")
        print("[cg-rewrite-ai] Check prompts/ folder in CG root. Original file NOT changed.")
        return 1
    prompt_text = prompt_path.read_text()
    print(f"[cg-rewrite-ai] Fail: {target}")
    print(f"[cg-rewrite-ai] Original size: {len(original)} bytes")

    # Backup is mandatory for real write only. Dry-run must not write anything.
    backup_path = None
    if not args.dry_run:
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = backup_dir / f"{target.name}.before-ai-{stamp}.bak"
        backup_path.write_text(original)
        print(f"[cg-rewrite-ai] Backup: {backup_path}")
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        print("[cg-rewrite-ai] Dry-run: no backup, no write.")

    models = []
    if args.model:
        models.append(args.model)
    for key in ["model", "fallback_model", "third_model"]:
        val = cfg.get(key, "")
        if val and val not in models:
            models.append(val)
    print(f"[cg-rewrite-ai] Trying models in order: {models}")

    # Check if Ollama is alive.
    try:
        tags = ollama_get(base, "/api/tags")
        have = [m.get("name", "") for m in tags.get("models", [])]
        print(f"[cg-rewrite-ai] Ollama alive, models available: {len(have)}")
    except Exception as e:
        print(f"[cg-rewrite-ai] ERROR: Ollama not alive at {base}: {e}")
        return 1

    extra = ""
    if args.remake:
        for name in ["templates/Dockerfile", "templates/dev.sh"]:
            tp = ROOT / name
            if tp.exists():
                extra += f"\n--- CG TEMPLATE {name} ---\n" + tp.read_text() + f"\n--- END TEMPLATE {name} ---\n"
                print(f"[cg-rewrite-ai] Template loaded: {name}")
            else:
                print(f"[cg-rewrite-ai] WARN: template missing: {name}")
    full_prompt = prompt_text + extra + "\n\n--- ORIGINAL FILE ---\n" + original + "\n--- END ORIGINAL FILE ---\n"
    new_content = None
    used_model = ""
    for model in models:
        if model not in have:
            print(f"[cg-rewrite-ai] Model {model} not in Ollama, skipping.")
            continue
        eta = 330 if "14b" in model or "16b" in model else 90
        print(f"[cg-rewrite-ai] Sending to LLM: {model} (keep_alive {keep_alive}) ...")
        print(f"[cg-rewrite-ai] Estimated ETA: ~{eta}s untuk fail ~{len(original)} bytes. Slowness is normal, model is thinking.")
        t0 = time.time()
        try:
            out = ollama_post(base, "/api/chat", {
                "model": model,
                "keep_alive": keep_alive,
                "options": {"temperature": temp, "num_ctx": 16384},
                "messages": [{"role": "user", "content": full_prompt}],
                "stream": False,
            })
            raw = out.get("message", {}).get("content", "")
            print(f"[cg-rewrite-ai] LLM done in {int(time.time() - t0)}s, returned {len(raw)} bytes")
            new_content = extract_code_block(raw)
            if new_content is None:
                print(f"[cg-rewrite-ai] Model {model} gave no code block, trying next model.")
                continue
            if "[STRIPPED]" in new_content:
                print(f"[cg-rewrite-ai] Model {model} returned [STRIPPED], REJECTED, trying next model.")
                new_content = None
                continue
            if len(new_content) < 100:
                print(f"[cg-rewrite-ai] Model {model} returned script too short ({len(new_content)} bytes), REJECTED.")
                new_content = None
                continue
            used_model = model
            break
        except Exception as e:
            print(f"[cg-rewrite-ai] Model {model} failed: {e}, trying next model.")
            continue

    # Release model - Ollama keep_alive is 5m only, release after done.
    try:
        ollama_post(base, "/api/generate", {"model": used_model or models[0], "prompt": "", "keep_alive": 0})
        print(f"[cg-rewrite-ai] Release model {used_model} from Ollama (keep_alive 0).")
    except Exception as e:
        print(f"[cg-rewrite-ai] WARN: release failed: {e}")

    if new_content is None:
        print("[cg-rewrite-ai] ERROR: all models failed to return a new script. Original file NOT changed.")
        if backup_path is not None:
            print(f"[cg-rewrite-ai] Backup is at: {backup_path}")
        return 1

    if args.dry_run:
        print("--- NEW SCRIPT (dry-run, not written) ---")
        print(new_content)
        print("--- END NEW SCRIPT ---")
        return 0

    # Validate - for .sh, bash -n must pass. If it fails, do not write.
    if target.suffix == ".sh" or target.name == "dev.sh":
        tmp = Path(f"/tmp/cg-rewrite-ai-check-{stamp}.sh")
        tmp.write_text(new_content)
        import subprocess
        r = subprocess.run(["bash", "-n", str(tmp)], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[cg-rewrite-ai] ERROR: bash -n FAILED, NOT writing new file: {r.stderr}")
            print(f"[cg-rewrite-ai] LLM script is at: {tmp}, backup at: {backup_path}")
            return 1
        print("[cg-rewrite-ai] Validate bash -n: OK")

    target.write_text(new_content)
    print(f"[cg-rewrite-ai] WRITE: {target} ({len(new_content)} bytes) using model {used_model}")
    print(f"[cg-rewrite-ai] Backup: {backup_path}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
