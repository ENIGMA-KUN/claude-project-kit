#!/usr/bin/env python3
"""Claude Code status line for the project kit: one line from `kg.py doctor --json`.

    kit 1.5.0 | stop gate on, research on | canary SAME 3d ago | 2 decisions pending | 4 lessons recalled | upkeep ok

Claude Code pipes a JSON object to stdin (session_id, workspace.project_dir, model, ...) and shows what the command
prints when it exits 0. The doctor report takes longer than a status line may, so it is cached per session in
.claude/kit/state/hud/<session>.json: a fresh cache prints at once; a stale one (older than CACHE_TTL_S) prints at once
too while a detached process rebuilds it; with no cache yet the line says so and the first rebuild starts. Every call
therefore reads the cache instead of recomputing the report, and the smoke test holds a full call under its budget
(400 ms locally, 1000 ms in CI).

Wiring, in .claude/settings.json (what `install` writes; the command runs from the project folder):

    "statusLine": {"type": "command", "command": "python .claude/kit/statusline.py", "padding": 0}

Commands:
  (none)                 print the line for the JSON on stdin
  install [--replace]    add the statusLine entry to .claude/settings.json (backup in .claude/kit/backup/); --replace swaps another one
  uninstall              remove the kit's statusLine entry
  check                  exit 0 when the kit's status line is wired, 1 when not
  --line [--session ID]  build the cache if it is missing and print the line (a first look, and what the tests call)
  --refresh [--session ID]  rebuild the cache now (what the detached process runs)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CACHE_TTL_S = 5.0
LOCK_TTL_S = 60.0
CACHE_KEEP_S = 86400.0


def find_root() -> Path:
    here = Path(__file__).resolve()
    if here.parent.name == "kit" and here.parent.parent.name == ".claude":
        return here.parents[2]
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(env).resolve() if env else Path.cwd().resolve()


ROOT = find_root()
KIT = ROOT / ".claude" / "kit"
HUD_DIR = KIT / "state" / "hud"


def session_key(sid: str) -> str:
    import re  # noqa: PLC0415

    return re.sub(r"[^A-Za-z0-9_-]", "", sid or "")[:36] or "nosession"


def cache_path(sid: str) -> Path:
    return HUD_DIR / f"{session_key(sid)}.json"


def read_stdin() -> dict:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        data = json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# ------------------------------------------------------------------------- the line


def age_text(iso: str) -> str:
    try:
        when = dt.datetime.fromisoformat(iso[:19])
    except ValueError:
        return ""
    s = max(0, (dt.datetime.now() - when).total_seconds())
    if s < 90:
        return "just now"
    if s < 3600 * 1.5:
        return f"{int(s // 60)}m ago"
    if s < 86400 * 1.5:
        return f"{int(s // 3600)}h ago"
    return f"{int(s // 86400)}d ago"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def build_line(doc: dict, columns: int = 0) -> str:
    if doc.get("error"):
        return f"kit: doctor failed: {doc['error']}"
    kit = doc.get("kit") or {}
    parts = [f"kit {kit.get('version') or '?'}" + (f" ({kit['latest']} available)" if kit.get("update_available") and kit.get("latest") else "")]
    g = doc.get("guards") or {}
    guard_bits = ["stop gate " + ("on" if (g.get("stop_gate") or {}).get("on") else "off"),
                  "research " + ("on" if (g.get("research_guard") or {}).get("on") else "off")]
    if (g.get("second_opinion") or {}).get("on"):
        guard_bits.append("second opinion on")
    parts.append(", ".join(guard_bits))
    c = doc.get("canary") or {}
    lc = c.get("last_compare")
    if lc:
        parts.append(f"canary {lc.get('verdict', '?')} {age_text(str(lc.get('date') or ''))}".rstrip())
    elif c.get("last_set"):
        parts.append(f"canary run {age_text(str(c['last_set'].get('date') or ''))}, no compare yet".replace("run ,", "run,"))
    else:
        parts.append("canary none")
    led = doc.get("ledger") or {}
    parts.append(plural(int(led.get("pending_decisions") or 0), "decision") + " pending")
    rc = doc.get("recalled") or {}
    parts.append(plural(int(rc.get("lessons") or 0), "lesson") + " recalled")
    up = doc.get("upkeep") or {}
    up_bits = []
    if up.get("open_flags"):
        up_bits.append(plural(int(up["open_flags"]), "tool") + " flagged")
    if up.get("updates"):
        up_bits.append(plural(int(up["updates"]), "release") + " to review")
    if up.get("mode") == "off":
        up_bits.append("check off")
    parts.append("upkeep " + (", ".join(up_bits) if up_bits else "ok"))
    sc = doc.get("skill_scan") or {}
    if sc.get("flagged"):
        parts.append(plural(int(sc["flagged"]), "skill file") + " to review")
    line = " | ".join(parts)
    limit = columns - 4 if columns and columns > 24 else 0
    while limit and len(line) > limit and len(parts) > 1:
        parts.pop()
        line = " | ".join(parts)
    return line


# ---------------------------------------------------------------------------- cache


def load_cache(sid: str) -> tuple:
    """(doctor report or None, age in seconds)."""
    path = cache_path(sid)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        age = time.time() - path.stat().st_mtime
    except (OSError, ValueError):
        return None, 0.0
    return (data if isinstance(data, dict) else None), age


def write_cache(sid: str, doc: dict) -> None:
    HUD_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_path(sid)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def refresh(sid: str) -> dict:
    """Rebuild the cache for one session from kg.doctor; returns the report."""
    sys.dont_write_bytecode = True
    if str(KIT) not in sys.path:
        sys.path.insert(0, str(KIT))
    import kg  # noqa: PLC0415

    report = kg.doctor(ROOT, session_key(sid))
    write_cache(sid, report)
    now = time.time()
    for old in HUD_DIR.glob("*.json"):
        try:
            if now - old.stat().st_mtime > CACHE_KEEP_S:
                old.unlink()
        except OSError:
            pass
    return report


def lock_path(sid: str) -> Path:
    return HUD_DIR / f"{session_key(sid)}.lock"


def spawn_refresh(sid: str) -> bool:
    """Start a detached rebuild unless one started less than LOCK_TTL_S ago."""
    lock = lock_path(sid)
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < LOCK_TTL_S:
            return False
        HUD_DIR.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        return False
    kwargs: dict = {"cwd": str(ROOT), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                    "close_fds": True, "env": {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--refresh", "--session", session_key(sid)], **kwargs)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------- wiring


def settings_path() -> Path:
    return ROOT / ".claude" / "settings.json"


def read_settings() -> dict:
    path = settings_path()
    if not path.exists():
        return {}
    rel = path.relative_to(ROOT).as_posix()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"{rel} is not valid JSON ({exc}); fix it by hand before the kit writes it")
    if not isinstance(data, dict):
        raise SystemExit(f"{rel} does not hold a JSON object; fix it by hand before the kit writes it")
    return data


def python_command() -> str:
    try:
        cfg = json.loads((KIT / "config.json").read_text(encoding="utf-8"))
        return str(cfg.get("python") or "python").strip() or "python"
    except (OSError, ValueError):
        return "python"


def is_ours(entry) -> bool:
    return isinstance(entry, dict) and "statusline.py" in str(entry.get("command") or "")


def write_settings(data: dict) -> Path:
    path = settings_path()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = KIT / "backup" / stamp / ".claude" / "settings.json"
    if path.exists():
        base, n = backup, 1
        while backup.exists():  # a second write in the same second must not overwrite the first backup
            n += 1
            backup = base.with_name(f"{base.name}.{n}")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(path.read_bytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return backup


def cmd_install(replace: bool) -> int:
    data = read_settings()
    current = data.get("statusLine")
    if is_ours(current):
        print(f"the kit's status line is already wired in {settings_path().relative_to(ROOT).as_posix()}")
        return 0
    if current and not replace:
        print(f"{settings_path().relative_to(ROOT).as_posix()} already sets a statusLine: {json.dumps(current)}")
        print("run `statusline.py install --replace` to swap it for the kit's (the old settings.json is backed up)")
        return 2
    data["statusLine"] = {"type": "command", "command": f"{python_command()} .claude/kit/statusline.py", "padding": 0}
    backup = write_settings(data)
    print(f"status line wired in {settings_path().relative_to(ROOT).as_posix()}"
          + (f" (previous settings backed up to {backup.relative_to(ROOT).as_posix()})" if backup.exists() else "")
          + "; it shows at the next status line refresh or restart")
    return 0


def cmd_uninstall() -> int:
    data = read_settings()
    if not is_ours(data.get("statusLine")):
        print("the kit's status line is not wired in .claude/settings.json")
        return 0
    del data["statusLine"]
    write_settings(data)
    print("status line removed from .claude/settings.json")
    return 0


def cmd_check() -> int:
    for label, p in (("local", ROOT / ".claude" / "settings.local.json"), ("project", settings_path()),
                     ("user", Path.home() / ".claude" / "settings.json")):
        try:
            entry = json.loads(p.read_text(encoding="utf-8")).get("statusLine")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(entry, dict) and entry.get("command"):
            if is_ours(entry):
                print(f"wired in {label} settings: {entry.get('command')}")
                return 0
            print(f"{label} settings set another statusLine: {entry.get('command')}")
            return 1
    print("not wired; run `python .claude/kit/statusline.py install`")
    return 1


# ------------------------------------------------------------------------------ main


def main(argv: list | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    sid = ""
    if "--session" in argv:
        i = argv.index("--session")
        sid = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i:i + 2]
    if argv[:1] == ["install"]:
        return cmd_install("--replace" in argv)
    if argv[:1] == ["uninstall"]:
        return cmd_uninstall()
    if argv[:1] == ["check"]:
        return cmd_check()
    if argv[:1] == ["--refresh"]:
        try:
            refresh(sid)
        except Exception as exc:  # noqa: BLE001  persist the failure so the throttle applies and the line can say what broke
            try:
                write_cache(sid, {"error": f"{type(exc).__name__}: {exc}"[:200]})
            except OSError:
                pass
        finally:
            try:
                lock_path(sid).unlink()
            except OSError:
                pass
        return 0
    data = {} if argv[:1] == ["--line"] else read_stdin()
    sid = sid or str(data.get("session_id") or "")
    columns = 0
    try:
        columns = int(os.environ.get("COLUMNS") or 0)
    except ValueError:
        pass
    if argv[:1] == ["--line"]:
        doc, _ = load_cache(sid)
        if doc is None or doc.get("error"):
            doc = refresh(sid)
        print(build_line(doc, columns))
        return 0
    doc, age = load_cache(sid)
    if doc is None or age > CACHE_TTL_S:
        spawn_refresh(sid)
    if doc is None:
        print("kit: gathering status...")
        return 0
    print(build_line(doc, columns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
