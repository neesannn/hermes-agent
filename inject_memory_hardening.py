#!/usr/bin/env python3
"""Reapply the memory-hardening patch to Studio's bundled hermes_agent.

Studio runs a *bundled* copy of hermes_agent from
``~/.hermes-web-ui/desktop-runtime/hermes/<ver>/.../site-packages/`` — NOT the
``~/.hermes/hermes-agent`` git checkout. A runtime/webui update installs a fresh
unpatched copy and wipes any local patch (same failure mode as the Codex-usage
widget). This script re-applies the six Phase-1 memory-hardening fixes to
whatever bundled version is currently installed. It is idempotent, backs up the
originals, and verifies the result.

Fixes carried (see NousResearch/hermes-agent PR #57436):
  1. CJK prompt-injection / exfiltration patterns        tools/threat_patterns.py
  2. bare (unquoted) secret lint                          tools/threat_patterns.py
  3. background-review writes stage for approval          tools/write_approval.py
  4. error-echo current_entries sanitization              tools/memory_tool.py
  5. render truncation + oversize-entry blocking          tools/memory_tool.py
  6. content-hash starmap node ids                        agent/learning_graph.py
                                                          agent/learning_mutations.py

Usage:
  python3 inject_memory_hardening.py            # apply to all bundled runtimes
  python3 inject_memory_hardening.py --verify   # report patched/unpatched, no writes
  python3 inject_memory_hardening.py --revert    # restore newest backup per target
"""
from __future__ import annotations

import subprocess
import sys
import time
import py_compile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATCH_FILE = HERE / "memory_hardening.patch"
BACKUP_ROOT = HERE / "backups"
RUNTIME_GLOB = "desktop-runtime/hermes/*/*/python/lib/python*/site-packages"
WEBUI_ROOT = Path.home() / ".hermes-web-ui"

PATCHED_FILES = [
    "tools/threat_patterns.py",
    "tools/memory_tool.py",
    "tools/write_approval.py",
    "agent/learning_graph.py",
    "agent/learning_mutations.py",
]

# One distinctive marker per file — presence of all == already patched.
MARKERS = {
    "tools/threat_patterns.py": "prompt_injection_cjk",
    "tools/memory_tool.py": "_entries_for_display",
    "tools/write_approval.py": "background_stage_enabled",
    "agent/learning_graph.py": "memory_chunk_hash",
    "agent/learning_mutations.py": "expected_hash",
}


def find_targets() -> list[Path]:
    """All bundled site-packages that contain hermes_agent source."""
    out = []
    for sp in sorted(WEBUI_ROOT.glob(RUNTIME_GLOB)):
        if (sp / "tools" / "threat_patterns.py").exists() and any(
            sp.glob("hermes_agent-*.dist-info")
        ):
            out.append(sp)
    return out


def version_of(sp: Path) -> str:
    di = next(iter(sp.glob("hermes_agent-*.dist-info")), None)
    return di.name.replace("hermes_agent-", "").replace(".dist-info", "") if di else "?"


def is_patched(sp: Path) -> bool:
    for rel, marker in MARKERS.items():
        f = sp / rel
        if not f.exists() or marker not in f.read_text(encoding="utf-8", errors="ignore"):
            return False
    return True


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def dry_run_ok(sp: Path) -> tuple[bool, str]:
    r = _run(["patch", "-p1", "--forward", "--fuzz=3", "--dry-run",
              "-d", str(sp), "-i", str(PATCH_FILE)])
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def backup(sp: Path, tag: str) -> Path:
    dest = BACKUP_ROOT / f"{version_of(sp)}-{tag}"
    dest.mkdir(parents=True, exist_ok=True)
    for rel in PATCHED_FILES:
        src = sp / rel
        if src.exists():
            d = dest / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            d.write_bytes(src.read_bytes())
    return dest


def apply_patch(sp: Path) -> tuple[bool, str]:
    r = _run(["patch", "-p1", "--forward", "--fuzz=3",
              "-d", str(sp), "-i", str(PATCH_FILE)])
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def verify(sp: Path) -> tuple[bool, str]:
    if not is_patched(sp):
        return False, "markers missing after patch"
    for rel in PATCHED_FILES:
        try:
            py_compile.compile(str(sp / rel), doraise=True)
        except py_compile.PyCompileError as e:
            return False, f"syntax error in {rel}: {e}"
    return True, "markers present + all files compile"


def newest_backup(sp: Path) -> Path | None:
    ver = version_of(sp)
    cands = sorted(BACKUP_ROOT.glob(f"{ver}-*"), key=lambda p: p.name)
    return cands[-1] if cands else None


def do_apply():
    targets = find_targets()
    if not targets:
        print("No bundled hermes_agent runtimes found under", WEBUI_ROOT / "desktop-runtime")
        return 1
    if not PATCH_FILE.exists():
        print("Missing patch file:", PATCH_FILE)
        return 1
    rc = 0
    for sp in targets:
        ver = version_of(sp)
        if is_patched(sp):
            print(f"[skip] {ver}: already patched")
            continue
        ok, msg = dry_run_ok(sp)
        if not ok:
            print(f"[FAIL] {ver}: patch does not apply cleanly — bundled files drifted.")
            print("       ", msg.splitlines()[-1] if msg else "(no detail)")
            print("       This version needs the anchors re-checked against PR #57436.")
            rc = 1
            continue
        tag = time.strftime("%Y%m%dT%H%M%S")
        bdir = backup(sp, tag)
        applied, amsg = apply_patch(sp)
        if not applied:
            print(f"[FAIL] {ver}: apply failed after clean dry-run:\n{amsg}")
            rc = 1
            continue
        vok, vmsg = verify(sp)
        status = "OK" if vok else "VERIFY-FAILED"
        print(f"[{status}] {ver}: {vmsg}  (backup: {bdir})")
        if not vok:
            rc = 1
    print("\nDone. Restart Hermes Studio for the patched code to load.")
    return rc


def do_verify():
    targets = find_targets()
    if not targets:
        print("No bundled runtimes found.")
        return 1
    for sp in targets:
        print(f"{version_of(sp):10} {'PATCHED' if is_patched(sp) else 'unpatched'}  {sp}")
    return 0


def do_revert():
    targets = find_targets()
    rc = 0
    for sp in targets:
        b = newest_backup(sp)
        if not b:
            print(f"[skip] {version_of(sp)}: no backup to revert to")
            continue
        for rel in PATCHED_FILES:
            src = b / rel
            if src.exists():
                (sp / rel).write_bytes(src.read_bytes())
        print(f"[revert] {version_of(sp)}: restored from {b}")
    print("\nDone. Restart Hermes Studio.")
    return rc


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--verify":
        sys.exit(do_verify())
    if arg == "--revert":
        sys.exit(do_revert())
    if arg in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    sys.exit(do_apply())
