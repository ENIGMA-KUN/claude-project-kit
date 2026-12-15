#!/usr/bin/env python3
"""A council of models for questions no command can judge.

Several models answer the same question (or review the same change) on their own, each then ranks all the
answers without knowing who wrote which, and a chair writes the final answer from the answers and the rankings.
The pattern comes from Karpathy's llm-council; the kit adds the parts it needs: a secret scan before anything
leaves the machine, a record of every answer and ranking, a self-preference check after the labels come off,
and the reminder that agreement is not verification.

Off by default. Enable in .claude/kit/config.json:

  "council": {"enabled": true, "members": [{"name": "codex", "command": "codex exec -"},
                                            {"name": "gemini", "command": "gemini -p \\"Answer the request on stdin.\\""},
                                            {"name": "opus", "command": "claude -p --model opus"}],
              "chair": "claude -p --model opus", "timeout_s": 900}

    council.py ask --question "..." [--context-file F ...] [--dry-run]
    council.py review --requirement "..." [--base REV] [--evidence-file F] [--dry-run]

Each member command reads its packet on stdin, or from a file when the command contains {prompt_file}.
Exit codes: ask 0 when the chair answered; review 0 ACCEPT, 1 REJECT, 2 ESCALATE or no verdict;
3 not enabled or fewer than two members, 4 refused (secret found), 5 the members or the chair failed.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path


def find_root() -> Path:
    here = Path(__file__).resolve()
    if here.parent.name == "kit" and here.parent.parent.name == ".claude":
        return here.parents[2]
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(env).resolve() if env else Path.cwd().resolve()


ROOT = find_root()
KIT = ROOT / ".claude" / "kit"
REVIEWS = KIT / "reviews"
sys.dont_write_bytecode = True
sys.path.insert(0, str(KIT))

LABELS = "ABCDEFGHIJKLMNOP"
# Line-anchored, keyword case-sensitive as the instruction spells it, labels are whole tokens with an optional
# "Answer " prefix, so "RANKING: Answer B > Answer A" and a later "ranking: a plain sentence" do not misfire.
RANKING = re.compile(r"^\W*RANKING\s*[:=]\s*\**\s*((?:Answer\s+)?[A-P]\b(?:\s*>\s*(?:Answer\s+)?[A-P]\b)*)", re.M)

ASK_INSTRUCTIONS = """Answer the question below as well as you can, on your own. Say what you are sure of, what you are
guessing, and what evidence would settle it. Be concrete: name files, commands, numbers, sources. Do not pad.
"""
RANK_INSTRUCTIONS = """Below are {n} answers to the same request, labelled {labels}. One of them may be yours; you cannot tell
which, and it does not matter. Rank them from best to worst on correctness first, then completeness, then clarity.
For each answer give one line: its label, what it gets right, and the most important thing it gets wrong or misses.
End with exactly one line in this form, nothing after it:
RANKING: {example}
"""
CHAIR_INSTRUCTIONS = """You chair a council. Below are a request, {n} independent answers to it (with the names of the models that
wrote them), and each member's ranking of the answers made without knowing the authors. Write the final answer:
take what the answers agree on and what the rankings favour, resolve disagreements by the evidence given rather
than by vote, and say where the council is split or where none of the answers is good enough. Do not add claims
no answer supports. Keep the names out of the final answer; cite answers by label when you must.
"""
CHAIR_REVIEW_TAIL = """
The request was a code review. End with exactly one line, nothing after it:
VERDICT: ACCEPT | REJECT | ESCALATE
Use REJECT for a concrete defect any member showed, ESCALATE when the council cannot settle it or a human must.
"""


def config() -> dict:
    try:
        return json.loads((KIT / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def settings() -> dict:
    c = config().get("council") or {}
    members = [m for m in (c.get("members") or []) if isinstance(m, dict) and str(m.get("command") or "").strip()]
    seen = set()
    for i, m in enumerate(members):
        base = name = str(m.get("name") or f"member{i + 1}")
        n = 2
        while name in seen:  # two members may not share a name; answers and rankings are keyed by it
            name = f"{base}-{n}"
            n += 1
        m["name"] = name
        seen.add(name)
    return {"enabled": bool(c.get("enabled")), "members": members, "chair": str(c.get("chair") or "").strip(),
            "timeout_s": int(c.get("timeout_s", 900)), "max_chars": int(c.get("max_chars", 60000))}


def log_signal(event: dict) -> None:
    try:
        path = KIT / "signals" / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": dt.datetime.now().isoformat(timespec="seconds"), "event": "council", **event}) + "\n")
    except OSError:
        pass


def run_member(command: str, packet: str, timeout: int, prompt_file: Path) -> tuple:
    """Run one member command on a packet. Returns (ok, text)."""
    import review  # noqa: PLC0415

    try:
        argv = review.split_command(command.replace("{prompt_file}", str(prompt_file)))
    except ValueError as exc:
        return False, f"could not parse the command: {exc}"
    if not argv:
        return False, "empty command"
    use_stdin = "{prompt_file}" not in command
    kwargs: dict = {"cwd": str(ROOT), "stdin": subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                    "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000200  # CREATE_NEW_PROCESS_GROUP, so the whole tree can be killed
    else:
        kwargs["start_new_session"] = True
    try:
        if not use_stdin:
            prompt_file.write_text(packet, encoding="utf-8")
        proc = subprocess.Popen(argv, **kwargs)
    except FileNotFoundError:
        return False, f"could not start {argv[0]!r}"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"could not run {argv[0]!r}: {exc}"
    try:
        out, err = proc.communicate(input=packet.encode("utf-8") if use_stdin else None, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            else:
                os.killpg(proc.pid, 9)
        except (OSError, ProcessLookupError):
            pass
        try:
            proc.communicate(timeout=10)
        except (subprocess.TimeoutExpired, ValueError):
            pass
        return False, f"no answer within {timeout} seconds"
    text = (out or b"").decode("utf-8", "replace").strip()
    stderr = (err or b"").decode("utf-8", "replace").strip()
    if proc.returncode != 0:
        return False, f"exit {proc.returncode}: {(text or stderr)[-400:]}"
    if not text:
        return False, "no output"
    return True, text


def run_all(members: list, packets: dict, timeout: int, stamp: str, stage: str) -> dict:
    """Run every member on its packet at the same time; a member that fails is reported, not fatal."""
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(members))) as pool:
        futures = {pool.submit(run_member, m["command"], packets[m["name"]], timeout,
                               REVIEWS / f"{stamp}-{stage}-{m['name']}.prompt.md"): m["name"] for m in members}
        for fut in concurrent.futures.as_completed(futures):
            out[futures[fut]] = fut.result()
    return out


def parse_ranking(text: str, labels: list) -> list:
    """The last RANKING line, as an ordered list of labels; unknown or repeated labels are dropped."""
    found = RANKING.findall(text or "")
    if not found:
        return []
    order, seen = [], set()
    for part in found[-1].split(">"):  # each part is a label, optionally written as "Answer B"
        token = part.strip().split()[-1].upper() if part.strip() else ""
        if token in labels and token not in seen:
            order.append(token)
            seen.add(token)
    return order


def borda(rankings: dict, labels: list) -> dict:
    """Points per label: a first place among n answers is worth n-1, last is worth 0; unranked answers get nothing."""
    scores = {lab: 0 for lab in labels}
    n = len(labels)
    for order in rankings.values():
        for pos, lab in enumerate(order):
            scores[lab] += n - 1 - pos
    return scores


def redact(text: str) -> str:
    try:
        import kg  # noqa: PLC0415

        for pat in kg.SECRET_PATTERNS:
            text = pat.sub("[REDACTED]", text)
    except Exception:  # noqa: BLE001
        pass
    return text


def scan_or_refuse(texts: list) -> list:
    import kg  # noqa: PLC0415

    hits = set()
    for t in texts:
        hits.update(kg.find_secrets(t))
    return sorted(hits)


def hold_council(mode: str, request: str, packet: str, to_scan: list, s: dict, dry_run: bool) -> tuple:
    """Returns (exit code, report path or None, verdict)."""
    members = s["members"]
    hits = scan_or_refuse(to_scan + [packet])
    if hits:
        print(f"refused: what the council would receive looks like it contains a secret ({', '.join(hits)}). Nothing was sent.")
        log_signal({"mode": mode, "verdict": "refused"})
        return 4, None, "REFUSED"
    REVIEWS.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    chair_name = next((m["name"] for m in members if m["command"] == s["chair"]), "chair") if s["chair"] else (members[0]["name"] + " (default chair)")
    # The material every member answered from: carried into the ranking and chair stages so those judgements rest
    # on the change, not only on the answers' assertions. Already secret-scanned above and bounded by max_chars.
    lead = ASK_INSTRUCTIONS if mode == "ask" else ""
    material = "\n\n## What every member answered from\n\n" + (packet.replace(lead, "", 1) if lead else packet).strip() + "\n"
    if dry_run:
        path = REVIEWS / f"{stamp}-council-packet.md"
        path.write_text(packet, encoding="utf-8")
        print(f"dry run: packet of {len(packet)} characters written to {path.relative_to(ROOT).as_posix()}; "
              f"would go to {len(members)} member(s): {', '.join(m['name'] for m in members)}; chair: {chair_name}")
        return 0, path, "DRY-RUN"

    def write_minimal(answers: dict, note: str) -> Path:
        rep = [f"# Council {stamp} ({mode})", "", f"Members: {', '.join(m['name'] for m in members)}", "", "## Request", "", request.strip(), "", "## Answers", ""]
        for m in members:
            ok, text = answers[m["name"]]
            rep += [f"### {m['name']}: {'answer' if ok else 'no answer'}", "", redact(text), ""]
        rep += [note]
        p = REVIEWS / f"{stamp}-council.md"
        p.write_text("\n".join(rep) + "\n", encoding="utf-8")
        return p

    # Stage 1: independent answers.
    answers = run_all(members, {m["name"]: packet for m in members}, s["timeout_s"], stamp, "answer")
    # A member's answer is forwarded to the other members and the chair, so scan it like anything else that moves.
    for m in members:
        ok, text = answers[m["name"]]
        if ok:
            leaked = scan_or_refuse([text])
            if leaked:
                answers[m["name"]] = (False, f"withheld: the answer looked like it contained a secret ({', '.join(leaked)})")
    good = [m for m in members if answers[m["name"]][0]]
    if len(good) < 2:
        for m in members:
            ok, text = answers[m["name"]]
            print(f"  {m['name']}: {'answered' if ok else text}")
        print("fewer than two members answered; nothing to rank")
        log_signal({"mode": mode, "verdict": "failed", "answered": len(good)})
        return 5, write_minimal(answers, "Fewer than two members answered, so there was nothing to rank."), "FAILED"
    chair_cmd = s["chair"] or good[0]["command"]  # default chair must be a member that actually answered
    if not s["chair"]:
        chair_name = good[0]["name"] + " (default chair)"

    # Stage 2: anonymous ranking. A fixed shuffle per council; nobody, the chair included, sees names before the rankings are in.
    rng = random.Random(stamp)
    order = good[:]
    rng.shuffle(order)
    labels = [LABELS[i] for i in range(len(order))]
    by_label = {LABELS[i]: m for i, m in enumerate(order)}
    example = " > ".join(labels)
    block = "\n\n".join(f"### Answer {lab}\n\n{answers[by_label[lab]['name']][1]}" for lab in labels)
    rank_packet = (RANK_INSTRUCTIONS.format(n=len(labels), labels=", ".join(labels), example=example)
                   + "\n## Request\n\n" + request.strip() + material + "\n## Answers\n\n" + block + "\n")
    rank_out = run_all(good, {m["name"]: rank_packet for m in good}, s["timeout_s"], stamp, "rank")
    rankings = {m["name"]: parse_ranking(rank_out[m["name"]][1], labels) for m in good if rank_out[m["name"]][0]}
    scores = borda(rankings, labels)
    own_label = {m["name"]: lab for lab, m in by_label.items()}
    self_first = [name for name, order_ in rankings.items() if order_ and order_[0] == own_label[name]]

    # Stage 3: the chair, with names and rankings on the table.
    ranking_lines = []
    for m in good:  # one line per member, so a failed or unparseable ranking is on the record too
        name = m["name"]
        if name in rankings and rankings[name]:
            ranking_lines.append(f"- {name}: " + " > ".join(f"{lab} ({by_label[lab]['name']})" for lab in rankings[name]))
        elif rank_out[name][0]:
            ranking_lines.append(f"- {name}: no usable RANKING line in the reply")
        else:
            ranking_lines.append(f"- {name}: did not rank ({rank_out[name][1]})")
    score_lines = [f"- {lab} ({by_label[lab]['name']}): {scores[lab]} points" for lab in sorted(labels, key=lambda x: -scores[x])]
    chair_packet = (CHAIR_INSTRUCTIONS.format(n=len(labels)) + (CHAIR_REVIEW_TAIL if mode == "review" else "")
                    + "\n## Request\n\n" + request.strip() + material + "\n## Answers\n\n"
                    + "\n\n".join(f"### Answer {lab} (by {by_label[lab]['name']})\n\n{answers[by_label[lab]['name']][1]}" for lab in labels)
                    + "\n\n## Rankings (made anonymously)\n\n" + "\n".join(ranking_lines) + "\n\n## Points\n\n" + "\n".join(score_lines) + "\n")
    chair_ok, chair_text = run_member(chair_cmd, chair_packet, s["timeout_s"], REVIEWS / f"{stamp}-chair.prompt.md")
    verdict = "NONE"
    if mode == "review":
        import review  # noqa: PLC0415

        found = review.VERDICT.findall(chair_text if chair_ok else "")
        verdict = found[-1].upper() if found else "NONE"

    # The record.
    report = [f"# Council {stamp} ({mode})", "", f"Members: {', '.join(m['name'] for m in members)}; chair: {chair_name}", "",
              "## Request", "", request.strip(), "", "## Answers", ""]
    for lab in labels:
        name = by_label[lab]["name"]
        report += [f"### {lab}: {name}", "", redact(answers[name][1]), ""]
    for m in members:
        if not answers[m["name"]][0]:
            report += [f"### {m['name']}: no answer", "", answers[m["name"]][1], ""]
    report += ["## Rankings", "", "Each member ranked all answers without seeing the authors.", ""] + ranking_lines + ["", "Points:", ""] + score_lines
    if self_first:
        report += ["", f"Self-preference: {', '.join(self_first)} ranked their own answer first. Labels were anonymous, so this is either "
                   "a genuine judgement or the bias every model has for its own style; weigh those rankings accordingly."]
    report += ["", "## Chair", "", redact(chair_text) if chair_ok else f"The chair failed: {chair_text}", "",
               "A council's agreement is several opinions de-biased by anonymous ranking; it is not verification. "
               "Where a command can check the answer, run the command."]
    path = REVIEWS / f"{stamp}-council.md"
    path.write_text("\n".join(report) + "\n", encoding="utf-8")
    log_signal({"mode": mode, "verdict": verdict if mode == "review" else ("answered" if chair_ok else "chair-failed"),
                "members": len(good), "self_first": self_first})
    print(f"council of {len(good)}: report {path.relative_to(ROOT).as_posix()}"
          + (f", verdict {verdict}" if mode == "review" else "") + (f", self-preference: {', '.join(self_first)}" if self_first else ""))
    body = (chair_text if chair_ok else f"the chair failed: {chair_text}").strip()
    print(body[:4000] + ("\n[...]" if len(body) > 4000 else ""))
    if not chair_ok:
        return 5, path, verdict
    if mode == "review":
        return {"ACCEPT": 0, "REJECT": 1}.get(verdict, 2), path, verdict
    return 0, path, verdict


def main(argv: list | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(prog="council.py", description="Several models answer, rank each other anonymously, a chair concludes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="a question, decision or design choice")
    a.add_argument("--question", default="")
    a.add_argument("--question-file", default="")
    a.add_argument("--context-file", action="append", default=[], help="file(s) every member gets with the question")
    a.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("review", help="review the current change, like review.py but with the whole council")
    r.add_argument("--requirement", default="")
    r.add_argument("--requirement-file", default="")
    r.add_argument("--evidence-file", default="")
    r.add_argument("--base", default="")
    r.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    s = settings()
    if not args.dry_run and (not s["enabled"] or len(s["members"]) < 2):
        print("the council is off. Set council.enabled to true and at least two council.members (name and command) in "
              ".claude/kit/config.json; see docs/how-it-works.md#council. Or use --dry-run to see the packet.")
        return 3
    if args.dry_run and len(s["members"]) < 2:
        s["members"] = s["members"] + [{"name": f"member{i + 1}", "command": ""} for i in range(len(s["members"]), 2)]

    if args.cmd == "ask":
        question = args.question
        if args.question_file:
            question = (ROOT / args.question_file).read_text(encoding="utf-8", errors="replace")
        if not question.strip():
            print("give --question or --question-file")
            return 2
        context = []
        for rel in args.context_file:
            try:
                context.append(f"### {rel}\n\n{(ROOT / rel).read_text(encoding='utf-8', errors='replace')[:s['max_chars']]}")
            except OSError as exc:
                print(f"could not read {rel}: {exc}")
                return 2
        packet = ASK_INSTRUCTIONS + "\n## Question\n\n" + question.strip() + "\n" + ("\n## Context\n\n" + "\n\n".join(context) + "\n" if context else "")
        code, _, _ = hold_council("ask", question, packet, context, s, args.dry_run)
        return code

    import review  # noqa: PLC0415

    requirement = args.requirement
    if args.requirement_file:
        requirement = (ROOT / args.requirement_file).read_text(encoding="utf-8", errors="replace")
    evidence = (ROOT / args.evidence_file).read_text(encoding="utf-8", errors="replace") if args.evidence_file else ""
    packet, _, full_change = review.build_packet(requirement, args.base, evidence, s["max_chars"])
    request = "Review the change described in the packet against this requirement:\n\n" + (requirement.strip() or "(none given: judge from the diff and the ledger goal)")
    code, _, _ = hold_council("review", request, packet, [full_change], s, args.dry_run)
    return code


if __name__ == "__main__":
    sys.exit(main())
