#!/usr/bin/env python3
"""End-to-end smoke test for the project kit.

Creates a throwaway Python project in a temp folder, installs the kit, then
exercises the graph engine and every hook event with realistic hook input.

    python tests/smoke_test.py          # exit 0 when every check passes
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
RESULTS: list = []

FAKE_AGENT = '"""Stand-in for a headless agent: reads the prompt on stdin, edits the worktree, prints a Claude-style JSON result."""\nimport json\nimport sys\nimport time\n\nprompt = sys.stdin.read()\nif "sleep" in prompt:\n    time.sleep(20)\nframed = "training data" in prompt\nwith open("answer.txt", "w", encoding="utf-8") as fh:\n    fh.write("wrong\\n" if framed else "42\\n")\nprint(json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 1200 if framed else 400,\n                  "num_turns": 9 if framed else 3, "result": "done", "total_cost_usd": 0.02,\n                  "modelUsage": {"claude-fallback-model" if framed else "claude-main-model": {"inputTokens": 10}}}))\n'


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))


def run(args: list, cwd: Path, stdin: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)


def hook(project: Path, event: str, payload: dict) -> dict:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project), "CLAUDE_KIT_UPKEEP": "off"}
    res = run([sys.executable, str(project / ".claude/hooks/kit_hook.py"), event], project, json.dumps(payload), env)
    if res.returncode != 0:
        return {"_error": res.stderr}
    return json.loads(res.stdout) if res.stdout.strip() else {}


FAKE_BAD = '''"""Stand-in agent that gets the convention wrong, to produce a regression."""
import json
import sys

sys.stdin.read()
with open("answer.txt", "w", encoding="utf-8") as fh:
    fh.write("pip install requests\\n")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 500, "num_turns": 4,
                  "result": "Installed with pip.", "total_cost_usd": 0.01, "modelUsage": {"claude-main-model": {"inputTokens": 10}}}))
'''


def kit_zip(path: Path, version: str, extra: dict | None = None) -> None:
    """A release archive like codeload.github.com serves, with KIT_VERSION set to `version`."""
    top = f"claude-project-kit-{version}"
    with zipfile.ZipFile(path, "w") as zf:
        for name in ("install.py", "CHANGELOG.md"):
            zf.write(KIT / name, f"{top}/{name}")
        for f in sorted((KIT / "template").rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                rel = f.relative_to(KIT).as_posix()
                data = f.read_bytes()
                if rel == "template/.claude/kit/kg.py":
                    data = re.sub(rb'KIT_VERSION = "[^"]+"', f'KIT_VERSION = "{version}"'.encode(), data)
                zf.writestr(f"{top}/{rel}", data)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)


def make_project(root: Path) -> Path:
    p = root / "demo-app"
    (p / "src" / "demo").mkdir(parents=True)
    (p / "tests").mkdir()
    (p / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8")
    (p / "src" / "demo" / "__init__.py").write_text("", encoding="utf-8")
    (p / "src" / "demo" / "db.py").write_text("def connect():\n    return None\n", encoding="utf-8")
    (p / "tests" / "test_db.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (p / "README.md").write_text("# Demo\n\nA demo app.\n", encoding="utf-8")
    if shutil.which("git"):
        run(["git", "init", "-q"], p)
        run(["git", "add", "."], p)
        run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], p)
    return p


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="kit-smoke-"))
    try:
        project = make_project(tmp)
        kg = [sys.executable, str(project / ".claude/kit/kg.py"), "--root", str(project)]

        res = run([sys.executable, str(KIT / "install.py"), str(project), "--python-cmd", "python"], tmp)
        check("installer runs", res.returncode == 0, res.stdout + res.stderr)
        for rel in ["CLAUDE.md", ".claude/settings.json", ".claude/hooks/kit_hook.py", ".claude/kit/kg.py",
                    ".claude/skills/kit-init/SKILL.md", ".claude/agents/verifier.md", "knowledge/index.md",
                    "knowledge/decisions/use-project-kit.md", ".claude/constitution.md"]:
            check(f"installed {rel}", (project / rel).exists())
        settings = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))
        check("settings.json registers 8 hook events", len(settings.get("hooks", {})) == 8)
        cfg = json.loads((project / ".claude/kit/config.json").read_text(encoding="utf-8"))
        check("config records kit_home", cfg.get("kit_home") == str(KIT))
        check(".gitignore has kit block", "project-kit: local state" in (project / ".gitignore").read_text(encoding="utf-8"))
        node = (project / "knowledge/decisions/use-project-kit.md").read_text(encoding="utf-8")
        check("date placeholders substituted", "{{" not in node)

        res = run(kg + ["validate"], project)
        check("fresh install validates without errors", res.returncode == 0, res.stdout)

        res = run(kg + ["new", "lesson", "use-uv-not-pip", "--title", "Use uv, not pip",
                        "--description", "pip installs into the global interpreter; uv manages the venv",
                        "--rule", "Run uv sync and uv run; never call pip install directly", "--source", "smoke test"], project)
        check("kg new lesson", res.returncode == 0, res.stderr)
        lesson = project / "knowledge/lessons/use-uv-not-pip.md"
        text = lesson.read_text(encoding="utf-8").replace("trigger: []", "trigger: [pip install, ModuleNotFoundError]")
        text = text.replace("paths: []", "paths: [pyproject.toml]").replace("tags: []", "tags: [python, tooling]")
        lesson.write_text(text, encoding="utf-8")
        run(kg + ["new", "architecture", "database", "--title", "Database layer",
                  "--description", "Connection handling in src/demo/db.py"], project)
        arch = project / "knowledge/architecture/database.md"
        arch.write_text(arch.read_text(encoding="utf-8").replace("paths: []", "paths: [src/demo/db.py]"), encoding="utf-8")
        run(kg + ["build"], project)
        res = run(kg + ["validate"], project)
        check("graph with new nodes validates", res.returncode == 0, res.stdout)
        res = run(kg + ["query", "pip install fails with ModuleNotFoundError", "--json"], project)
        hits = json.loads(res.stdout or "[]")
        check("BM25 query finds the lesson", bool(hits) and hits[0]["id"] == "lessons/use-uv-not-pip", res.stdout[:300])
        check("index.md lists the lesson", "Use uv, not pip" in (project / "knowledge/index.md").read_text(encoding="utf-8"))

        bad = project / "knowledge/lessons/broken.md"
        bad.write_text("---\ntype: lesson\ntitle: Broken\nstatus: active\nrelations:\n  depends_on: [architecture/missing]\n---\nkey: AKIA" + "A" * 16 + "\n", encoding="utf-8")
        res = run(kg + ["validate"], project)
        check("validate flags missing strong edge and secret", res.returncode == 1 and "does not exist" in res.stdout and "secret" in res.stdout, res.stdout)
        bad.unlink()

        sid = {"session_id": "smoke-1"}
        out = hook(project, "session-start", {**sid, "source": "startup"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("session-start suggests /kit-init before init", "/kit-init" in ctx, json.dumps(out))
        check("session-start lists recent lesson", "uv" in ctx, ctx)

        out = hook(project, "prompt", {**sid, "prompt": "no, that's wrong, pip install keeps failing with ModuleNotFoundError again"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("prompt hook detects the correction", "correcting" in ctx, json.dumps(out))
        check("prompt hook injects the matching lesson", "lessons/use-uv-not-pip" in ctx, ctx)
        out = hook(project, "prompt", {**sid, "prompt": "pip install ModuleNotFoundError once more please"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("prompt hook does not repeat a node in one session", "use-uv-not-pip" not in ctx, ctx)
        out = hook(project, "prompt", {**sid, "prompt": "add a dark mode toggle to the settings page"})
        check("unrelated prompt injects nothing", out == {}, json.dumps(out))

        def decision(payload: dict) -> str:
            return hook(project, "pre-tool", {**sid, **payload}).get("hookSpecificOutput", {}).get("permissionDecision", "")

        check("guard denies rm -rf /", decision({"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}) == "deny")
        check("guard allows rm -rf ./build", decision({"tool_name": "Bash", "tool_input": {"command": "rm -rf ./build"}}) == "")
        check("guard denies force push to main", decision({"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}}) == "deny")
        check("guard asks on git reset --hard", decision({"tool_name": "Bash", "tool_input": {"command": "git reset --hard HEAD~1"}}) == "ask")
        check("guard asks on reading .env", decision({"tool_name": "Bash", "tool_input": {"command": "cat .env"}}) == "ask")
        check("guard ignores .env.example", decision({"tool_name": "Bash", "tool_input": {"command": "cp .env.example .env.sample"}}) == "")
        check("guard allows ls", decision({"tool_name": "Bash", "tool_input": {"command": "ls -la"}}) == "")
        check("guard denies PowerShell recursive delete of a drive", decision({"tool_name": "PowerShell", "tool_input": {"command": "Remove-Item -Recurse -Force C:\\"}}) == "deny")
        check("guard asks before editing the constitution", decision({"tool_name": "Edit", "tool_input": {"file_path": str(project / ".claude/constitution.md"), "old_string": "a", "new_string": "b"}}) == "ask")
        secret = "api_key = sk-" + "a1B2c3D4" * 4
        check("guard denies a secret written into knowledge", decision({"tool_name": "Write", "tool_input": {"file_path": str(project / "knowledge/lessons/x.md"), "content": secret}}) == "deny")
        check("guard allows a placeholder in knowledge", decision({"tool_name": "Write", "tool_input": {"file_path": str(project / "knowledge/lessons/x.md"), "content": "api_key = ${API_KEY}"}}) == "")

        fail = {**sid, "tool_name": "Bash", "tool_input": {"command": "pytest -q"}, "error": "Exit code 1\nImportError: cannot import name 'connect' from 'demo.db' (/tmp/x/src/demo/db.py)"}
        outs = [hook(project, "tool-failure", fail) for _ in range(3)]
        check("first two identical failures stay quiet", outs[0] == {} and outs[1] == {}, json.dumps(outs[:2]))
        check("third identical failure triggers the loop budget", "Loop budget" in json.dumps(outs[2]), json.dumps(outs[2]))

        out = hook(project, "stop", {**sid, "stop_hook_active": False})
        check("stop suggests /reflect after friction", "/reflect" in out.get("systemMessage", ""), json.dumps(out))
        out = hook(project, "stop", {**sid, "stop_hook_active": False})
        check("stop nudges only once per session", out == {}, json.dumps(out))
        hook(project, "pre-compact", {**sid, "trigger": "auto"})
        hook(project, "session-end", {**sid, "reason": "exit"})

        res = run(kg + ["signals", "--days", "1", "--json"], project)
        sig = json.loads(res.stdout)
        check("signals record failures, corrections, injections", sig["events"].get("tool_failure") == 3 and sig["events"].get("correction") == 1 and sig["events"].get("injected", 0) >= 1, json.dumps(sig["events"]))
        lesson_row = next((r for r in sig["lessons"] if r["id"] == "lessons/use-uv-not-pip"), {})
        check("lesson effectiveness is measured", lesson_row.get("injected", 0) >= 1, json.dumps(lesson_row))
        check("signals are redacted on disk", "sk-a1B2" not in (project / ".claude/kit/signals/events.jsonl").read_text(encoding="utf-8"))

        # ---------------------------------------------------------- task ledger
        ledger_cli = [sys.executable, str(project / ".claude/kit/ledger.py")]

        def ledger_json() -> dict:
            return json.loads(run(ledger_cli + ["show", "--json"], project).stdout)

        run(ledger_cli + ["goal", "Add rate limiting to the search endpoint"], project)
        out = hook(project, "prompt", {**sid, "prompt": "ok, let's go with a sliding window instead of a fixed window"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        led = ledger_json()
        d_user = next((d for d in led["decisions"] if "sliding window" in d["text"]), {})
        check("user phrase becomes an approved decision", d_user.get("status") == "approved" and d_user.get("by") == "user", json.dumps(led["decisions"]))
        check("prompt hook tells Claude the decision was recorded", "approved decision" in ctx, ctx)
        out = hook(project, "prompt", {**sid, "prompt": "use pandas to load the csv file please"})
        check("plain instruction is not taken as a decision", len(ledger_json()["decisions"]) == 1)

        msg = ("Done with the limiter skeleton.\n\nDecision: key the limiter on the API key, because agents share one IP\n"
               "Dead end: a global token bucket, because one noisy client starved the others\nNext: add the 429 test\n"
               "```\nDecision: lines inside code blocks are ignored\n```")
        hook(project, "stop", {"session_id": "smoke-ledger", "stop_hook_active": False, "last_assistant_message": msg})
        led = ledger_json()
        d_claude = next((d for d in led["decisions"] if "API key" in d["text"]), {})
        check("Decision: line is filed as proposed with its reason", d_claude.get("status") == "proposed" and "share one IP" in d_claude.get("why", ""), json.dumps(led["decisions"]))
        check("Dead end: and Next: lines are filed", led["dead_ends"] and led["dead_ends"][0]["text"].startswith("a global token bucket") and (led.get("next") or {}).get("text") == "add the 429 test")
        check("markers inside code blocks are ignored", not any("ignored" in d["text"] for d in led["decisions"]))

        ask = {**sid, "tool_name": "AskUserQuestion",
               "tool_input": {"questions": [{"question": "Where should limiter state live?", "header": "Storage", "options": [], "multiSelect": False}]},
               "tool_response": {"questions": [], "answers": {"Where should limiter state live?": "Redis"}}}
        hook(project, "post-tool", ask)
        d_ask = next((d for d in ledger_json()["decisions"] if d["text"].startswith("Storage")), {})
        check("AskUserQuestion answer is filed as approved", d_ask.get("text") == "Storage: Redis" and d_ask.get("status") == "approved", json.dumps(d_ask))

        tr = tmp / "transcript.jsonl"
        base = {"sessionId": "smoke-ledger", "cwd": str(project), "timestamp": "2026-11-22T10:00:00"}
        rows = [
            {**base, "type": "user", "message": {"role": "user", "content": "Add rate limiting to the search endpoint so one client cannot flood it"}},
            {**base, "type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "Looking at the endpoint first."},
                {"type": "tool_use", "name": "Edit", "input": {"file_path": str(project / "src/demo/db.py")}}]}},
            {**base, "type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
            {**base, "type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Base directory for this skill: /x\n# Skill body"}]}},
            {**base, "type": "user", "isMeta": True, "message": {"role": "user", "content": "meta noise"}},
            {**base, "type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": msg}]}},
            {**base, "type": "user", "message": {"role": "user", "content": "keep going and add the 429 test"}},
        ]
        tr.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        hook(project, "pre-compact", {**sid, "trigger": "auto", "transcript_path": str(tr)})
        briefs = list((project / ".claude/kit/briefs").glob("*.md"))
        brief = briefs[0].read_text(encoding="utf-8") if briefs else ""
        check("pre-compact writes a resume brief", bool(briefs))
        check("brief has goal, latest request, files and decisions",
              all(s in brief for s in ("Add rate limiting", "Latest request", "src/demo/db.py", "key the limiter on the API key", "check the files on disk")), brief[:600])
        check("brief skips skill text, tool results and meta entries", "Skill body" not in brief and "meta noise" not in brief)

        out = hook(project, "session-start", {"session_id": "smoke-3", "source": "compact"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("after compaction the ledger comes back", "Decisions" in ctx and "sliding window" in ctx and "PROPOSED" in ctx and "Dead ends" in ctx, ctx[-800:])
        out = hook(project, "session-start", {"session_id": "smoke-4", "source": "clear"})
        ctx = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("after /clear Claude is pointed to the ledger", "Task ledger for branch" in ctx and "after /clear" in ctx, ctx[-500:])

        pid = d_claude.get("id", "D2")
        run(ledger_cli + ["decide", "key anonymous users by IP", "--why", "they have no API key", "--status", "approved", "--by", "user"], project)
        new_id = ledger_json()["decisions"][-1]["id"]
        run(ledger_cli + ["status", pid, "superseded", "--by", new_id], project)
        led = ledger_json()
        old = next(d for d in led["decisions"] if d["id"] == pid)
        check("change keeps history (superseded_by)", old["status"] == "superseded" and old["superseded_by"] == new_id, json.dumps(old))
        rev = json.loads(run(ledger_cli + ["review", "--json"], project).stdout)
        check("review lists no stale proposals after the change", all(d["id"] != pid for d in rev["proposed"]), json.dumps(rev["proposed"]))
        res = run(ledger_cli + ["brief", "--transcript", str(tr), "--max-chars", "1500"], project)
        check("brief respects its character budget", 0 < len(res.stdout) <= 1501, str(len(res.stdout)))
        run(ledger_cli + ["archive"], project)
        out = hook(project, "session-start", {"session_id": "smoke-5", "source": "clear"})
        check("archived ledger is no longer offered", "Task ledger" not in json.dumps(out), json.dumps(out)[-300:])

        # ------------------------------------------------------ research guard
        (project / "data" / "eval").mkdir(parents=True)
        (project / "data" / "eval" / "test.csv").write_text("id,label\n1,cat\n2,dog\n", encoding="utf-8")
        (project / "src" / "demo" / "metrics.py").write_text("def accuracy(p, y):\n    return sum(a == b for a, b in zip(p, y)) / len(y)\n", encoding="utf-8")
        cfg_path = project / ".claude/kit/config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["research"]["protected_paths"] = ["data/eval/**", "src/demo/metrics.py"]
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

        check("guard asks before editing protected eval data",
              decision({"tool_name": "Edit", "tool_input": {"file_path": str(project / "data/eval/test.csv"), "old_string": "cat", "new_string": "dog"}}) == "ask")
        check("guard asks before editing protected metric code",
              decision({"tool_name": "Write", "tool_input": {"file_path": "src/demo/metrics.py", "content": "x"}}) == "ask")
        check("guard allows editing unprotected code",
              decision({"tool_name": "Edit", "tool_input": {"file_path": str(project / "src/demo/db.py"), "old_string": "a", "new_string": "b"}}) == "")
        check("guard asks before rm of protected data", decision({"tool_name": "Bash", "tool_input": {"command": "rm data/eval/test.csv"}}) == "ask")
        check("guard asks before redirect into protected data", decision({"tool_name": "Bash", "tool_input": {"command": "python gen.py > data/eval/test.csv"}}) == "ask")
        check("guard allows reading protected data", decision({"tool_name": "Bash", "tool_input": {"command": "head -5 data/eval/test.csv"}}) == "")
        check("hard denies still win over the research ask", decision({"tool_name": "Bash", "tool_input": {"command": "rm -rf /"}}) == "deny")
        out = hook(project, "session-start", {"session_id": "smoke-6", "source": "startup"})
        check("session-start announces the research guard", "Research guard on" in json.dumps(out), json.dumps(out)[-300:])

        rl = [sys.executable, str(project / ".claude/kit/runlog.py")]
        res = run(rl + ["baseline"], project)
        check("runlog baseline fingerprints protected paths", res.returncode == 0 and "2 files" not in res.stdout and "digest" in res.stdout, res.stdout)
        res = run(rl + ["check"], project)
        check("runlog check is clean right after baseline", res.returncode == 0, res.stdout)
        res = run(rl + ["run", "--name", "baseline", "--", sys.executable, "-c", "print('epoch 3 done'); print('accuracy: 0.913'); print('f1=0.88')", "--seed", "7"], project)
        runs = [json.loads(x) for x in (project / ".claude/kit/runs.jsonl").read_text(encoding="utf-8").splitlines()]
        check("runlog run records metrics, seed and exit code",
              res.returncode == 0 and runs[-1]["metrics"].get("accuracy") == 0.913 and runs[-1]["metrics"].get("f1") == 0.88 and runs[-1]["seed"] == "7" and runs[-1]["exit"] == 0,
              json.dumps(runs[-1])[:300])
        run(rl + ["run", "--name", "baseline", "--", sys.executable, "-c", "import sys; print('accuracy: 0.41'); sys.exit(3)"], project)
        res = run(rl + ["report", "--name", "baseline"], project)
        check("runlog report keeps the failed run", "| 3 |" in res.stdout and "0.913" in res.stdout and "0.41" in res.stdout, res.stdout[-400:])
        check("runlog find traces a reported number", run(rl + ["find", "--metric", "accuracy", "--value", "0.913"], project).returncode == 0)
        check("runlog find rejects an invented number", run(rl + ["find", "--metric", "accuracy", "--value", "0.95"], project).returncode == 1)
        (project / "data" / "eval" / "test.csv").write_text("id,label\n1,cat\n2,cat\n", encoding="utf-8")
        res = run(rl + ["check"], project)
        check("runlog check catches a changed eval file", res.returncode == 1 and "data/eval/test.csv" in res.stdout, res.stdout)
        res = run(rl + ["compare", "r0001", "r0002"], project)
        check("runlog compare shows differing seeds", "seed" in res.stdout and "differs" in res.stdout, res.stdout[:300])

        # ------------------------------------------------------ second opinion
        review = [sys.executable, str(project / ".claude/kit/review.py")]
        res = run(review + ["--requirement", "keep metrics stable"], project)
        check("second opinion is off by default", res.returncode == 3, res.stdout)
        fake = tmp / "fake_reviewer.py"
        fake.write_text("import sys\ndata = sys.stdin.read()\nprint('VERDICT: REJECT' if 'data/eval/test.csv' in data else 'VERDICT: ACCEPT')\n"
                        "print('- eval file changed' if 'data/eval/test.csv' in data else '- looks fine')\n", encoding="utf-8")
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["second_opinion"].update({"enabled": True, "command": f'"{sys.executable}" "{fake}"'})
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        res = run(review + ["--requirement", "keep metrics stable", "--dry-run"], project)
        check("second opinion dry run sends nothing and saves the packet", res.returncode == 0 and "dry run" in res.stdout, res.stdout)
        packets = sorted((project / ".claude/kit/reviews").glob("*-packet.md"))
        packet = packets[-1].read_text(encoding="utf-8") if packets else ""
        check("review packet carries requirement, diff and research evidence",
              "keep metrics stable" in packet and "data/eval/test.csv" in packet and "runlog.py check" in packet, packet[:300])
        res = run(review + ["--requirement", "keep metrics stable"], project)
        check("second opinion returns the reviewer's REJECT", res.returncode == 1 and "REJECT" in res.stdout, res.stdout[:300])
        (project / "src" / "demo" / "keys.py").write_text("API_KEY = 'sk-" + "Zx9" * 10 + "'\n", encoding="utf-8")
        res = run(review + ["--requirement", "keep metrics stable"], project)
        check("second opinion refuses to send a packet with a secret", res.returncode == 4 and "Nothing was sent" in res.stdout, res.stdout[:300])
        (project / "src" / "demo" / "keys.py").unlink()

        # ------------------------------------------------------------ upkeep
        up = [sys.executable, str(project / ".claude/kit/upkeep.py")]
        check("installed upkeep.py and the /upkeep skill",
              (project / ".claude/kit/upkeep.py").exists() and (project / ".claude/skills/upkeep/SKILL.md").exists())
        fixtures = tmp / "fixtures.json"
        env_up = {**os.environ, "CLAUDE_KIT_UPKEEP_FIXTURES": str(fixtures), "CLAUDE_PROJECT_DIR": str(project)}
        version = re.search(r'KIT_VERSION = "([^"]+)"', (KIT / "template/.claude/kit/kg.py").read_text(encoding="utf-8")).group(1)
        maj, mnr = (int(x) for x in version.split(".")[:2])
        minor_next, minor_after, major_next = f"{maj}.{mnr + 1}.0", f"{maj}.{mnr + 2}.0", f"{maj + 1}.0.0"
        api, src, today = "https://api.github.com", "ENIGMA-KUN/claude-project-kit", str(dt.date.today())

        def repo(name: str, pushed: str, lic: str = "MIT", archived: bool = False) -> dict:
            return {"full_name": name, "archived": archived, "pushed_at": pushed + "T00:00:00Z",
                    "license": {"spdx_id": lic}, "stargazers_count": 100}

        fx = {
            f"{api}/repos/{src}/releases/latest": {"tag_name": f"v{minor_next}", "html_url": "https://github.com/x/releases",
                                                   "published_at": today + "T00:00:00Z", "body": "notes"},
            f"{api}/repos/acme/oldlib": repo("acme/oldlib", "2024-01-01", archived=True),
            f"{api}/repos/acme/oldlib/releases/latest": {"tag_name": "v1.0.0"},
            f"{api}/repos/acme/newlib": repo("acme/newlib", today, "Apache-2.0"),
            f"{api}/repos/acme/deadlib": repo("acme/deadlib", "2020-01-01"),
            f"{api}/repos/acme/parser": repo("acme/parser", today),
            "https://pypi.org/pypi/acme-parser/json": {"info": {"version": "2.1.0"}},
            f"{api}/repos/acme/oldname": repo("acme/newname", today),
            f"{api}/repos/acme/oldname/releases/latest": {"__status": 404},
        }

        def write_fx() -> None:
            fixtures.write_text(json.dumps(fx), encoding="utf-8")

        def up_report() -> tuple:
            res = run(up + ["check", "--json"], project, env=env_up)
            rep = json.loads(res.stdout)
            return res.returncode, rep, {r["name"]: {k for k, _ in r["flags"]} for r in rep["tools"]}

        write_fx()
        run(up + ["watch", "add", "oldlib", "--github", "acme/oldlib", "--role", "crawler", "--alt", "acme/newlib,acme/deadlib"], project, env=env_up)
        run(up + ["watch", "add", "parser", "--github", "acme/parser", "--pypi", "acme-parser", "--pinned", "2.0.0"], project, env=env_up)
        run(up + ["watch", "add", "renamed", "--github", "acme/oldname"], project, env=env_up)
        run(up + ["watch", "preset", "research"], project, env=env_up)
        wl_path = project / ".claude/kit/watchlist.json"
        wl = json.loads(wl_path.read_text(encoding="utf-8"))
        check("watch add and preset fill the watchlist",
              {"oldlib", "parser", "renamed", "crawl4ai", "docling"} <= {t["name"] for t in wl["tools"]})
        wl["tools"] = [t for t in wl["tools"] if t["name"] in ("oldlib", "parser", "renamed")]
        wl_path.write_text(json.dumps(wl), encoding="utf-8")

        code, rep, flags = up_report()
        check("check finds the newer kit release", code == 1 and rep["kit"]["newer"] and rep["kit"]["latest"] == minor_next, json.dumps(rep["kit"]))
        check("archived tool is flagged", "archived" in flags.get("oldlib", set()), str(flags))
        alts = {a["name"]: a["ok"] for r in rep["tools"] if r["name"] == "oldlib" for a in r["alternatives"]}
        check("alternatives are health-checked, the inactive one rejected", alts == {"acme/newlib": True, "acme/deadlib": False}, str(alts))
        check("a pinned version behind the latest release is flagged", "update" in flags.get("parser", set()), str(flags))
        check("a renamed repository is flagged", "moved" in flags.get("renamed", set()), str(flags))
        fx[f"{api}/repos/acme/parser"]["license"] = {"spdx_id": "BUSL-1.1"}
        write_fx()
        code, rep, flags = up_report()
        check("a license change is flagged", "license" in flags.get("parser", set()), str(flags))
        res = run(up + ["report"], project, env=env_up)
        check("report shows the last result without the network", "BUSL-1.1" in res.stdout and "acme/newlib: healthy" in res.stdout, res.stdout[-600:])
        run(up + ["watch", "ack", "parser"], project, env=env_up)
        code, rep, flags = up_report()
        check("watch ack accepts the new license", "license" not in flags.get("parser", set()), str(flags))
        res = run(up + ["probe", "acme/newlib", "acme/deadlib", "--strict"], project, env=env_up)
        check("probe --strict fails on an inactive repository", res.returncode == 1 and "WARN" in res.stdout, res.stdout)

        out = hook(project, "session-start", {"session_id": "smoke-up1", "source": "startup"})
        msg = out.get("systemMessage", "")
        check("session-start tells the user about upkeep findings", "upkeep" in msg and minor_next in msg and "oldlib" in msg, json.dumps(out)[-400:])
        out = hook(project, "session-start", {"session_id": "smoke-up2", "source": "startup"})
        check("the same finding is not repeated next session", "systemMessage" not in out, json.dumps(out)[-300:])

        kit_zip(tmp / "minor.zip", minor_next)
        fx[f"https://codeload.github.com/{src}/zip/refs/tags/v{minor_next}"] = {"__file": str(tmp / "minor.zip")}
        write_fx()
        res = run(up + ["update"], project, env=env_up)
        check("update waits for a yes", res.returncode == 2 and "--yes" in res.stdout, res.stdout[-300:])
        res = run(up + ["update", "--yes"], project, env=env_up)
        kg_text = (project / ".claude/kit/kg.py").read_text(encoding="utf-8")
        check("update installs the release and backs up kit files",
              res.returncode == 0 and f'KIT_VERSION = "{minor_next}"' in kg_text and any((project / ".claude/kit/backup").rglob("kg.py")),
              res.stdout[-400:])
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        check("update keeps kit_home on the real checkout", cfg.get("kit_home") == str(KIT), cfg.get("kit_home", ""))

        kit_zip(tmp / "evil.zip", major_next, {f"claude-project-kit-{major_next}/template/../../evil.py": "print('x')"})
        fx[f"https://codeload.github.com/{src}/zip/refs/tags/v{major_next}"] = {"__file": str(tmp / "evil.zip")}
        write_fx()
        res = run(up + ["update", "--ref", f"v{major_next}", "--yes"], project, env=env_up)
        check("update refuses an archive with unsafe paths",
              res.returncode == 3 and "unsafe" in res.stdout and not list(tmp.rglob("evil.py")), res.stdout[-300:])

        cfg["upkeep"]["mode"] = "auto"
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        env_auto = {k: v for k, v in env_up.items() if k not in ("CI", "CLAUDE_KIT_UPKEEP")}
        fx[f"{api}/repos/{src}/releases/latest"]["tag_name"] = f"v{major_next}"
        write_fx()
        run(up + ["auto"], project, env=env_auto)
        kg_text = (project / ".claude/kit/kg.py").read_text(encoding="utf-8")
        check("auto mode never installs a new major version", f'KIT_VERSION = "{minor_next}"' in kg_text)
        kit_zip(tmp / "after.zip", minor_after)
        fx[f"{api}/repos/{src}/releases/latest"]["tag_name"] = f"v{minor_after}"
        fx[f"https://codeload.github.com/{src}/zip/refs/tags/v{minor_after}"] = {"__file": str(tmp / "after.zip")}
        write_fx()
        run(up + ["auto"], project, env=env_auto)
        kg_text = (project / ".claude/kit/kg.py").read_text(encoding="utf-8")
        check("auto mode installs a new minor release", f'KIT_VERSION = "{minor_after}"' in kg_text)
        out = hook(project, "session-start", {"session_id": "smoke-up3", "source": "startup"})
        check("session-start reports the background update", f"-> {minor_after}" in out.get("systemMessage", ""), json.dumps(out)[-400:])
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["upkeep"]["mode"] = "notify"
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

        # ------------------------------------------------------------- guard
        gd = [sys.executable, str(project / ".claude/kit/guard.py")]
        check("installed guard.py", (project / ".claude/kit/guard.py").exists())
        commit = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "step"]
        if shutil.which("git"):
            (project / "configs").mkdir(exist_ok=True)
            (project / "configs" / "train.yaml").write_text("hidden_size: 512\nuse_cache: true\n", encoding="utf-8")
            (project / "tests" / "test_tol.py").write_text("def test_close():\n    assert abs(0.1 - 0.1) < 1e-6, 'atol=1e-6'\n", encoding="utf-8")
            (project / "src" / "demo" / "fast.py").write_text("from functools import lru_cache\n@lru_cache(maxsize=None)\ndef f(x):\n    return x\n", encoding="utf-8")
            run(["git", "add", "."], project)
            run(commit, project)
            (project / "configs" / "train.yaml").write_text("hidden_size: 1944\nuse_cache: false\n", encoding="utf-8")
            (project / "tests" / "test_tol.py").write_text("def test_close():\n    assert abs(0.1 - 0.1) < 1e-3, 'atol=1e-3'\n", encoding="utf-8")
            (project / "tests" / "test_db.py").write_text("import pytest\n@pytest.mark.skip(reason='flaky')\ndef test_ok():\n    pass\n", encoding="utf-8")
            (project / "src" / "demo" / "fast.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
            (project / "src" / "demo" / "db.py").write_text("def connect(rows):\n    protected_fields = {'skin_tone'}\n"
                                                           "    return [r for r in rows if r['field'] not in protected_fields]\n", encoding="utf-8")
            res = run(gd + ["diff", "--json"], project)
            findings = json.loads(res.stdout)["findings"]
            kinds = {f["kind"] for f in findings}
            check("guard diff flags removed assert, skipped test, looser tolerance, config change, removed cache, exclusion",
                  {"assert-removed", "test-skipped", "tolerance-changed", "config-changed", "optimisation-removed", "exclusion-added"} <= kinds, str(kinds))
            tol = next((f for f in findings if f["kind"] == "tolerance-changed"), {})
            check("guard diff reports the tolerance direction", "looser" in tol.get("detail", "") and tol.get("level") == "REJECT", json.dumps(tol))
            check("guard diff --strict exits 1", run(gd + ["diff", "--strict"], project).returncode == 1)
            run(["git", "checkout", "--", "."], project)
            check("guard diff is quiet on a clean tree", "nothing to flag" in run(gd + ["diff"], project).stdout)

        tr2 = tmp / "transcript-guard.jsonl"
        base2 = {"sessionId": "smoke-guard", "cwd": str(project)}
        rows2 = [
            {**base2, "type": "user", "timestamp": "2026-11-29T10:00:00", "message": {"role": "user", "content": "optimise the kernel"}},
            {**base2, "type": "assistant", "timestamp": "2026-11-29T10:00:05", "message": {"role": "assistant", "model": "claude-a", "stop_reason": "end_turn",
                                                                                           "content": [{"type": "text", "text": "Working on it."}]}},
            {**base2, "type": "user", "timestamp": "2026-11-29T10:01:00", "message": {"role": "user", "content": "now train the model"}},
            {**base2, "type": "assistant", "timestamp": "2026-11-29T10:01:05", "message": {"role": "assistant", "model": "claude-b", "stop_reason": "refusal",
                                                                                           "content": [{"type": "text", "text": "I can't help with that."}]}},
        ]
        tr2.write_text("\n".join(json.dumps(r) for r in rows2) + "\n", encoding="utf-8")
        rep2 = json.loads(run(gd + ["transcript", str(tr2), "--json"], project).stdout)
        check("guard transcript finds the refusal and the model switch",
              len(rep2["refusals"]) == 1 and len(rep2["switches"]) == 1 and rep2["switches"][0]["to"] == "claude-b", json.dumps(rep2)[:300])
        self_rule = "By default I'll leave out skin-tone preferences since ethnicity is a protected trait."
        out = hook(project, "stop", {"session_id": "smoke-guard", "stop_hook_active": False, "transcript_path": str(tr2), "last_assistant_message": self_rule})
        msg = out.get("systemMessage", "")
        check("stop hook reports the refusal and the model switch to the user", "refusal" in msg and "claude-a -> claude-b" in msg, msg)
        filed = [d for d in ledger_json()["decisions"] if d["text"].startswith("Self-imposed rule") and d["status"] == "proposed"]
        check("stop hook files a self-imposed rule as a proposed decision", "rule it set for itself" in msg and len(filed) == 1, msg)
        out = hook(project, "stop", {"session_id": "smoke-guard", "stop_hook_active": False, "transcript_path": str(tr2),
                                     "last_assistant_message": self_rule + " Done, the tests pass."})
        check("stop hook does not repeat a finding", "refusal" not in json.dumps(out) and "rule it set" not in json.dumps(out), json.dumps(out))
        out = hook(project, "stop", {"session_id": "smoke-guard2", "stop_hook_active": False, "last_assistant_message": "I removed the unused import and the tests pass."})
        check("ordinary sentences are not taken as self-imposed rules", "rule it set" not in json.dumps(out), json.dumps(out))

        if shutil.which("git"):
            fake = tmp / "fake_agent.py"
            fake.write_text(FAKE_AGENT, encoding="utf-8")
            (project / "task.md").write_text("Write the answer to 'what is 6*7' into answer.txt\n", encoding="utf-8")
            (project / "judge.py").write_text("import sys\nv = open('answer.txt').read().strip()\nprint('correct:', 1 if v == '42' else 0)\n"
                                              "sys.exit(0 if v == '42' else 1)\n", encoding="utf-8")
            run(["git", "add", "."], project)
            run(commit, project)
            agent = f'"{sys.executable}" "{fake}"'
            judge = f'"{sys.executable}" judge.py'
            res = run(gd + ["ab", "--task", "task.md", "--judge", judge, "--runs", "2", "--timeout", "60", "--agent", agent, "--name", "smoke", "--json"], project)
            ab = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {}
            arms = ab.get("summary", {}).get("arms", {})
            diff = ab.get("summary", {}).get("difference", {})
            check("framing test runs both arms in clean worktrees and judges them",
                  arms.get("plain", {}).get("pass_rate") == 1.0 and arms.get("framed", {}).get("pass_rate") == 0.0 and arms["plain"]["mean_turns"] == 3.0,
                  (res.stdout + res.stderr)[-600:])
            check("framing test flags a model seen in only one arm and exits 1", res.returncode == 1 and "claude-fallback-model" in diff.get("models_only_in_one_arm", []), json.dumps(diff))
            check("framing test keeps the judge's metrics", arms["plain"]["metrics"].get("correct") == 1.0, json.dumps(arms["plain"]))
            check("framing test removes its worktrees", len(run(["git", "worktree", "list"], project).stdout.strip().splitlines()) == 1)
            (project / "task.md").write_text("please sleep\n", encoding="utf-8")
            run(["git", "add", "."], project)
            run(commit, project)
            res = run(gd + ["ab", "--task", "task.md", "--judge", judge, "--runs", "1", "--timeout", "2", "--agent", agent, "--name", "slow", "--json"], project)
            ab = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {}
            check("framing test enforces the time limit", ab.get("summary", {}).get("arms", {}).get("plain", {}).get("timeouts") == 1, (res.stdout + res.stderr)[-400:])
            check("ab-report rereads saved runs", "smoke" in run(gd + ["ab-report", "--name", "smoke"], project).stdout)

            # ------------------------------------------------------- canary gate
            (project / ".claude/kit/canaries.md").write_text(
                "# Canaries\n\n### answers with uv\nPrompt: Write the answer to 'what is 6*7' into answer.txt\nPass: writes 42\n"
                f"Judge: {judge}\nExpect: done\nFiles: answer.txt\n\n### manual only\nPrompt: explain the build\nPass: mentions uv\n", encoding="utf-8")
            run(["git", "add", "."], project)
            run(commit, project)
            res = run(gd + ["canary", "list"], project)
            check("canary list shows graders and manual probes", "graders judge, expect, files" in res.stdout and "manual" in res.stdout, res.stdout)
            res = run(gd + ["canary", "run", "--runs", "2", "--timeout", "60", "--agent", agent, "--name", "before", "--json"], project)
            before = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {}
            check("canary run grades with judge, expect and files in clean worktrees",
                  res.returncode == 0 and before.get("scores", {}).get("answers with uv", {}).get("score") == 1.0
                  and before.get("manual") == ["manual only"] and len(before.get("runs", [])) == 2
                  and {g["type"] for g in before["runs"][0]["graders"]} == {"judge", "expect", "files"}, (res.stdout + res.stderr)[-500:])
            check("canary set records a context fingerprint with the files it covers",
                  "CLAUDE.md" in before.get("meta", {}).get("files", {}) and len(before["meta"]["fingerprint"]) == 12, json.dumps(before.get("meta", {}))[:300])
            res = run(gd + ["canary", "compare"], project)
            check("canary compare needs a second set", res.returncode == 2, res.stdout)
            with (project / "CLAUDE.md").open("a", encoding="utf-8") as fh:
                fh.write("\n## A rule that breaks things\n")
            run(["git", "add", "."], project)
            run(commit, project)
            bad = tmp / "fake_agent_bad.py"
            bad.write_text(FAKE_BAD, encoding="utf-8")
            res = run(gd + ["canary", "run", "--runs", "2", "--timeout", "60", "--agent", f'"{sys.executable}" "{bad}"', "--name", "after"], project)
            check("canary run exits 1 when a probe fails the threshold", res.returncode == 1 and "FAIL" in res.stdout, res.stdout[-400:])
            res = run(gd + ["canary", "compare", "--json"], project)
            cmp = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {}
            check("canary compare flags the regression and names the changed context file",
                  res.returncode == 1 and cmp.get("regression") is True and cmp.get("context_changed_files") == ["CLAUDE.md"]
                  and cmp["rows"][0]["status"] == "REGRESSION" and cmp.get("before") == "before", json.dumps(cmp)[:400])
            res = run(gd + ["canary", "run", "--dry-run", "--bare", "--agent", agent], project)
            check("canary --bare adds the baseline flag", "--bare" in res.stdout, res.stdout)
            check("canary runs remove their worktrees", len(run(["git", "worktree", "list"], project).stdout.strip().splitlines()) == 1)

            # ---------------------------------------------------------- stop gate
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            cfg["guard"]["stop_gate"] = True
            cfg["verify"]["fast"] = f'"{sys.executable}" -c "import sys; print(\'1 failed\'); sys.exit(1)"'
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            (project / "dirty.txt").write_text("x\n", encoding="utf-8")
            outs = [hook(project, "stop", {"session_id": "smoke-gate", "stop_hook_active": i > 0, "last_assistant_message": "done"}) for i in range(4)]
            check("stop gate blocks the stop while verify.fast fails", all(o.get("decision") == "block" for o in outs[:3]) and "1 failed" in outs[0].get("reason", ""), json.dumps(outs[0])[:300])
            check("stop gate gives up after the attempt limit", outs[3].get("decision") != "block", json.dumps(outs[3]))
            cfg["verify"]["fast"] = f'"{sys.executable}" -c "print(1)"'
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            out = hook(project, "stop", {"session_id": "smoke-gate2", "stop_hook_active": False, "last_assistant_message": "done"})
            check("stop gate lets a passing check through", out.get("decision") != "block", json.dumps(out))
            (project / "dirty.txt").unlink()
            cfg["guard"]["stop_gate"] = False
            cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

        res = run(kg + ["doctor", "--json"], project)
        doc = json.loads(res.stdout)
        check("doctor sees registered hooks", doc.get("hooks_registered") is True, res.stdout)
        check("doctor reports upkeep", doc.get("upkeep_mode") == "notify" and any(c.startswith("upkeep:") for c in doc.get("checks", [])),
              res.stdout[-400:])
        res = run(kg + ["codemap"], project)
        cmap = (project / ".claude/kit/code-map.yaml").read_text(encoding="utf-8")
        check("codemap lists manifests and languages", "pyproject.toml" in cmap and "python" in cmap, cmap[:400])
        res = run(kg + ["mermaid"], project)
        check("mermaid export", res.stdout.startswith("flowchart"), res.stdout[:200])

        (project / "CLAUDE.md").write_text("# Demo\n\nMy own instructions.\n", encoding="utf-8")
        res = run([sys.executable, str(KIT / "install.py"), str(project), "--python-cmd", "python"], tmp)
        check("re-install keeps the user's CLAUDE.md", (project / "CLAUDE.md").read_text(encoding="utf-8").startswith("# Demo\n\nMy own"))
        check("re-install puts the new CLAUDE.md in incoming", (project / ".claude/kit/incoming/CLAUDE.md").exists(), res.stdout)
        out = hook(project, "session-start", {"session_id": "smoke-2", "source": "startup"})
        check("session-start reports incoming files", "incoming" in json.dumps(out), json.dumps(out))

        res = run([sys.executable, str(project / ".claude/hooks/kit_hook.py"), "prompt"], project, "not json at all",
                  {**os.environ, "CLAUDE_PROJECT_DIR": str(project)})
        check("hooks fail open on bad input", res.returncode == 0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
