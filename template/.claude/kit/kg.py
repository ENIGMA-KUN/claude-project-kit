#!/usr/bin/env python3
"""Knowledge graph tool for the project kit.

Nodes are Markdown files under knowledge/ with YAML frontmatter. A node's id is
its path relative to knowledge/, without the .md suffix (for example
"lessons/use-uv-not-pip"). Typed edges come from the `relations` frontmatter
map. Untyped edges come from Markdown links between nodes.

Standard library only, so it runs wherever Claude Code can run Python.

Commands:
  build                 regenerate knowledge/index.md and knowledge/_graph.json
  validate [--strict]   schema, edge, drift, staleness and secret checks
  query TEXT            BM25 search over active nodes, with 1-hop neighbours
  show ID               print one node with its edges
  new TYPE SLUG         scaffold a node with dated frontmatter
  stale                 nodes past review_by or whose paths no longer exist
  stats [--json]        counts used by hooks and self-consistency checks
  signals [--days N]    friction summary and lesson effectiveness
  codemap               regenerate .claude/kit/code-map.yaml from the file tree
  mermaid               print the graph as a Mermaid flowchart
  log MESSAGE           prepend an entry to knowledge/log.md
  doctor [--json]       installation health, context maturity; --json adds the HUD: layers, guards, canary, ledger,
                        recalled lessons, upkeep, skill scan, every skill, command, agent and hook with its source
  skills list           every skill, command and agent this project sees (project, plugin, user) and whether it is on
  skills off|on NAME    move a project skill between .claude/skills/ and .claude/skills-off/
  skills import SRC NAME  copy a skill, command or agent from a folder, a sibling project or the kit template, scanned first
  skills available SRC  what a folder offers for import; skills browse [DIR] lists folders with counts; skills scan runs guard.py
  keys [list|set|unset] environment variables the tools expect, set or not (never the value); set stores one in the user scope
  author [on|off]       author mode: Claude Code's commit and PR attribution hidden (on) or back to its default (off) in your user
                        settings, or with --scope project|local in the project's; author alone says which file decides
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

KIT_VERSION = "1.5.0"

TYPE_DIRS = {
    "architecture": "architecture",
    "decision": "decisions",
    "lesson": "lessons",
    "solution": "solutions",
    "concept": "concepts",
    "procedure": "procedures",
    "proposal": "_inbox",
}
CORE_TYPES = set(TYPE_DIRS)
NODE_STATUSES = {"candidate", "active", "superseded", "archived"}
PROPOSAL_STATUSES = {"proposed", "accepted", "rejected", "deferred"}
SERVED_STATUSES = {"active"}
STRONG_RELATIONS = {"depends_on", "supersedes", "superseded_by", "part_of", "implements"}
KNOWN_RELATIONS = STRONG_RELATIONS | {"related", "contradicts", "caused_by", "fixes", "example_of"}
RESERVED_FILES = {"index.md", "log.md", "readme.md"}
LESSON_KINDS = {"fact", "steering"}  # fact: project knowledge no model could know; steering: compensates for a model weakness
DEFAULT_REVIEW_DAYS = {
    "architecture": 60,
    "decision": 180,
    "lesson": 90,
    "solution": 120,
    "concept": 180,
    "procedure": 90,
    "proposal": 30,
}
SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build",
    ".next", ".nuxt", "target", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".idea", ".vscode", "coverage", ".gradle", ".terraform", ".cache", "site-packages",
}

# Deterministic secret scan. A prompt line asking the model to skip secrets is
# not a control; this is. Values that look like placeholders are ignored.
SECRET_RULES = [
    ("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("sk- style API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("credential assignment", re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?(?![$<{%(])(?!your)[^\s'\"]{12,}")),
]
SECRET_PATTERNS = [pat for _, pat in SECRET_RULES]

STOPWORDS = set(
    """a an and are as at be but by for from has have how i if in into is it its of on or our so
    that the their then there these this to was we what when where which who why will with you
    your do does did not can should would could just also any all more most some than too very
    about after before over under up out get got may might must me my please let lets ok okay
    here now want need like make sure""".split()
)

K1, B = 1.2, 0.75


# --------------------------------------------------------------------------- paths


def find_root(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    here = Path(__file__).resolve()
    if here.parent.name == "kit" and here.parent.parent.name == ".claude":
        return here.parents[2]
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and Path(env).is_dir():
        return Path(env).resolve()
    cwd = Path.cwd().resolve()
    for cand in [cwd, *cwd.parents]:
        if (cand / ".claude" / "kit").is_dir() or (cand / "knowledge").is_dir():
            return cand
    return cwd


def today() -> dt.date:
    return dt.date.today()


def parse_date(value) -> dt.date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return dt.date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def load_config(root: Path) -> dict:
    path = root / ".claude" / "kit" / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(root: Path, cfg: dict) -> None:
    path = root / ".claude" / "kit" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------- frontmatter


def _split_inline_list(s: str) -> list:
    items, buf, quote = [], [], None
    for ch in s:
        if quote:
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
        elif ch in "\"'" and not "".join(buf).strip():
            quote = ch
        elif ch == ",":
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    last = "".join(buf).strip()
    if last:
        items.append(last)
    return [i for i in items if i]


def _parse_value(raw: str):
    v = raw.strip()
    if not v:
        return ""
    if v[0] in "\"'":
        end = v.find(v[0], 1)
        return v[1:end] if end != -1 else v[1:]
    if v[0] == "[":
        depth, quote = 0, None
        for i, ch in enumerate(v):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    return _split_inline_list(v[1:i])
        return _split_inline_list(v[1:])
    v = re.split(r"\s+#", v, maxsplit=1)[0].strip()
    if v.lower() == "true":
        return True
    if v.lower() == "false":
        return False
    if v.lower() in ("null", "~"):
        return None
    return v


def parse_frontmatter(text: str):
    """Parse the YAML subset the kit uses. Returns (meta, body, error)."""
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        return {}, text, "missing frontmatter"
    lines = text.splitlines()
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, text, "unterminated frontmatter"
    body = "\n".join(lines[end + 1:])
    meta: dict = {}
    key = None
    sub = None
    sub_indent = 0
    for n, raw in enumerate(lines[1:end], start=2):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        if indent == 0:
            k, sep, v = line.partition(":")
            if not sep:
                return meta, body, f"frontmatter line {n}: expected 'key: value'"
            key, sub = k.strip(), None
            meta[key] = _parse_value(v) if v.strip() else None
            continue
        if key is None:
            return meta, body, f"frontmatter line {n}: indented line without a parent key"
        if line.startswith("- ") or line == "-":
            item = _parse_value(line[1:].strip())
            if sub is not None and indent > sub_indent and isinstance(meta.get(key), dict):
                meta[key].setdefault(sub, [])
                if not isinstance(meta[key][sub], list):
                    meta[key][sub] = [meta[key][sub]] if meta[key][sub] else []
                meta[key][sub].append(item)
            else:
                if not isinstance(meta.get(key), list):
                    meta[key] = []
                meta[key].append(item)
            continue
        k2, sep, v2 = line.partition(":")
        if not sep:
            return meta, body, f"frontmatter line {n}: expected 'key: value'"
        if not isinstance(meta.get(key), dict):
            meta[key] = {}
        k2 = k2.strip()
        if v2.strip():
            meta[key][k2] = _parse_value(v2)
            sub = None
        else:
            meta[key][k2] = []
            sub, sub_indent = k2, indent
    return meta, body, None


def as_list(value) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return [str(value)]


# --------------------------------------------------------------------------- nodes


def normalize_id(ref: str, base_dir: str = "") -> str:
    ref = ref.strip().replace("\\", "/")
    ref = ref.split("#", 1)[0]
    if ref.startswith("./") or ref.startswith("../"):
        parts = [p for p in base_dir.split("/") if p]
        for seg in ref.split("/"):
            if seg == "..":
                if parts:
                    parts.pop()
            elif seg not in (".", ""):
                parts.append(seg)
        ref = "/".join(parts)
    ref = ref.lstrip("/")
    if ref.startswith("knowledge/"):
        ref = ref[len("knowledge/"):]
    if ref.endswith(".md"):
        ref = ref[:-3]
    return ref


LINK_RE = re.compile(r"\]\(([^)\s]+?\.md)(?:#[^)]*)?\)")


def load_nodes(root: Path) -> tuple[dict, list]:
    kdir = root / "knowledge"
    nodes: dict = {}
    problems: list = []
    if not kdir.is_dir():
        return nodes, problems
    for path in sorted(kdir.rglob("*.md")):
        rel = path.relative_to(kdir)
        parts = rel.parts
        if any(p.startswith(".") for p in parts):
            continue
        if path.name.lower() in RESERVED_FILES or path.name.startswith("_"):
            continue
        if any(p.startswith("_") and p != "_inbox" for p in parts[:-1]):
            continue
        node_id = rel.as_posix()[:-3]
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(("error", node_id, f"unreadable: {exc}"))
            continue
        meta, body, err = parse_frontmatter(text)
        if err:
            problems.append(("error", node_id, err))
        ntype = str(meta.get("type") or "").strip()
        default_status = "proposed" if ntype == "proposal" else "active"
        status = str(meta.get("status") or default_status).strip()
        base_dir = rel.parent.as_posix() if rel.parent.as_posix() != "." else ""
        relations: dict = {}
        rel_meta = meta.get("relations")
        if isinstance(rel_meta, dict):
            for rname, targets in rel_meta.items():
                ids = [normalize_id(t, base_dir) for t in as_list(targets)]
                if ids:
                    relations[rname] = ids
        links = []
        for m in LINK_RE.finditer(body):
            target = m.group(1)
            if target.startswith("http"):
                continue
            links.append(normalize_id(target if target.startswith(("./", "../", "/")) else "./" + target, base_dir))
        title = str(meta.get("title") or "").strip()
        if not title:
            h1 = re.search(r"^#\s+(.+)$", body, re.M)
            title = h1.group(1).strip() if h1 else path.stem.replace("-", " ")
        nodes[node_id] = {
            "id": node_id,
            "file": "knowledge/" + rel.as_posix(),
            "type": ntype,
            "status": status,
            "title": title,
            "description": str(meta.get("description") or "").strip(),
            "tags": as_list(meta.get("tags")),
            "rule": str(meta.get("rule") or "").strip(),
            "trigger": as_list(meta.get("trigger")),
            "paths": as_list(meta.get("paths")),
            "created": str(meta.get("created") or ""),
            "updated": str(meta.get("updated") or ""),
            "review_by": str(meta.get("review_by") or ""),
            "severity": str(meta.get("severity") or ""),
            "confidence": str(meta.get("confidence") or ""),
            "source": str(meta.get("source") or ""),
            "relations": relations,
            "links": sorted(set(links)),
            "meta": meta,
            "body": body,
        }
    return nodes, problems


def edges_of(nodes: dict) -> list:
    out = []
    for n in nodes.values():
        for rname, targets in n["relations"].items():
            for t in targets:
                out.append((n["id"], rname, t))
        typed = {t for ts in n["relations"].values() for t in ts}
        for t in n["links"]:
            if t not in typed and t != n["id"]:
                out.append((n["id"], "links", t))
    return out


def neighbours(nodes: dict, node_id: str) -> list:
    res = []
    for src, rel, dst in edges_of(nodes):
        if src == node_id and dst in nodes:
            res.append((rel, dst))
        elif dst == node_id and src in nodes:
            res.append((f"<-{rel}", src))
    return res


# -------------------------------------------------------------------------- search


def _stem(tok: str) -> str:
    if len(tok) > 5 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("ed"):
        return tok[:-2]
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def tokenize(text: str) -> list:
    out = []
    for tok in re.findall(r"[a-z0-9_]+", text.lower()):
        pieces = [tok] + ([p for p in tok.split("_") if p] if "_" in tok else [])
        for p in pieces:
            if len(p) < 2 or p in STOPWORDS or p.isdigit():
                continue
            out.append(_stem(p))
    return out


def doc_tokens(node: dict) -> list:
    return (
        tokenize(node["title"]) * 3
        + tokenize(" ".join(node["tags"])) * 2
        + tokenize(node["description"]) * 2
        + tokenize(node["rule"]) * 2
        + tokenize(" ".join(node["trigger"])) * 3
        + tokenize(" ".join(node["paths"]))
        + tokenize(node["body"])
    )


class Index:
    def __init__(self, nodes: dict, statuses: set | None = None):
        self.docs = []
        for n in nodes.values():
            if statuses is not None and n["status"] not in statuses:
                continue
            toks = doc_tokens(n)
            self.docs.append((n, Counter(toks), max(len(toks), 1)))
        self.n = len(self.docs)
        self.avgdl = (sum(d[2] for d in self.docs) / self.n) if self.n else 1.0
        self.df: Counter = Counter()
        for _, counts, _ in self.docs:
            self.df.update(counts.keys())

    def search(self, query: str, k: int = 5, min_terms: int = 1, types: set | None = None) -> list:
        terms = list(dict.fromkeys(tokenize(query)))
        results = []
        for node, counts, dl in self.docs:
            if types and node["type"] not in types:
                continue
            score, matched = 0.0, 0
            for t in terms:
                f = counts.get(t)
                if not f:
                    continue
                matched += 1
                idf = math.log(1 + (self.n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                score += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / self.avgdl))
            if matched >= min_terms and score > 0:
                results.append((round(score, 3), matched, node))
        results.sort(key=lambda r: (-r[0], r[2]["id"]))
        return results[:k]


# ---------------------------------------------------------------------- validation


def path_exists(root: Path, pattern: str) -> bool:
    pattern = pattern.strip()
    while pattern.startswith("./"):
        pattern = pattern[2:]
    if not pattern:
        return True
    if not any(ch in pattern for ch in "*?["):
        return (root / pattern).exists()
    try:
        return next(iter(root.glob(pattern)), None) is not None
    except (ValueError, OSError):
        return True


def find_secrets(text: str) -> list:
    """Return the kinds of secret found. Never echo the matched value itself."""
    return [label for label, pat in SECRET_RULES if pat.search(text)]


def validate(root: Path, nodes: dict, problems: list) -> tuple[list, list]:
    errors = [f"{nid}: {msg}" for lvl, nid, msg in problems if lvl == "error"]
    warnings = []
    titles = defaultdict(list)
    superseded_targets = {t for n in nodes.values() for t in n["relations"].get("supersedes", [])}
    for n in nodes.values():
        nid = n["id"]
        if not n["type"]:
            errors.append(f"{nid}: missing required 'type'")
        elif n["type"] not in CORE_TYPES:
            warnings.append(f"{nid}: unknown type '{n['type']}' (allowed, but not one of {sorted(CORE_TYPES)})")
        allowed = PROPOSAL_STATUSES if n["type"] == "proposal" else NODE_STATUSES
        if n["status"] not in allowed:
            errors.append(f"{nid}: status '{n['status']}' not in {sorted(allowed)}")
        if not n["description"] and n["type"] != "proposal":
            warnings.append(f"{nid}: no description (retrieval and the index rely on it)")
        if n["type"] == "lesson" and not n["rule"]:
            warnings.append(f"{nid}: lesson without a one-line 'rule'")
        if n["status"] == "superseded" and nid not in superseded_targets and not n["relations"].get("superseded_by"):
            warnings.append(f"{nid}: superseded but nothing points to its successor")
        for rname, targets in n["relations"].items():
            if rname not in KNOWN_RELATIONS:
                warnings.append(f"{nid}: unknown relation '{rname}'")
            for t in targets:
                if t not in nodes:
                    msg = f"{nid}: {rname} -> '{t}' does not exist"
                    (errors if rname in STRONG_RELATIONS else warnings).append(msg)
                elif rname == "contradicts" and n["status"] == "active" and nodes[t]["status"] == "active":
                    warnings.append(f"{nid}: unresolved contradiction with active node '{t}'")
        for t in n["links"]:
            if t not in nodes and not (root / "knowledge" / (t + ".md")).exists():
                warnings.append(f"{nid}: broken link to '{t}'")
        review = parse_date(n["review_by"])
        if review and review < today() and n["status"] in ("active", "candidate"):
            warnings.append(f"{nid}: stale, review_by {review} has passed")
        if n["status"] == "active":
            for pat in n["paths"]:
                if not path_exists(root, pat):
                    warnings.append(f"{nid}: drift, path '{pat}' matches nothing in the repo")
        secrets = find_secrets(n["body"] + "\n" + json.dumps(n["meta"], default=str))
        if secrets:
            errors.append(f"{nid}: possible secret in node ({', '.join(secrets)}); remove it")
        if n["status"] == "active":
            titles[n["title"].lower()].append(nid)
    for title, ids in titles.items():
        if len(ids) > 1:
            warnings.append(f"duplicate active title '{title}': {', '.join(ids)}")
    return errors, warnings


def stale_report(root: Path, nodes: dict) -> list:
    out = []
    for n in nodes.values():
        if n["status"] not in ("active", "candidate"):
            continue
        reasons = []
        review = parse_date(n["review_by"])
        if review and review < today():
            reasons.append(f"review_by {review} passed")
        missing = [p for p in n["paths"] if not path_exists(root, p)]
        if missing:
            reasons.append("paths gone: " + ", ".join(missing))
        if reasons:
            out.append((n["id"], n["title"], "; ".join(reasons)))
    return out


# --------------------------------------------------------------------------- build


def render_index(nodes: dict) -> str:
    by_type = defaultdict(list)
    counts = Counter(n["status"] for n in nodes.values() if n["type"] != "proposal")
    proposals = [n for n in nodes.values() if n["type"] == "proposal" and n["status"] == "proposed"]
    candidates = [n for n in nodes.values() if n["status"] == "candidate"]
    for n in nodes.values():
        if n["status"] == "active":
            by_type[n["type"] or "untyped"].append(n)
    lines = [
        "# Knowledge index",
        "",
        "Generated by `python .claude/kit/kg.py build`. Edit the nodes, not this file.",
        "",
        "Status: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) + f". Built {today()}.",
        "",
    ]
    order = ["architecture", "decision", "concept", "procedure", "solution", "lesson"]
    for t in order + sorted(set(by_type) - set(order)):
        items = sorted(by_type.get(t, []), key=lambda n: n["title"].lower())
        if not items:
            continue
        lines.append(f"## {t.capitalize()} ({len(items)})")
        lines.append("")
        for n in items:
            rel = n["file"][len("knowledge/"):]
            desc = n["rule"] if t == "lesson" and n["rule"] else n["description"]
            lines.append(f"- [{n['title']}]({rel})" + (f": {desc}" if desc else ""))
        lines.append("")
    if candidates:
        lines += [f"## Candidates, not served to sessions ({len(candidates)})", ""]
        for n in sorted(candidates, key=lambda n: n["id"]):
            lines.append(f"- [{n['title']}]({n['file'][len('knowledge/'):]})")
        lines.append("")
    if proposals:
        lines += [f"## Pending proposals ({len(proposals)}), review with /curate", ""]
        for n in sorted(proposals, key=lambda n: n["id"]):
            lines.append(f"- [{n['title']}]({n['file'][len('knowledge/'):]})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build(root: Path, quiet: bool = False) -> dict:
    nodes, problems = load_nodes(root)
    kdir = root / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "index.md").write_text(render_index(nodes), encoding="utf-8")
    graph = {
        "version": KIT_VERSION,
        "built": dt.datetime.now().isoformat(timespec="seconds"),
        "nodes": [
            {k: n[k] for k in ("id", "file", "type", "status", "title", "description", "tags", "rule", "paths", "review_by")}
            for n in nodes.values()
        ],
        "edges": [{"from": s, "rel": r, "to": d} for s, r, d in edges_of(nodes)],
    }
    (kdir / "_graph.json").write_text(json.dumps(graph, indent=1) + "\n", encoding="utf-8")
    if not quiet:
        print(f"built knowledge/index.md and knowledge/_graph.json: {len(nodes)} nodes, {len(graph['edges'])} edges")
    return graph


# -------------------------------------------------------------------------- signals


def signals_path(root: Path) -> Path:
    return root / ".claude" / "kit" / "signals" / "events.jsonl"


def read_events(root: Path, days: int | None = None) -> list:
    path = signals_path(root)
    if not path.exists():
        return []
    cutoff = dt.datetime.now() - dt.timedelta(days=days) if days else None
    events = []
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if cutoff:
                try:
                    if dt.datetime.fromisoformat(ev.get("ts", "")[:19]) < cutoff:
                        continue
                except ValueError:
                    continue
            events.append(ev)
    return events


def signals_summary(root: Path, nodes: dict, days: int) -> dict:
    events = read_events(root, days)
    by_event = Counter(e.get("event") for e in events)
    by_category = Counter(e.get("category") for e in events if e.get("category"))
    patterns: dict = defaultdict(lambda: {"count": 0, "sessions": set(), "example": ""})
    for e in events:
        if e.get("event") == "tool_failure":
            p = patterns[e.get("key", "?")]
            p["count"] += 1
            p["sessions"].add(e.get("session", "?"))
            p["example"] = p["example"] or e.get("text", "")
    top = sorted(patterns.items(), key=lambda kv: -kv[1]["count"])[:12]
    corrections = [e for e in events if e.get("event") == "correction"][-10:]
    injected = Counter()
    for e in events:
        if e.get("event") == "injected":
            injected.update(e.get("nodes", []))
    lesson_report = []
    all_events = read_events(root)
    for n in nodes.values():
        if n["type"] != "lesson" or n["status"] != "active":
            continue
        created = parse_date(n["created"])
        triggers = [t.lower() for t in n["trigger"]]
        recurrences = 0
        if triggers and created:
            for e in all_events:
                if e.get("event") not in ("tool_failure", "correction"):
                    continue
                if (parse_date(e.get("ts", "")) or dt.date.min) <= created:
                    continue
                text = (e.get("text", "") + " " + e.get("key", "")).lower()
                if any(t in text for t in triggers):
                    recurrences += 1
        lesson_report.append({
            "id": n["id"],
            "injected": injected.get(n["id"], 0),
            "recurrences_since_created": recurrences,
            "has_trigger": bool(triggers),
        })
    sessions = {e.get("session") for e in events if e.get("session")}
    return {
        "days": days,
        "sessions": len(sessions),
        "events": dict(by_event),
        "categories": dict(by_category),
        "top_failure_patterns": [
            {"key": k, "count": v["count"], "sessions": len(v["sessions"]), "example": v["example"][:160]}
            for k, v in top
        ],
        "recent_corrections": [{"ts": e.get("ts", "")[:16], "text": e.get("text", "")[:200]} for e in corrections],
        "injected": dict(injected.most_common(20)),
        "lessons": lesson_report,
    }


# ------------------------------------------------------------------------- codemap


MANIFESTS = [
    "package.json", "pnpm-workspace.yaml", "tsconfig.json", "pyproject.toml", "setup.py", "setup.cfg",
    "requirements.txt", "requirements-dev.txt", "environment.yml", "Pipfile", "poetry.lock", "uv.lock",
    "Cargo.toml", "go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "composer.json",
    "Makefile", "justfile", "Taskfile.yml", "Dockerfile", "docker-compose.yml", "compose.yaml",
    "CMakeLists.txt", "tox.ini", "noxfile.py", "pytest.ini", ".pre-commit-config.yaml", "mkdocs.yml",
    "dvc.yaml", "params.yaml", "MLproject", "Snakefile", "deno.json", "bun.lockb", "turbo.json", "nx.json",
]
LANG_BY_EXT = {
    ".py": "python", ".ipynb": "notebook", ".ts": "typescript", ".tsx": "typescript", ".js": "javascript",
    ".jsx": "javascript", ".mjs": "javascript", ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin",
    ".rb": "ruby", ".php": "php", ".cs": "csharp", ".cpp": "cpp", ".cc": "cpp", ".c": "c", ".h": "c",
    ".swift": "swift", ".scala": "scala", ".r": "r", ".jl": "julia", ".sql": "sql", ".sh": "shell",
    ".ps1": "powershell", ".vue": "vue", ".svelte": "svelte", ".dart": "dart", ".lua": "lua", ".tf": "terraform",
}
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[a-z]+$")


def list_files(root: Path) -> list:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard"], cwd=root,
            capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace",
        )
        if out.returncode == 0 and out.stdout.strip():
            return [line for line in out.stdout.splitlines() if line]
    except (OSError, subprocess.SubprocessError):
        pass
    files = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
        for f in fns:
            files.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
        if len(files) > 50000:
            break
    return files


def yq(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def codemap(root: Path) -> str:
    files = [f for f in list_files(root) if not f.startswith((".claude/kit/", "knowledge/_graph"))]
    top: dict = defaultdict(lambda: {"count": 0, "ext": Counter()})
    langs: Counter = Counter()
    tests = 0
    manifests = []
    instructions = []
    for f in files:
        parts = f.split("/")
        ext = os.path.splitext(f)[1].lower()
        if ext in LANG_BY_EXT:
            langs[LANG_BY_EXT[ext]] += 1
        if TEST_RE.search(f):
            tests += 1
        if len(parts) <= 3 and parts[-1] in MANIFESTS:
            manifests.append(f)
        if f.startswith(".github/workflows/"):
            manifests.append(f)
        if parts[-1] in ("CLAUDE.md", "AGENTS.md", "CLAUDE.local.md", "GEMINI.md"):
            try:
                text = (root / f).read_text(encoding="utf-8", errors="replace")
                h1 = re.search(r"^#\s+(.+)$", text, re.M)
                instructions.append((f, text.count("\n") + 1, h1.group(1).strip() if h1 else ""))
            except OSError:
                pass
        key = parts[0] + "/" if len(parts) > 1 else "(root files)"
        top[key]["count"] += 1
        if ext:
            top[key]["ext"][ext] += 1
    lines = [
        "# Generated by `python .claude/kit/kg.py codemap`. Do not edit by hand.",
        "# Shape of the repository, for orientation before creating files or modules.",
        f"generated: {yq(dt.datetime.now().isoformat(timespec='seconds'))}",
        f"total_files: {len(files)}",
        f"test_files: {tests}",
        "languages:",
    ]
    for lang, c in langs.most_common(8):
        lines.append(f"  {lang}: {c}")
    lines.append("top_level:")
    for key, info in sorted(top.items(), key=lambda kv: -kv[1]["count"])[:25]:
        exts = ", ".join(e for e, _ in info["ext"].most_common(3))
        lines.append(f"  - {{path: {yq(key)}, files: {info['count']}, main_ext: {yq(exts)}}}")
    lines.append("manifests:")
    for m in sorted(set(manifests))[:30]:
        lines.append(f"  - {yq(m)}")
    lines.append("instruction_files:")
    for f, n, h1 in instructions[:20]:
        lines.append(f"  - {{path: {yq(f)}, lines: {n}, title: {yq(h1)}}}")
    text = "\n".join(lines) + "\n"
    out = root / ".claude" / "kit" / "code-map.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


# -------------------------------------------------------------------------- doctor


def rule_frontmatter_has_paths(path: Path) -> bool:
    try:
        meta, _, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return False
    return bool(meta.get("paths"))


def doctor(root: Path, session: str = "") -> dict:
    report: dict = {"root": str(root), "python": sys.version.split()[0], "checks": [], "warnings": []}
    cfg = load_config(root)
    claude_md = root / "CLAUDE.md"
    cm_lines = cm_tokens = 0
    sections = 0
    if claude_md.exists():
        text = claude_md.read_text(encoding="utf-8", errors="replace")
        cm_lines = text.count("\n") + 1
        cm_tokens = len(text) // 4
        sections = len(re.findall(r"^## ", text, re.M))
        report["checks"].append(f"CLAUDE.md: {cm_lines} lines, about {cm_tokens} tokens, {sections} sections")
        if cm_lines > 200:
            report["warnings"].append("CLAUDE.md is over 200 lines; move subsystem rules to .claude/rules/ with paths, procedures to skills")
        if "{{" in text:
            report["warnings"].append("CLAUDE.md still has {{placeholders}}; run /kit-init")
    else:
        report["warnings"].append("no CLAUDE.md at the project root")
    rules_dir = root / ".claude" / "rules"
    always_on = scoped = 0
    always_tokens = 0
    if rules_dir.is_dir():
        for p in rules_dir.rglob("*.md"):
            if rule_frontmatter_has_paths(p):
                scoped += 1
            else:
                always_on += 1
                always_tokens += len(p.read_text(encoding="utf-8", errors="replace")) // 4
    report["checks"].append(f"rules: {always_on} always-on (about {always_tokens} tokens), {scoped} path-scoped")
    report["always_on_tokens"] = cm_tokens + always_tokens
    settings = root / ".claude" / "settings.json"
    hooks_ok = False
    if settings.exists():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
            blob = json.dumps(data.get("hooks", {}) if isinstance(data, dict) else {})
            hooks_ok = "kit_hook.py" in blob
            report["checks"].append("settings.json: kit hooks " + ("registered" if hooks_ok else "NOT registered"))
        except ValueError as exc:
            report["warnings"].append(f"settings.json is not valid JSON: {exc}")
    else:
        report["warnings"].append("no .claude/settings.json; hooks are not active")
    if not (root / ".claude" / "hooks" / "kit_hook.py").exists():
        report["warnings"].append(".claude/hooks/kit_hook.py is missing")
    incoming = root / ".claude" / "kit" / "incoming"
    if incoming.is_dir() and any(incoming.iterdir()):
        report["warnings"].append("files waiting in .claude/kit/incoming/ to be merged (run /kit-init --refresh)")
    nodes, _ = load_nodes(root)
    active = sum(1 for n in nodes.values() if n["status"] == "active")
    report["checks"].append(f"knowledge: {len(nodes)} nodes, {active} active")
    gi = root / ".gitignore"
    if gi.exists() and ".claude/kit/signals/" not in gi.read_text(encoding="utf-8", errors="replace"):
        report["warnings"].append(".gitignore does not exclude .claude/kit/signals/ (local friction data)")
    canaries = root / ".claude" / "kit" / "canaries.md"
    n_canaries = len(re.findall(r"^### ", canaries.read_text(encoding="utf-8"), re.M)) if canaries.exists() else 0
    events = read_events(root, 30)
    last_curate = parse_date(cfg.get("last_curate"))
    audits = list((root / ".claude" / "kit" / "reports").glob("audit-*.md")) if (root / ".claude" / "kit" / "reports").is_dir() else []
    level = 0
    if claude_md.exists():
        level = 1
        if sections >= 3 and cm_lines <= 200:
            level = 2
            if scoped >= 1 or active >= 5:
                level = 3
                if n_canaries >= 3 and events:
                    level = 4
                    if last_curate and (today() - last_curate).days <= 30 and audits:
                        level = 5
    report["maturity_level"] = level
    report["initialized"] = bool(cfg.get("initialized"))
    report["hooks_registered"] = hooks_ok
    report["last_curate"] = cfg.get("last_curate")
    protected = cfg.get("research", {}).get("protected_paths", [])
    baseline = root / ".claude" / "kit" / "research-baseline.json"
    if protected:
        report["checks"].append(f"research guard: {len(protected)} protected paths, baseline {'present' if baseline.exists() else 'missing'}")
        if not baseline.exists():
            report["warnings"].append("research paths are protected but no baseline exists; run `python .claude/kit/runlog.py baseline`")
    so = cfg.get("second_opinion", {})
    if so.get("enabled"):
        cmd = str(so.get("command") or "").split()
        found = bool(cmd) and shutil.which(cmd[0]) is not None
        report["checks"].append(f"second opinion: on, command {cmd[0] if cmd else '(none)'} {'found' if found else 'NOT found on PATH'}")
        if not found:
            report["warnings"].append("second_opinion is enabled but its command was not found on PATH")
    up = cfg.get("upkeep") or {}
    mode = str(up.get("mode") or "notify")
    try:
        up_state = json.loads((root / ".claude/kit/state/upkeep/state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        up_state = {}
    last_check = str(up_state.get("checked_at") or "")[:10] or "never"
    latest = str(((up_state.get("last") or {}).get("kit") or {}).get("latest") or "")
    behind = bool(latest) and _version_key(latest) > _version_key(KIT_VERSION)
    tools = (up_state.get("last") or {}).get("tools") or []
    flagged = sum(1 for t in tools if isinstance(t, dict) and any(isinstance(f, (list, tuple)) and f and f[0] in ("archived", "deprecated", "license", "moved", "stale") for f in t.get("flags") or []))
    report["checks"].append(f"upkeep: mode {mode}, last check {last_check}, kit {KIT_VERSION}"
                            + (f" ({latest} available)" if behind else "") + (f", {flagged} watched tools flagged" if flagged else ""))
    if behind:
        report["warnings"].append(f"kit {latest} is available; run `python .claude/kit/upkeep.py update` or /upkeep")
    report["upkeep_mode"] = mode
    report["research_protected_paths"] = len(protected)
    report["second_opinion"] = bool(so.get("enabled"))
    return hud_sections(root, cfg, report, nodes, session)


def _version_key(version: str) -> tuple:
    m = re.match(r"^v?(\d+(?:\.\d+)*)", version.strip())
    parts = [int(x) for x in m.group(1).split(".")] if m else [0]
    return tuple(parts + [0] * (4 - len(parts)))


# ----------------------------------------------------------------------------- hud

KIT_SKILL_NAMES = {"kit-init", "learn", "reflect", "curate", "recall", "decide", "experiment", "second-opinion", "upkeep", "handoff",
                   "loop-contract", "audit", "best-of", "design-loop", "council", "adopt", "kit-adopt"}
KIT_AGENT_NAMES = {"verifier", "curator", "design-judge"}
ITEM_DIRS = {"skill": "skills", "command": "commands", "agent": "agents"}
UPKEEP_ACT = {"archived", "deprecated", "license", "moved"}


def home_claude() -> Path:
    return Path.home() / ".claude"


def read_json_file(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) or default is None else default


def frontmatter_of(path: Path) -> dict:
    try:
        meta, _, _ = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace")[:6000])
    except OSError:
        return {}
    return meta if isinstance(meta, dict) else {}


KIT_IMPORT_ERRORS: dict = {}


def kit_module(name: str, root: Path):
    """Import one of the engine files next to kg.py and point its module-level paths at root (they are computed for its own folder)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        mod = __import__(name)
    except Exception as exc:  # noqa: BLE001
        KIT_IMPORT_ERRORS[name] = f"{type(exc).__name__}: {exc}"
        return None
    kit = root / ".claude" / "kit"
    if name == "guard":
        mod.ROOT, mod.KIT = root, kit
        mod.CANARY_FILE, mod.CANARY_LOG = kit / "canaries.md", kit / "canary-runs.jsonl"
    return mod


def note_event(root: Path, event: dict) -> None:
    """One line in the local signal log, so /curate sees what the HUD changed."""
    try:
        path = signals_path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": dt.datetime.now().isoformat(timespec="seconds"), **event}) + "\n")
    except OSError:
        pass


def item_record(kind: str, name: str, path: Path, source: str, enabled: bool, rel_base: Path | None) -> dict:
    meta = frontmatter_of(path)
    rel = path.as_posix()
    if rel_base is not None:
        try:
            rel = path.relative_to(rel_base).as_posix()
        except ValueError:
            pass
    return {"name": name, "kind": kind, "source": source, "path": rel, "enabled": enabled,
            "kit": name in (KIT_AGENT_NAMES if kind == "agent" else KIT_SKILL_NAMES),
            "description": str(meta.get("description") or "").strip()[:200],
            "toggle": kind == "skill" and source == "project"}


def scan_kind(kind: str, folder: Path, source: str, enabled: bool, rel_base: Path | None) -> list:
    out: list = []
    if not folder.is_dir():
        return out
    if kind == "skill":
        for sk in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            f = sk / "SKILL.md"
            if sk.is_dir() and not sk.name.startswith(".") and f.is_file():
                out.append(item_record("skill", sk.name, f, source, enabled, rel_base))
    elif kind == "command":
        for f in sorted(folder.rglob("*.md")):
            parts = f.relative_to(folder).parts
            if any(p.startswith(".") for p in parts) or len(parts) > 4:
                continue
            out.append(item_record("command", f.relative_to(folder).with_suffix("").as_posix().replace("/", ":"), f, source, enabled, rel_base))
    else:
        for f in sorted(folder.glob("*.md")):
            out.append(item_record("agent", f.stem, f, source, enabled, rel_base))
    return out[:500]


def scan_claude_dir(base: Path, source: str, rel_base: Path | None = None) -> list:
    """Skills (switched on and off), commands and agents under one .claude folder."""
    return (scan_kind("skill", base / "skills", source, True, rel_base)
            + scan_kind("skill", base / "skills-off", source, False, rel_base)
            + scan_kind("command", base / "commands", source, True, rel_base)
            + scan_kind("agent", base / "agents", source, True, rel_base))


def plugin_content_roots(budget_s: float = 1.5) -> list:
    """(plugin name, folder) for every folder under ~/.claude/plugins that carries a manifest, skills, commands or agents."""
    base = home_claude() / "plugins"
    out: list = []
    if not base.is_dir():
        return out
    deadline = time.monotonic() + budget_s
    for dirpath, dirnames, _ in os.walk(base):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        if here == base:
            continue
        manifest = here / ".claude-plugin" / "plugin.json"
        if manifest.is_file() or any(d in dirnames for d in ("skills", "commands", "agents")):
            name = str(read_json_file(manifest, {}).get("name") or "") if manifest.is_file() else ""
            if not name:
                name = here.parent.name if re.match(r"^v?\d+(\.\d+)*$", here.name) else here.name
            out.append((name, here))
            dirnames[:] = []
        elif len(here.relative_to(base).parts) >= 5:
            dirnames[:] = []
        if len(out) >= 200 or time.monotonic() > deadline:
            break
    return out


def plugin_items() -> tuple:
    """Installed plugins' skills, commands, agents, and the hooks their hooks.json registers."""
    items: list = []
    hooks: list = []
    enabled_map = read_json_file(home_claude() / "settings.json", {}).get("enabledPlugins")
    if not isinstance(enabled_map, dict):
        enabled_map = {}
    for name, folder in plugin_content_roots():
        source = f"plugin:{name}"
        enabled = not any(k.split("@", 1)[0] == name and v is False for k, v in enabled_map.items() if isinstance(k, str))
        manifest = read_json_file(folder / ".claude-plugin" / "plugin.json", {})
        folders = {"skill": [folder / "skills"], "command": [folder / "commands"], "agent": [folder / "agents"]}
        for kind, key in (("skill", "skills"), ("command", "commands"), ("agent", "agents")):
            val = manifest.get(key)
            for p in ([val] if isinstance(val, str) else val if isinstance(val, list) else []):
                if isinstance(p, str) and ".." not in p:
                    folders[kind].append(folder / p)
        seen: set = set()
        for kind, fs in folders.items():
            for f in fs:
                key = f.resolve()
                if key in seen:
                    continue
                seen.add(key)
                items.extend(scan_kind(kind, f, source, enabled, None))
        hj = folder / "hooks" / "hooks.json"
        if hj.is_file():
            hooks.extend(hooks_in_settings(hj, source))
    return items, hooks


def hooks_in_settings(path: Path, source: str) -> list:
    """Hook entries of one settings.json or plugin hooks.json: event, matcher, command, source."""
    data = read_json_file(path, {})
    out: list = []
    hooks = data.get("hooks") if isinstance(data, dict) else None
    for event, groups in (hooks if isinstance(hooks, dict) else {}).items():
        if not isinstance(groups, list):
            continue
        for g in groups:
            if not isinstance(g, dict):
                continue
            for h in g.get("hooks") or []:
                if not isinstance(h, dict):
                    continue
                cmd = str(h.get("command") or h.get("prompt") or "")
                out.append({"event": str(event), "matcher": str(g.get("matcher") or ""), "type": str(h.get("type") or "command"),
                            "command": cmd[:300], "timeout": h.get("timeout"), "async": bool(h.get("async")),
                            "source": source, "kit": "kit_hook.py" in cmd})
    for mod in (data.get("modules") if isinstance(data, dict) and isinstance(data.get("modules"), list) else []):
        if isinstance(mod, str):
            out.append({"event": "module", "matcher": "", "type": "module", "command": mod[:300], "timeout": None, "async": False,
                        "source": source, "kit": False})
    return out


def registered_hooks(root: Path, plugin_hooks: list | None = None) -> list:
    out = hooks_in_settings(root / ".claude" / "settings.json", "project")
    out += hooks_in_settings(root / ".claude" / "settings.local.json", "local")
    out += hooks_in_settings(home_claude() / "settings.json", "user")
    out += plugin_hooks or []
    return out


def installed_items(root: Path) -> tuple:
    """Every skill, command and agent this project sees, with its source, plus every registered hook."""
    items = scan_claude_dir(root / ".claude", "project", root)
    items += scan_claude_dir(home_claude(), "user", None)
    p_items, p_hooks = plugin_items()
    items += p_items
    return items, registered_hooks(root, p_hooks)


def statusline_report(root: Path) -> dict:
    """Whether a statusLine command is set, and whether it is the kit's (local settings win over project, project over user)."""
    for label, p in (("local", root / ".claude" / "settings.local.json"), ("project", root / ".claude" / "settings.json"),
                     ("user", home_claude() / "settings.json")):
        sl = read_json_file(p, {}).get("statusLine")
        if isinstance(sl, dict) and sl.get("command"):
            ours = "statusline.py" in str(sl.get("command"))
            return {"wired": ours, "where": label, "command": str(sl.get("command"))[:200], "other": not ours,
                    "script": (root / ".claude" / "kit" / "statusline.py").is_file()}
    return {"wired": False, "where": "", "command": "", "other": False, "script": (root / ".claude" / "kit" / "statusline.py").is_file()}


def guards_report(root: Path, cfg: dict, hooks_registered: bool) -> dict:
    g = cfg.get("guard") or {}
    research = [str(x) for x in (cfg.get("research") or {}).get("protected_paths") or [] if str(x).strip()]
    so = cfg.get("second_opinion") or {}
    council = cfg.get("council") or {}
    verify_fast = str((cfg.get("verify") or {}).get("fast") or "").strip()
    so_cmd = str(so.get("command") or "").split()
    return {
        "hooks_registered": hooks_registered,
        "stop_gate": {"on": bool(g.get("stop_gate")), "verify_fast": verify_fast[:120], "max_attempts": int(g.get("stop_gate_max_attempts", 3) or 3),
                      "effective": bool(g.get("stop_gate")) and bool(verify_fast)},
        "research_guard": {"on": bool(research), "protected_paths": len(research),
                           "baseline": (root / ".claude" / "kit" / "research-baseline.json").is_file()},
        "second_opinion": {"on": bool(so.get("enabled")), "command": so_cmd[0] if so_cmd else ""},
        "council": {"on": bool(council.get("enabled")), "members": len(council.get("members") or [])},
        "self_rule_detection": bool(g.get("self_rule_detection", True)),
        "report_refusals": bool(g.get("report_refusals", True)),
        "bestof": {"n": (g.get("bestof") or {}).get("n", 3), "k": (g.get("bestof") or {}).get("k", 3), "rounds": (g.get("bestof") or {}).get("rounds", 1)},
        "ab_runs": (g.get("ab") or {}).get("runs", 5),
    }


def canary_report(root: Path) -> dict:
    """Probes, saved sets, and the last comparison (the latest set against the latest earlier set on a different context)."""
    out: dict = {"probes": 0, "gradeable": 0, "sets": 0, "last_set": None, "last_compare": None}
    gd = kit_module("guard", root)
    if gd is None or not hasattr(gd, "compare_sets"):
        canaries = root / ".claude" / "kit" / "canaries.md"
        if canaries.is_file():
            out["probes"] = len(re.findall(r"^### ", canaries.read_text(encoding="utf-8", errors="replace"), re.M))
        return out
    try:
        canaries = gd.load_canaries()
        out["probes"], out["gradeable"] = len(canaries), sum(1 for c in canaries if c.get("gradeable"))
        sets = gd.read_canary_sets()
    except Exception:  # noqa: BLE001
        return out
    names = [n for n in sets if sets[n].get("meta")]
    out["sets"] = len(names)
    if not names:
        return out
    after = names[-1]
    meta = sets[after]["meta"]
    out["last_set"] = {"name": after, "date": str(meta.get("ts") or "")[:19], "bare": bool(meta.get("bare")), "runs": len(sets[after]["runs"])}
    earlier = names[:-1]
    fp, bare = meta.get("fingerprint"), bool(meta.get("bare"))
    different = [n for n in earlier if sets[n]["meta"].get("fingerprint") != fp and bool(sets[n]["meta"].get("bare")) == bare]
    before = (different or earlier or [None])[-1]
    if not before:
        return out
    try:
        cmp = gd.compare_sets(before, after, sets, gd.canary_settings()["threshold"])
    except Exception:  # noqa: BLE001
        return out
    c = cmp["counts"]
    verdict = next((v for v in ("REGRESSION", "RETEST", "WORSE", "IMPROVED") if c.get(v)), "SAME")
    out["last_compare"] = {"before": before, "after": after, "date": out["last_set"]["date"], "verdict": verdict, "counts": c,
                           "context_changed_files": len(cmp.get("context_changed_files") or []), "model_changed": bool(cmp.get("model_changed")),
                           "rows": [{"canary": r["canary"], "status": r["status"]} for r in cmp.get("rows") or []][:40]}
    return out


def ledger_report(root: Path, cfg: dict) -> dict:
    lcfg = cfg.get("ledger") or {}
    out = {"on": bool(lcfg.get("enabled", True)), "branch": "", "goal": "", "pending_decisions": 0, "approved_decisions": 0,
           "dead_ends": 0, "open_questions": 0, "next": "", "updated": "", "pending": []}
    lg = kit_module("ledger", root)
    if lg is None or not out["on"]:
        return out
    try:
        led = lg.load(root)
    except Exception:  # noqa: BLE001
        return out
    decisions = [d for d in led.get("decisions") or [] if isinstance(d, dict)]
    pending = [d for d in decisions if d.get("status") == "proposed"]
    out.update({
        "branch": str(led.get("branch") or ""),
        "goal": str((led.get("goal") or {}).get("text") or "")[:200] if isinstance(led.get("goal"), dict) else "",
        "pending_decisions": len(pending),
        "approved_decisions": sum(1 for d in decisions if d.get("status") == "approved"),
        "dead_ends": len(led.get("dead_ends") or []),
        "open_questions": sum(1 for q in led.get("questions") or [] if isinstance(q, dict) and not q.get("answer")),
        "next": str((led.get("next") or {}).get("text") or "")[:200] if isinstance(led.get("next"), dict) else "",
        "updated": str(led.get("updated") or "")[:19],
        "pending": [{"id": str(d.get("id") or ""), "text": str(d.get("text") or "")[:160], "by": str(d.get("by") or "")} for d in pending[:10]],
    })
    return out


def recalled_report(root: Path, nodes: dict, session: str = "") -> dict:
    """Nodes the prompt hook put into context this session: from the session's state file, else from the signal log."""
    sid = re.sub(r"[^A-Za-z0-9_-]", "", session or "")[:36]
    ids: list = []
    if sid:
        st = read_json_file(root / ".claude" / "kit" / "state" / f"{sid}.json", {})
        ids = [str(x) for x in st.get("injected") or []]
    if not ids:
        events = read_events(root, 7)
        if not sid:
            starts = [e for e in events if e.get("event") == "session_start" and e.get("session")]
            sid = str(starts[-1]["session"]) if starts else ""
        if sid:
            seen: set = set()
            for e in events:
                if e.get("event") == "injected" and e.get("session") == sid:
                    for n in e.get("nodes") or []:
                        if n not in seen:
                            seen.add(n)
                            ids.append(str(n))
    lessons = [i for i in ids if (i in nodes and nodes[i]["type"] == "lesson") or (i not in nodes and i.startswith("lessons/"))]
    return {"session": sid, "nodes": ids[:40], "count": len(ids), "lessons": len(lessons),
            "titles": [nodes[i]["title"] if i in nodes else i for i in ids][:12]}


def upkeep_report(root: Path, cfg: dict) -> dict:
    up = cfg.get("upkeep") or {}
    mode = str(up.get("mode") or "notify")
    st = read_json_file(root / ".claude" / "kit" / "state" / "upkeep" / "state.json", {})
    last = st.get("last") or {}
    latest = str((last.get("kit") or {}).get("latest") or "")
    behind = bool(latest) and _version_key(latest) > _version_key(KIT_VERSION)
    tools = []
    for t in last.get("tools") or []:
        if not isinstance(t, dict):
            continue
        kinds = [str(f[0]) for f in t.get("flags") or [] if isinstance(f, (list, tuple)) and f]
        level = ("ACT" if set(kinds) & UPKEEP_ACT else "REVIEW" if "stale" in kinds else "UPDATE" if set(kinds) & {"update", "release"}
                 else "ERROR" if "error" in kinds else "ok")
        tools.append({"name": str(t.get("name") or ""), "level": level, "flags": kinds})
    env_off = os.environ.get("CLAUDE_KIT_UPKEEP", "").lower() in ("off", "0", "false", "no")
    return {"mode": mode, "interval_days": up.get("interval_days", 7), "last_check": str(st.get("checked_at") or "")[:19] or "never",
            "kit_installed": KIT_VERSION, "latest": latest, "update_available": behind,
            "major": behind and _version_key(latest)[:1] != _version_key(KIT_VERSION)[:1],
            "open_flags": sum(1 for t in tools if t["level"] in ("ACT", "REVIEW")),
            "updates": sum(1 for t in tools if t["level"] == "UPDATE"), "tools": tools, "background": mode != "off" and not env_off}


def skill_scan_report(root: Path) -> dict:
    """The last skill scan: what the session hook reported and has not been acknowledged, plus the last full `skills scan` report."""
    state_dir = root / ".claude" / "kit" / "state" / "kit"
    st = read_json_file(state_dir / "skills.json", {})
    ack = st.get("ack") if isinstance(st.get("ack"), dict) else {}
    reported = st.get("reported") if isinstance(st.get("reported"), dict) else {}
    rep = read_json_file(state_dir / "skills-report.json", {})
    items = [i for i in rep.get("items") or [] if isinstance(i, dict) and ack.get(i.get("file")) != i.get("digest")]
    open_act = {f for f, d in reported.items() if ack.get(f) != d} | {i["file"] for i in items if i.get("level") == "ACT"}
    last = ""
    for p in (state_dir / "skills.json", state_dir / "skills-report.json"):
        try:
            last = max(last, dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"))
        except OSError:
            pass
    return {"last": last, "scanned_files": rep.get("files", 0), "flagged": len(open_act), "act": len(open_act),
            "review": sum(1 for i in items if i.get("level") == "REVIEW"), "acked": len(ack), "files": sorted(open_act)[:20],
            "items": [{"file": i.get("file", ""), "name": i.get("name", ""), "source": i.get("source", ""), "level": i.get("level", ""),
                       "findings": len(i.get("findings") or [])} for i in items[:40]]}


def layers_report(root: Path, cfg: dict, rep: dict) -> list:
    """The five layers as the README names them, each item with its on/off state and a one-line status."""
    g, c, led, up, sc, sl, kn, rc = (rep["guards"], rep["canary"], rep["ledger"], rep["upkeep"], rep["skill_scan"], rep["statusline"],
                                     rep["knowledge"], rep["recalled"])
    au = rep["author"]
    skills = rep["skills"]

    def has(kind: str, name: str) -> bool:
        return any(s["kind"] == kind and s["name"] == name and s["enabled"] for s in skills)

    def item(name: str, on, state: str = "", toggle: str = "") -> dict:
        d = {"name": name, "on": on, "state": state}
        if toggle:
            d["toggle"] = toggle
        return d

    kit_py = root / ".claude" / "kit"
    lc = c.get("last_compare")
    canary_state = f"{c['probes']} probes" + (f", {c['gradeable']} with graders" if c["probes"] else "")
    canary_state += f", last compare {lc['verdict']} ({lc['date'][:10]})" if lc else (", run but not compared yet" if c.get("last_set") else ", no runs yet")
    retrieval = cfg.get("retrieval") or {}
    memory = [
        item("knowledge graph", kn["nodes"] > 0, f"{kn['active']} active of {kn['nodes']} nodes" + (f", {kn['stale']} stale" if kn["stale"] else "")
             + (f", {kn['proposals']} proposals pending" if kn["proposals"] else "")),
        item("recall on each prompt", bool(retrieval.get("enabled", True)), f"{rc['count']} nodes recalled this session, {rc['lessons']} lessons"),
        item("task ledger", led["on"], (f"branch {led['branch'] or '?'}: {led['pending_decisions']} pending, {led['approved_decisions']} approved decisions"
                                        + (f", next: {led['next'][:60]}" if led["next"] else "")) if led["on"] else "off in config"),
        item("/kit-init", has("skill", "kit-init"), "adapted to this repo" if cfg.get("initialized") else "not run yet"),
        item("/decide, /handoff, /recall", all(has("skill", s) for s in ("decide", "handoff", "recall")), ""),
    ]
    loops = [
        item("/learn and /reflect", has("skill", "learn") and has("skill", "reflect"), f"reflect nudge after {cfg.get('reflect_nudge_threshold', 3)} friction points"),
        item("/curate", has("skill", "curate"), f"last run {cfg.get('last_curate') or 'never'}, due every {cfg.get('curate_every_days', 7)} days"),
        item("canary gate", c["probes"] > 0, canary_state),
        item("/loop-contract and /audit", has("skill", "loop-contract") and has("skill", "audit"), ""),
        item("constitution", (root / ".claude" / "constitution.md").is_file(), "edits ask first"),
    ]
    guards = [
        item("hooks", g["hooks_registered"], f"{sum(1 for h in rep['hooks'] if h['kit'])} kit hook entries in settings"),
        item("stop gate", g["stop_gate"]["on"], ("verify.fast: " + (g["stop_gate"]["verify_fast"] or "not set, so the gate does nothing")) if g["stop_gate"]["on"]
             else "off (guard.stop_gate in config)"),
        item("research guard", g["research_guard"]["on"], (f"{g['research_guard']['protected_paths']} protected paths, baseline "
                                                           + ("present" if g["research_guard"]["baseline"] else "missing")) if g["research_guard"]["on"]
             else "off (research.protected_paths empty)"),
        item("self-rule detection", g["self_rule_detection"], "rules Claude sets for itself become proposed decisions"),
        item("refusal and model-switch reports", g["report_refusals"], "read from the transcript at Stop"),
        item("skill scan", (kit_py / "guard.py").is_file(), f"{sc['flagged']} file(s) to act on" if sc["flagged"] else ("nothing open" + (f", last {sc['last'][:10]}" if sc["last"] else ""))),
        item("guard.py diff and transcript", (kit_py / "guard.py").is_file(), "run by the verifier before every verdict"),
        item("verifier agent", has("agent", "verifier"), ""),
        item("author mode", au["on"], au["state"], toggle="author"),
    ]
    judged = [
        item("/best-of", has("skill", "best-of"), f"n={g['bestof']['n']}, k={g['bestof']['k']}, rounds={g['bestof']['rounds']}"),
        item("framing test (/experiment ab)", has("skill", "experiment"), f"{g['ab_runs']} runs per arm"),
        item("second opinion", g["second_opinion"]["on"], (f"command {g['second_opinion']['command'] or '(none)'}" if g["second_opinion"]["on"]
                                                           else "off; sends the diff to another provider when on")),
        item("council", g["council"]["on"], f"{g['council']['members']} members" if g["council"]["on"] else "off"),
        item("/design-loop", has("skill", "design-loop") and has("agent", "design-judge"), ""),
    ]
    upkeep = [
        item("update check", up["background"], f"mode {up['mode']}, last check {up['last_check']}"),
        item("kit version", not up["update_available"], KIT_VERSION + (f", {up['latest']} available" if up["update_available"] else ", current")),
        item("watched tools", up["open_flags"] == 0, f"{len(up['tools'])} watched, {up['open_flags']} flagged, {up['updates']} with new releases"),
        item("new-model notice", g["report_refusals"], "a model new to the project triggers the bare-versus-context comparison"),
        item("status line", sl["wired"], f"wired in {sl['where']} settings" if sl["wired"]
             else ("another statusLine is set; `statusline.py install --replace` swaps it" if sl["other"] else "not wired: `python .claude/kit/statusline.py install`")),
    ]
    out = []
    for key, title, items in (("memory", "Memory", memory), ("loops", "Loops", loops), ("guards", "Guards", guards),
                              ("judged", "Judged compute", judged), ("upkeep", "Upkeep", upkeep)):
        on = sum(1 for i in items if i["on"])
        out.append({"key": key, "title": title, "on": on, "of": len(items), "items": items})
    return out


def hud_sections(root: Path, cfg: dict, report: dict, nodes: dict, session: str = "") -> dict:
    """Everything the status line and the HUD pane show, added to the doctor report."""
    items, hooks = installed_items(root)
    report["skills"], report["hooks"] = items, hooks
    report["guards"] = guards_report(root, cfg, bool(report.get("hooks_registered")))
    report["canary"] = canary_report(root)
    report["ledger"] = ledger_report(root, cfg)
    report["recalled"] = recalled_report(root, nodes, session)
    report["upkeep"] = upkeep_report(root, cfg)
    report["skill_scan"] = skill_scan_report(root)
    report["statusline"] = statusline_report(root)
    report["keys"] = keys_report()
    report["author"] = author_report(root)
    report["kit"] = {"version": KIT_VERSION, "latest": report["upkeep"]["latest"], "update_available": report["upkeep"]["update_available"],
                     "initialized": bool(cfg.get("initialized")), "project": (cfg.get("project") or {}).get("name") or root.name}
    report["knowledge"] = {"nodes": len(nodes), "active": sum(1 for n in nodes.values() if n["status"] == "active"),
                           "stale": len(stale_report(root, nodes)),
                           "proposals": sum(1 for n in nodes.values() if n["type"] == "proposal" and n["status"] == "proposed")}
    report["layers"] = layers_report(root, cfg, report)
    report["generated"] = dt.datetime.now().isoformat(timespec="seconds")
    counts = Counter(i["source"].split(":")[0] for i in items if i["kind"] == "skill")
    off = sum(1 for i in items if i["kind"] == "skill" and not i["enabled"] and i["source"] == "project")
    report["checks"].append(f"skills: {counts.get('project', 0)} project, {counts.get('plugin', 0)} plugin, {counts.get('user', 0)} user"
                            + (f", {off} switched off" if off else "") + f"; {len(hooks)} hook entries registered")
    sl = report["statusline"]
    if sl["wired"]:
        report["checks"].append(f"status line: wired in {sl['where']} settings")
    elif sl["script"]:
        report["warnings"].append("status line not wired: `python .claude/kit/statusline.py install` adds it to .claude/settings.json"
                                  + (" (replacing the statusLine set there)" if sl["other"] else "") + "; offer it, and run it only on the user's yes")
    au = report["author"]
    report["checks"].append(f"author mode: on, {au['state']}" if au["on"]
                            else "author mode: off; `python .claude/kit/kg.py author on` keeps Claude Code's trailer out of commits and PRs on this "
                                 "machine (user settings); offer it once, run it only on the user's yes")
    return report


# ---------------------------------------------------------------------------- skills


def kit_template_dir(root: Path) -> Path | None:
    """The kit's template folder: from kit_home in config, or from kg.py's own place inside a kit checkout."""
    cands = []
    home = str(load_config(root).get("kit_home") or "")
    if home:
        cands.append(Path(home) / "template")
    here = Path(__file__).resolve()
    if len(here.parents) > 2 and here.parents[2].name == "template":
        cands.append(here.parents[2])
    for c in cands:
        if (c / ".claude" / "skills").is_dir():
            return c.resolve()
    return None


def resolve_source(root: Path, source: str) -> Path:
    """A folder to import from: a path, a sibling project's name, or `kit` for the kit template."""
    if source.strip().lower() in ("kit", "template"):
        t = kit_template_dir(root)
        if t is None:
            raise SystemExit("the kit template was not found; set kit_home in .claude/kit/config.json or give a folder")
        return t
    p = Path(source).expanduser()
    if p.is_dir():
        return p.resolve()
    sib = root.parent / source
    if sib.is_dir():
        return sib.resolve()
    raise SystemExit(f"{source} is not a folder; give a path, a sibling project's name, or `kit` for the kit template")


def find_item(folder: Path, name: str, kind: str = "") -> tuple | None:
    base = folder / ".claude"
    for k in ([kind] if kind else ["skill", "command", "agent"]):
        if k == "skill":
            for sub in ("skills", "skills-off"):
                if (base / sub / name / "SKILL.md").is_file():
                    return "skill", base / sub / name
        elif k == "command":
            f = base / "commands" / (name.replace(":", "/") + ".md")
            if f.is_file():
                return "command", f
        elif k == "agent" and (base / "agents" / (name + ".md")).is_file():
            return "agent", base / "agents" / (name + ".md")
    return None


def available_items(root: Path, folder: Path) -> dict:
    """What one folder offers for import, with a note on which names the current project already has."""
    label = "kit template" if kit_template_dir(root) == folder.resolve() else folder.name
    here = {(i["kind"], i["name"]) for i in scan_claude_dir(root / ".claude", "project", root)}
    items = scan_claude_dir(folder / ".claude", label, folder)
    for i in items:
        i["installed"] = (i["kind"], i["name"]) in here
        i["toggle"] = False
    return {"folder": str(folder), "label": label, "kit": (folder / ".claude" / "kit" / "kg.py").is_file(), "items": items,
            "same_project": folder.resolve() == root.resolve()}


def browse_folders(root: Path, folder: Path) -> dict:
    """Folders inside `folder` (default: the project's parent) and how many skills, commands and agents each offers."""
    entries = []
    try:
        children = sorted((p for p in folder.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    except OSError as exc:
        raise SystemExit(f"cannot list {folder}: {exc}")
    for p in children[:400]:
        if p.name.startswith(".") or p.name in SKIP_DIRS:
            continue
        base = p / ".claude"

        def count(sub: str, pattern: str) -> int:
            d = base / sub
            try:
                return sum(1 for _ in d.glob(pattern)) if d.is_dir() else 0
            except OSError:
                return 0

        entries.append({"name": p.name, "path": str(p), "kit": (base / "kit" / "kg.py").is_file(), "claude": base.is_dir(),
                        "skills": count("skills", "*/SKILL.md") + count("skills-off", "*/SKILL.md"), "commands": count("commands", "**/*.md"),
                        "agents": count("agents", "*.md"), "current": p.resolve() == root.resolve()})
    template = kit_template_dir(root)
    return {"folder": str(folder), "parent": str(folder.parent) if folder.parent != folder else "", "entries": entries,
            "template": str(template) if template else ""}


def read_skill_bytes(path: Path) -> tuple:
    """Head and tail of a file for scanning and digesting, matching guard.scan_skills so the ack key agrees with the scan."""
    import hashlib  # noqa: PLC0415

    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > 2_000_000:
            raw = fh.read(262_144)
            fh.seek(max(0, size - 262_144))
            raw += b"\n" + fh.read()
        else:
            raw = fh.read()
    return raw, size, hashlib.sha256(raw).hexdigest()[:16]


def scan_tree(gd, base: Path) -> tuple:
    """Scan every scannable file under base (a staging copy), dropping symlinks and dependency folders, with no file cap.
    Returns (items, digests) where digests maps each file to the head-and-tail digest guard.py would record."""
    files = [base] if base.is_file() else [
        p for p in sorted(base.rglob("*"))
        if p.is_file() and not p.is_symlink() and gd.SKILL_FILE_RE.search(p.as_posix())
        and not any(part in gd.SKIP_DIRS or part.startswith(".") for part in p.relative_to(base).parts[:-1])]
    items, digests = [], {}
    for p in files:
        try:
            raw, size, digest = read_skill_bytes(p)
        except OSError:
            continue
        digests[p] = digest
        findings = gd.scan_skill_text(raw.decode("utf-8-sig", errors="replace"))
        if size > 2_000_000:
            findings.append({"rule": "oversized", "level": "REVIEW", "line": 0, "detail": f"{size // 1_000_000} MB file; only the ends were scanned", "text": ""})
        if findings:
            label = base.name if base.is_file() else p.relative_to(base).as_posix()
            items.append({"file": label, "level": "ACT" if any(f["level"] == "ACT" for f in findings) else "REVIEW", "findings": findings[:12]})
    return items, digests


def render_item_findings(items: list) -> str:
    lines = []
    for it in items:
        lines.append(f"  {it['level']:<6} {it['file']}")
        for f in it["findings"][:8]:
            lines.append(f"         line {f['line']}: {f['rule']}, {f['detail']}" + (f"\n           | {f['text']}" if f.get("text") else ""))
    return "\n".join(lines)


def ack_files(gd, digests: dict) -> int:
    """Record exactly the files the scan read, at the digest it computed, so `guard.py skills` does not report them again."""
    st = gd.load_skills_state()
    ack = st.setdefault("ack", {})
    for p, digest in digests.items():
        ack[gd.skill_rel(p)] = digest
    gd.save_skills_state(st)
    return len(digests)


def import_item(root: Path, source: str, name: str, kind: str = "", force: bool = False) -> dict:
    """Copy a skill, command or agent from another project or the kit template, after guard.py's skill scan."""
    folder = resolve_source(root, source)
    found = find_item(folder, name, kind)
    if not found:
        raise SystemExit(f"no {kind or 'skill, command or agent'} named '{name}' in {folder}")
    k, src = found
    dest = root / ".claude" / ITEM_DIRS[k] / (name if k == "skill" else name.replace(":", "/") + ".md")
    if src.resolve() == dest.resolve():
        raise SystemExit(f"{name} already lives in this project")
    off = root / ".claude" / "skills-off" / name
    if dest.exists() or (k == "skill" and off.exists()):
        raise SystemExit(f"{dest.relative_to(root).as_posix() if dest.exists() else off.relative_to(root).as_posix()} already exists; remove it first")
    gd = kit_module("guard", root)
    scanned = gd is not None and hasattr(gd, "scan_skill_text") and hasattr(gd, "load_skills_state")
    if not scanned and not force:
        raise SystemExit(f"skill scan unavailable (guard.py failed to import: {KIT_IMPORT_ERRORS.get('guard', 'missing or older than kg.py')}); "
                         "reinstall the kit (python install.py .) or pass --force to import without a scan")
    # Copy into a staging folder first, scan exactly what was copied (symlinks dropped), then keep or discard it as one step.
    def drop_symlinks(directory: str, names: list) -> list:
        skip = {"__pycache__", ".git", "node_modules"}
        return [n for n in names if n in skip or os.path.islink(os.path.join(directory, n))]

    stage = dest.with_name(dest.name + ".importing")
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, stage, ignore=drop_symlinks)
    else:
        shutil.copy2(src, stage)
    try:
        findings, digests = scan_tree(gd, stage) if scanned else ([], {})
        act = [i for i in findings if i["level"] == "ACT"]
        result = {"kind": k, "name": name, "source": str(folder), "destination": dest.relative_to(root).as_posix(), "findings": findings,
                  "scanned": scanned, "refused": bool(act) and not force, "forced": (bool(act) or not scanned) and force, "acked": 0}
        if result["refused"]:
            shutil.rmtree(stage, ignore_errors=True)
            return result
        dest.parent.mkdir(parents=True, exist_ok=True)
        stage.rename(dest)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    if scanned:
        rebased = {dest if src.is_file() else dest / p.relative_to(stage): dg for p, dg in digests.items()}
        result["acked"] = ack_files(gd, rebased)
    note_event(root, {"event": "skill_import", "category": "config", "kind": k, "name": name, "source": str(folder),
                      "findings": len(findings), "forced": result["forced"], "scanned": scanned})
    return result


def toggle_skill(root: Path, name: str, on: bool) -> dict:
    """Move a project skill between .claude/skills/ and .claude/skills-off/; Claude Code has no per-skill switch of its own."""
    src = root / ".claude" / ("skills-off" if on else "skills") / name
    dst = root / ".claude" / ("skills" if on else "skills-off") / name
    if not (src / "SKILL.md").is_file():
        if (dst / "SKILL.md").is_file():
            return {"name": name, "enabled": on, "changed": False, "path": dst.relative_to(root).as_posix()}
        hint = " (plugin skills are switched with /plugin, user skills live in ~/.claude/skills)"
        raise SystemExit(f"no project skill named '{name}'{hint}")
    if dst.exists():
        raise SystemExit(f"{dst.relative_to(root).as_posix()} already exists; remove one of the two copies first")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    note_event(root, {"event": "skill_toggle", "category": "config", "name": name, "enabled": on})
    return {"name": name, "enabled": on, "changed": True, "path": dst.relative_to(root).as_posix()}


def run_skill_scan(root: Path) -> dict:
    """guard.py's full skill scan for this root, saved for the HUD."""
    gd = kit_module("guard", root)
    if gd is None or not hasattr(gd, "scan_skills"):
        raise SystemExit("guard.py was not found next to kg.py")
    report = gd.scan_skills()
    st = gd.load_skills_state()
    st["fingerprint"] = gd.skills_fingerprint()
    gd.save_skills_state(st)
    path = root / ".claude" / "kit" / "state" / "kit" / "skills-report.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**report, "scanned_at": dt.datetime.now().isoformat(timespec="seconds")}, indent=1), encoding="utf-8")
    except OSError:
        pass
    return report


def render_items(items: list) -> str:
    lines = []
    for kind in ("skill", "command", "agent"):
        rows = [i for i in items if i["kind"] == kind]
        if not rows:
            continue
        lines.append(f"{kind}s ({len(rows)})")
        width = min(max(len(i["name"]) for i in rows), 32)
        for i in rows:
            state = "on " if i["enabled"] else "off"
            flag = " [kit]" if i["kit"] else ""
            extra = "  /plugin to switch" if i["source"].startswith("plugin") else ("  installed here" if i.get("installed") else "")
            lines.append(f"  {state}  {i['name']:<{width}}  {i['source']}{flag}{extra}")
    return "\n".join(lines) if lines else "nothing installed"


# ------------------------------------------------------------------------------ keys

# Environment variables the kit's tools and the optional providers around it read. Values are never read back,
# printed or stored by the kit: the check says only whether a name is set, and `keys set` writes the user's own
# environment (the user scope of the Windows registry), never a file in the project.
KEY_CATALOG = [
    ("ELEVENLABS_API_KEY", "ElevenLabs narrator for the explainer video (video/build_video.py)"),
    ("GITHUB_TOKEN", "upkeep.py: a higher GitHub API rate limit for the update and watchlist checks (GH_TOKEN works too)"),
    ("OPENAI_API_KEY", "Codex CLI, when it is the second-opinion or council command"),
    ("GEMINI_API_KEY", "Gemini CLI, when it is the second-opinion or council command"),
]
KEY_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
# System variables the kit never sets or removes: overwriting one of these in the user scope breaks the account.
PROTECTED_KEYS = {"path", "pathext", "temp", "tmp", "psmodulepath", "onedrive", "userprofile", "home", "comspec", "windir", "systemroot"}


def key_status(name: str, purpose: str = "") -> dict:
    """Whether one variable is set in the user's environment (Windows registry, user scope) or in this process; never its value."""
    user = None
    if os.name == "nt":
        user = False
        try:
            import winreg  # noqa: PLC0415

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
                user = bool(str(value).strip())
        except OSError:
            user = False
    process = bool((os.environ.get(name) or "").strip())
    return {"name": name, "purpose": purpose, "set": bool(user or process), "user": user, "process": process,
            "where": "user" if user else ("process" if process else "")}


def keys_report(names: list | None = None) -> list:
    catalog = dict(KEY_CATALOG)
    wanted = list(catalog) + [n for n in (names or []) if n not in catalog]
    return [key_status(n, catalog.get(n, "")) for n in wanted if KEY_NAME_RE.match(n)]


def set_key(name: str, value: str) -> str:
    """Store (or with an empty value remove) a user-scope environment variable. The value travels on stdin, never on a command line."""
    if not KEY_NAME_RE.match(name):
        raise SystemExit(f"{name!r} is not an environment variable name (letters, digits and underscores)")
    if name.lower() in PROTECTED_KEYS:
        raise SystemExit(f"{name} is a system variable, not a key; the kit never sets or removes it (change it in the Windows environment settings)")
    if os.name != "nt":
        raise SystemExit(f"user-scope environment variables are stored through the Windows registry; on this system add "
                         f"`export {name}=...` to your shell profile yourself (the kit writes no file for it)")
    # The value crosses to PowerShell as base64 of its UTF-8 bytes: a redirected stdin is otherwise decoded with the
    # console's OEM code page, which corrupts every non-ASCII character.
    import base64  # noqa: PLC0415

    payload = base64.b64encode(value.encode("utf-8")).decode("ascii")
    script = ("$v = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())); "
              "$v = $v -replace '[\\r\\n]+$', ''; "
              f"if ($v.Length -eq 0) {{ [Environment]::SetEnvironmentVariable('{name}', $null, 'User'); 'removed' }} "
              f"else {{ [Environment]::SetEnvironmentVariable('{name}', $v, 'User'); 'stored' }}")
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], input=payload, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"could not run PowerShell to store {name}: {exc}")
    if res.returncode != 0:
        raise SystemExit(f"storing {name} failed: {(res.stderr or res.stdout).strip()[:300]}")
    return res.stdout.strip() or "stored"


def keys_cli(root: Path, args) -> int:
    if args.action in ("set", "unset"):
        value = "" if args.action == "unset" else sys.stdin.buffer.read().decode("utf-8", "replace")
        if args.action == "set" and not value.strip():
            print(f"nothing to store: pipe the value of {args.name} on stdin (it is never read from a command line)")
            return 2
        outcome = set_key(args.name, value if args.action == "set" else "")
        note_event(root, {"event": "key_" + ("set" if outcome == "stored" else "unset"), "category": "config", "name": args.name})
        status = key_status(args.name)
        if args.json:
            print(json.dumps({"name": args.name, "outcome": outcome, **{k: status[k] for k in ("set", "user", "process", "where")}}))
        else:
            print(f"{args.name} {outcome} in your user environment"
                  + ("; programs started from now on see it, a running Claude Code after a restart" if outcome == "stored" else ""))
        return 0
    rows = keys_report(args.names)
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    for r in rows:
        state = "set (user environment)" if r["user"] else ("set in this process only" if r["process"] else "not set")
        print(f"  {r['name']:<22} {state:<26} {r['purpose']}")
    return 0


# --------------------------------------------------------------------- author mode

ATTRIBUTION_OFF = {"commit": "", "pr": "", "sessionUrl": False}
SETTINGS_SCOPES = ("local", "project", "user")


def settings_file(root: Path, scope: str) -> Path:
    if scope == "user":
        return home_claude() / "settings.json"
    return root / ".claude" / ("settings.local.json" if scope == "local" else "settings.json")


def attribution_in(data: dict) -> dict:
    """What one settings file says about Claude Code's attribution: per field True (hidden), False (shown) or None (unset)."""
    out = {"commit": None, "pr": None, "session_url": None, "custom": False}
    att = data.get("attribution")
    if att is False:
        out.update(commit=True, pr=True, session_url=True)
    elif isinstance(att, dict):
        for field in ("commit", "pr"):
            if isinstance(att.get(field), str):
                out[field] = att[field].strip() == ""
                out["custom"] = out["custom"] or not out[field]
        if isinstance(att.get("sessionUrl"), bool):
            out["session_url"] = not att["sessionUrl"]
    if isinstance(data.get("includeCoAuthoredBy"), bool):
        for field in ("commit", "pr"):
            if out[field] is None:
                out[field] = not data["includeCoAuthoredBy"]
    return out


def author_report(root: Path) -> dict:
    """Claude Code's attribution as the settings files that apply here decide it (local over project, project over user).

    Author mode is on when both the commit trailer and the PR line are hidden; the session link is reported beside them."""
    files: dict = {}
    effective = {"commit": None, "pr": None, "session_url": None}
    where = {"commit": "", "pr": "", "session_url": ""}
    custom = False
    for scope in SETTINGS_SCOPES:
        path = settings_file(root, scope)
        data = read_json_file(path, None) if path.is_file() else None
        if not isinstance(data, dict):
            files[scope] = None
            continue
        seen = attribution_in(data)
        files[scope] = {k: seen[k] for k in ("commit", "pr", "session_url")}
        custom = custom or seen["custom"]
        for field in effective:
            if effective[field] is None and seen[field] is not None:
                effective[field], where[field] = seen[field], scope
    commit_off, pr_off, link_off = bool(effective["commit"]), bool(effective["pr"]), bool(effective["session_url"])
    on = commit_off and pr_off
    decided = where["commit"] or where["pr"]
    if on:
        state = f"no Claude trailer in commits or PRs ({decided} settings)" + ("" if link_off else "; the session link is still on")
    elif commit_off or pr_off:
        state = (f"commit trailer {'off' if commit_off else 'on'}, PR line {'off' if pr_off else 'on'} ({decided} settings); "
                 "`kg.py author on` hides both")
    else:
        state = "Claude Code adds its trailer to commits and its line to PRs; `python .claude/kit/kg.py author on` turns that off for this machine"
    return {"on": on, "commit_off": commit_off, "pr_off": pr_off, "session_url_off": link_off, "where": decided, "custom": custom,
            "files": files, "state": state}


def backup_settings(root: Path, path: Path, scope: str) -> Path:
    """A copy of a settings file before the kit rewrites it: project files under .claude/kit/backup/ (gitignored), the user file in ~/.claude/backups/."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if scope == "user":
        backup = path.parent / "backups" / f"{path.name}.{stamp}.bak"
    else:
        backup = root / ".claude" / "kit" / "backup" / stamp / ".claude" / path.name
    base, n = backup, 1
    while backup.exists():
        n += 1
        backup = base.with_name(f"{base.name}.{n}")
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    return backup


def set_author_mode(root: Path, on: bool, scope: str = "user") -> dict:
    """Write (on) or take out (off) the attribution-off shape in one settings file, every other key kept, a backup taken first."""
    if scope not in SETTINGS_SCOPES:
        raise SystemExit(f"scope must be one of {', '.join(SETTINGS_SCOPES)}")
    path = settings_file(root, scope)
    data: dict = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SystemExit(f"{path} is not valid JSON ({exc}); fix it by hand before the kit writes it")
        if not isinstance(data, dict):
            raise SystemExit(f"{path} does not hold a JSON object")
    before = json.dumps(data, sort_keys=True)
    kept_custom = False
    if on:
        data["attribution"] = dict(ATTRIBUTION_OFF)
        data.pop("includeCoAuthoredBy", None)
    else:
        att = data.get("attribution")
        if att is False or (isinstance(att, dict) and all(v in ("", False) for v in att.values())):
            del data["attribution"]
        elif att is not None:
            kept_custom = True
        if data.get("includeCoAuthoredBy") is False:
            del data["includeCoAuthoredBy"]
    changed = json.dumps(data, sort_keys=True) != before
    backup = None
    if changed:
        if path.is_file():
            backup = backup_settings(root, path, scope)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")  # write then rename, so a crash never leaves Claude Code's live settings half-written
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    note_event(root, {"event": "author_mode", "category": "config", "on": on, "scope": scope, "changed": changed})
    return {"on": on, "scope": scope, "file": str(path), "changed": changed, "kept_custom": kept_custom,
            "backup": str(backup) if backup else "", "status": author_report(root)}


def author_cli(root: Path, args) -> int:
    if args.action == "status":
        rep = author_report(root)
        if args.json:
            print(json.dumps(rep, indent=1))
            return 0
        print(f"author mode {'on' if rep['on'] else 'off'}: {rep['state']}")
        for scope in SETTINGS_SCOPES:
            seen = rep["files"].get(scope)
            print(f"  {scope:<8} " + ("no settings file" if seen is None else ", ".join(
                f"{k} {'hidden' if v else 'shown'}" if v is not None else f"{k} unset" for k, v in seen.items())))
        return 0
    res = set_author_mode(root, args.action == "on", args.scope)
    if args.json:
        print(json.dumps(res, indent=1))
        return 0
    if res["changed"]:
        print(f"author mode {args.action} in {args.scope} settings ({res['file']})" + (f"; the previous file is at {res['backup']}" if res["backup"] else ""))
    else:
        print(f"author mode already {args.action} in {args.scope} settings; nothing written")
    if res["kept_custom"]:
        print("  custom attribution text in that file was kept; edit it by hand if it should go")
    if res["status"]["on"] != (args.action == "on"):
        print(f"  another settings file still decides: {res['status']['state']}")
    return 0


# ------------------------------------------------------------------------ scaffold

BODIES = {
    "lesson": "## What happened\n\n\n## Root cause\n\n\n## Prevention\n\n\n## Evidence\n\n",
    "decision": "## Context\n\n\n## Decision\n\n\n## Alternatives rejected\n\n\n## Consequences\n\n",
    "architecture": "## Responsibility\n\n\n## Boundaries\n\n\n## Key paths\n\n\n## Gotchas\n\n",
    "solution": "## Problem\n\n\n## Solution\n\n\n## Why it works\n\n\n## Edge cases\n\n",
    "concept": "## Definition\n\n\n## Where it appears\n\n",
    "procedure": "## When to use\n\n\n## Steps\n\n\n## Verification\n\n",
    "proposal": "## Change\n\n\n## Evidence\n\n\n## Diagnosis\n\n\n## Constitution check\n\n\n## Decision\n\n",
}


def scaffold(root: Path, ntype: str, slug: str, title: str, description: str, rule: str, source: str, status: str,
             kind: str = "") -> Path:
    if ntype not in TYPE_DIRS:
        raise SystemExit(f"unknown type '{ntype}'; use one of {sorted(TYPE_DIRS)}")
    slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")
    folder = root / "knowledge" / TYPE_DIRS[ntype]
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{today()}-{slug}" if ntype == "proposal" else slug
    path = folder / f"{name}.md"
    if path.exists():
        raise SystemExit(f"{path.relative_to(root)} already exists; update it instead")
    review_days = load_config(root).get("review_days", {}).get(ntype, DEFAULT_REVIEW_DAYS[ntype])
    review = today() + dt.timedelta(days=int(review_days))
    fm = [
        "---",
        f"type: {ntype}",
        f"title: {yq(title or slug.replace('-', ' '))}",
        f"description: {yq(description)}",
        "tags: []",
        f"status: {status or ('proposed' if ntype == 'proposal' else 'active')}",
        "confidence: medium",
        f"source: {yq(source)}",
        f"created: {today()}",
        f"updated: {today()}",
        f"review_by: {review}",
    ]
    if ntype == "lesson":
        if kind and kind not in LESSON_KINDS:
            raise SystemExit(f"unknown kind '{kind}'; use one of {sorted(LESSON_KINDS)}")
        fm += [f"rule: {yq(rule)}", f"kind: {kind or 'fact'}", "trigger: []", "severity: medium", "paths: []"]
    elif ntype in ("architecture", "procedure"):
        fm += ["paths: []"]
    elif ntype == "proposal":
        fm += ["target: \"\"", "control: knowledge", "scope: project", "times_proposed: 1", "evidence: []"]
    fm += ["relations:", "  depends_on: []", "  related: []", "---", ""]
    path.write_text("\n".join(fm) + "\n" + BODIES[ntype], encoding="utf-8")
    return path


def append_log(root: Path, message: str) -> None:
    path = root / "knowledge" / "log.md"
    header = "# Knowledge log\n\nNewest first. One line per change to the graph or to always-on instructions.\n\n"
    existing = path.read_text(encoding="utf-8") if path.exists() else header
    if not existing.startswith("# Knowledge log"):
        existing = header + existing
    head, _, rest = existing.partition("\n\n- ")
    if not rest:
        new = existing.rstrip() + f"\n\n- {today()}: {message}\n"
    else:
        new = head + f"\n\n- {today()}: {message}\n- " + rest
    path.write_text(new, encoding="utf-8")


def mermaid(nodes: dict, limit: int = 150) -> str:
    ids = {nid: f"n{i}" for i, nid in enumerate(sorted(nodes)[:limit])}
    lines = ["flowchart LR"]
    for nid, alias in ids.items():
        label = nodes[nid]["title"].replace('"', "'")
        lines.append(f'  {alias}["{label}"]:::{nodes[nid]["type"] or "untyped"}')
    for src, rel, dst in edges_of(nodes):
        if src in ids and dst in ids:
            lines.append(f"  {ids[src]} -->|{rel}| {ids[dst]}")
    lines += [
        "  classDef lesson fill:#fde2e1,stroke:#c0392b,color:#1f1f1f",
        "  classDef decision fill:#e1ecfd,stroke:#2c5aa0,color:#1f1f1f",
        "  classDef architecture fill:#e6f4ea,stroke:#2e7d32,color:#1f1f1f",
        "  classDef solution fill:#fff4d6,stroke:#b7791f,color:#1f1f1f",
        "  classDef concept fill:#f3e8fd,stroke:#7b3fb5,color:#1f1f1f",
        "  classDef procedure fill:#e0f4f4,stroke:#1f7a7a,color:#1f1f1f",
        "  classDef proposal fill:#eeeeee,stroke:#777777,stroke-dasharray:4 3,color:#1f1f1f",
    ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- cli


def skills_cli(root: Path, args) -> int:
    if args.action == "list":
        items, hooks = installed_items(root)
        if args.json:
            print(json.dumps({"items": items, "hooks": hooks}, indent=1))
        else:
            print(render_items(items))
            print(f"hooks ({len(hooks)})")
            for h in hooks:
                print(f"  {h['event']:<18} {h['matcher'] or '*':<40} {h['source']}  {h['command'][:70]}")
        return 0
    if args.action in ("off", "on"):
        res = toggle_skill(root, args.name, args.action == "on")
        if args.json:
            print(json.dumps(res))
        else:
            print(f"{res['name']} is {'on' if res['enabled'] else 'off'}" + ("" if res["changed"] else " already") + f" ({res['path']})"
                  + ("; a running session picks it up at its next skill reload or restart" if res["changed"] else ""))
        return 0
    if args.action == "import":
        res = import_item(root, args.source, args.name, args.kind, args.force)
        if args.json:
            print(json.dumps(res, indent=1))
        elif res["refused"]:
            print(f"not imported: {res['name']} from {res['source']} carries instructions to act on. Read the lines below in the source file; "
                  f"`--force` imports it anyway and records it as reviewed.")
            print(render_item_findings(res["findings"]))
        elif not res.get("scanned", True):
            print(f"imported {res['kind']} {res['name']} from {res['source']} to {res['destination']} without a scan: "
                  f"guard.py failed to import ({KIT_IMPORT_ERRORS.get('guard', 'missing')}); the files are not recorded as reviewed, "
                  "so the next session scan will check them.")
        else:
            print(f"imported {res['kind']} {res['name']} from {res['source']} to {res['destination']}"
                  + (f" ({res['acked']} file(s) recorded as reviewed)" if res["acked"] else ""))
            if res["findings"]:
                print("imported despite findings to act on:" if res["forced"] else "findings to review:")
                print(render_item_findings(res["findings"]))
        return 1 if res["refused"] else 0
    if args.action == "available":
        res = available_items(root, resolve_source(root, args.source))
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            print(f"{res['label']} ({res['folder']})" + (": this project" if res["same_project"] else ""))
            print(render_items(res["items"]))
        return 0
    if args.action == "browse":
        folder = Path(args.folder).expanduser().resolve() if args.folder else root.parent
        res = browse_folders(root, folder)
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            print(res["folder"] + (f"  (kit template: {res['template']})" if res["template"] else ""))
            for e in res["entries"]:
                counts = ", ".join(f"{e[k]} {k}" for k in ("skills", "commands", "agents") if e[k]) or ("no .claude folder" if not e["claude"] else "nothing to import")
                print(f"  {e['name']:<36} {counts}" + ("  [kit]" if e["kit"] else "") + ("  <- this project" if e["current"] else ""))
        return 0
    if args.action == "scan":
        report = run_skill_scan(root)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(kit_module("guard", root).render_skills(report))
        return 1 if any(i["level"] == "ACT" for i in report["items"]) else 0
    return 2


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kg.py", description="Project knowledge graph tool")
    ap.add_argument("--root", help="project root (defaults to the folder holding .claude/kit)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    v = sub.add_parser("validate")
    v.add_argument("--strict", action="store_true", help="treat warnings as failures")
    q = sub.add_parser("query")
    q.add_argument("text", nargs="+")
    q.add_argument("-k", type=int, default=5)
    q.add_argument("--type", action="append", help="limit to a node type (repeatable)")
    q.add_argument("--all", action="store_true", help="include candidate, superseded and archived nodes")
    q.add_argument("--json", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("id")
    n = sub.add_parser("new")
    n.add_argument("type", choices=sorted(TYPE_DIRS))
    n.add_argument("slug")
    n.add_argument("--title", default="")
    n.add_argument("--description", default="")
    n.add_argument("--rule", default="")
    n.add_argument("--source", default="")
    n.add_argument("--status", default="")
    n.add_argument("--kind", default="", help="lessons: fact (project knowledge no model could know) or steering (compensates for a model weakness)")
    ls = sub.add_parser("lessons", help="list active lessons with kind, severity and how often each was recalled")
    ls.add_argument("--kind", default="", choices=["", "fact", "steering"])
    ls.add_argument("--days", type=int, default=90)
    ls.add_argument("--json", action="store_true")
    sub.add_parser("stale")
    st = sub.add_parser("stats")
    st.add_argument("--json", action="store_true")
    sg = sub.add_parser("signals")
    sg.add_argument("--days", type=int, default=14)
    sg.add_argument("--json", action="store_true")
    sub.add_parser("codemap")
    sub.add_parser("mermaid")
    lg = sub.add_parser("log")
    lg.add_argument("message", nargs="+")
    dr = sub.add_parser("doctor")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--session", default="", help="Claude Code session id, for the nodes recalled in that session")
    sk = sub.add_parser("skills", help="list, switch off or on, and import skills, commands and agents")
    sks = sk.add_subparsers(dest="action", required=True)
    sks.add_parser("list").add_argument("--json", action="store_true")
    for action in ("off", "on"):
        t = sks.add_parser(action, help=f"switch a project skill {action}")
        t.add_argument("name")
        t.add_argument("--json", action="store_true")
    im = sks.add_parser("import", help="copy a skill, command or agent from a folder, a sibling project or `kit` (the template)")
    im.add_argument("source")
    im.add_argument("name")
    im.add_argument("--kind", default="", choices=["", "skill", "command", "agent"])
    im.add_argument("--force", action="store_true", help="import even when the scan finds something to act on")
    im.add_argument("--json", action="store_true")
    av = sks.add_parser("available", help="what a folder offers for import")
    av.add_argument("source")
    av.add_argument("--json", action="store_true")
    br = sks.add_parser("browse", help="folders next to this project (or inside DIR) with what each offers")
    br.add_argument("folder", nargs="?", default="")
    br.add_argument("--json", action="store_true")
    sks.add_parser("scan", help="run guard.py's skill scan and keep the report for the HUD").add_argument("--json", action="store_true")
    ky = sub.add_parser("keys", help="environment variables the kit's tools expect: set or not, never the value")
    kys = ky.add_subparsers(dest="action")
    kl = kys.add_parser("list", help="the catalog plus any NAMES given")
    kl.add_argument("names", nargs="*")
    kl.add_argument("--json", action="store_true")
    for action in ("set", "unset"):
        t = kys.add_parser(action, help=f"{action} NAME in your user environment (set reads the value from stdin)")
        t.add_argument("name")
        t.add_argument("--json", action="store_true")
    au = sub.add_parser("author", help="author mode: Claude Code's commit and PR attribution hidden (on) or back to its default (off)")
    au.add_argument("action", nargs="?", choices=["status", "on", "off"], default="status")
    au.add_argument("--scope", choices=list(SETTINGS_SCOPES), default="user",
                    help="which settings file: user (this machine, the default), project (.claude/settings.json, committed) or local")
    au.add_argument("--json", action="store_true")
    mc = sub.add_parser("mark-curated", help="record today as the last /curate run")
    mc.add_argument("--date", default="")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

    root = find_root(args.root)

    if args.cmd == "build":
        build(root)
        return 0

    if args.cmd == "validate":
        nodes, problems = load_nodes(root)
        errors, warnings = validate(root, nodes, problems)
        for e in errors:
            print(f"ERROR   {e}")
        for w in warnings:
            print(f"WARN    {w}")
        print(f"{len(nodes)} nodes, {len(errors)} errors, {len(warnings)} warnings")
        return 1 if errors or (args.strict and warnings) else 0

    if args.cmd == "query":
        nodes, _ = load_nodes(root)
        idx = Index(nodes, None if args.all else SERVED_STATUSES)
        hits = idx.search(" ".join(args.text), k=args.k, types=set(args.type) if args.type else None)
        if args.json:
            print(json.dumps([
                {"score": sc, "matched": m, "id": nd["id"], "type": nd["type"], "title": nd["title"],
                 "file": nd["file"], "description": nd["description"], "rule": nd["rule"],
                 "neighbours": neighbours(nodes, nd["id"])}
                for sc, m, nd in hits
            ], indent=1))
            return 0
        if not hits:
            print("no matching nodes")
            return 0
        for sc, m, nd in hits:
            print(f"{sc:6.2f}  [{nd['type']}] {nd['title']}  ({nd['file']})")
            line = nd["rule"] or nd["description"]
            if line:
                print(f"        {line}")
            nb = neighbours(nodes, nd["id"])
            if nb:
                print("        edges: " + ", ".join(f"{r} {t}" for r, t in nb[:6]))
        return 0

    if args.cmd == "show":
        nodes, _ = load_nodes(root)
        nid = normalize_id(args.id)
        if nid not in nodes:
            print(f"no node '{nid}'")
            return 1
        nd = nodes[nid]
        print(f"{nd['file']}  [{nd['type']}, {nd['status']}]")
        print(nd["title"])
        if nd["description"]:
            print(nd["description"])
        for r, t in neighbours(nodes, nid):
            print(f"  {r} -> {t}")
        print()
        print(nd["body"].strip())
        return 0

    if args.cmd == "new":
        path = scaffold(root, args.type, args.slug, args.title, args.description, args.rule, args.source, args.status, args.kind)
        print(path.relative_to(root).as_posix())
        return 0

    if args.cmd == "lessons":
        nodes, _ = load_nodes(root)
        injected: dict = {}
        for ev in read_events(root, args.days):
            if ev.get("event") == "injected":
                for nid in ev.get("nodes") or []:
                    injected[nid] = injected.get(nid, 0) + 1
        rows = []
        for nid, n in sorted(nodes.items()):
            if n["type"] != "lesson" or n["status"] != "active":
                continue
            kind = str(n["meta"].get("kind") or "fact")
            if args.kind and kind != args.kind:
                continue
            rows.append({"id": nid, "kind": kind, "severity": str(n["meta"].get("severity") or ""), "recalled": injected.get(nid, 0),
                         "rule": n["rule"] or n["title"]})
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            if not rows:
                print("no active lessons" + (f" of kind {args.kind}" if args.kind else ""))
            for r in rows:
                print(f"{r['id']}  [{r['kind']}, {r['severity'] or 'n/a'}, recalled {r['recalled']}x in {args.days}d]  {r['rule'][:110]}")
        return 0

    if args.cmd == "stale":
        rows = stale_report(root, load_nodes(root)[0])
        for nid, title, why in rows:
            print(f"{nid}: {why}")
        print(f"{len(rows)} stale or drifted nodes")
        return 0

    if args.cmd == "stats":
        nodes, _ = load_nodes(root)
        cfg = load_config(root)
        data = {
            "nodes": len(nodes),
            "by_type": dict(Counter(n["type"] for n in nodes.values() if n["status"] == "active")),
            "by_status": dict(Counter(n["status"] for n in nodes.values())),
            "stale": len(stale_report(root, nodes)),
            "pending_proposals": sum(1 for n in nodes.values() if n["type"] == "proposal" and n["status"] == "proposed"),
            "events_7d": len(read_events(root, 7)),
            "last_curate": cfg.get("last_curate"),
            "initialized": bool(cfg.get("initialized")),
        }
        print(json.dumps(data, indent=1) if args.json else "\n".join(f"{k}: {v}" for k, v in data.items()))
        return 0

    if args.cmd == "signals":
        nodes, _ = load_nodes(root)
        data = signals_summary(root, nodes, args.days)
        if args.json:
            print(json.dumps(data, indent=1))
            return 0
        print(f"Last {data['days']} days: {data['sessions']} sessions, events {data['events']}")
        print(f"Categories: {data['categories']}")
        print("Top failure patterns:")
        for p in data["top_failure_patterns"]:
            print(f"  {p['count']:3d}x in {p['sessions']} sessions  {p['key']}")
            if p["example"]:
                print(f"        e.g. {p['example'][:140]}")
        print("Recent corrections:")
        for c in data["recent_corrections"]:
            print(f"  {c['ts']}  {c['text'][:140]}")
        print("Lessons (injected in window / recurrences since created):")
        for row in data["lessons"]:
            flag = "  no trigger" if not row["has_trigger"] else ""
            print(f"  {row['id']}: {row['injected']} / {row['recurrences_since_created']}{flag}")
        return 0

    if args.cmd == "codemap":
        codemap(root)
        print(".claude/kit/code-map.yaml written")
        return 0

    if args.cmd == "mermaid":
        print(mermaid(load_nodes(root)[0]))
        return 0

    if args.cmd == "log":
        append_log(root, " ".join(args.message))
        print("knowledge/log.md updated")
        return 0

    if args.cmd == "doctor":
        rep = doctor(root, args.session)
        if args.json:
            print(json.dumps(rep, indent=1))
        else:
            print(f"root: {rep['root']}  python {rep['python']}")
            for c in rep["checks"]:
                print(f"  ok    {c}")
            for w in rep["warnings"]:
                print(f"  warn  {w}")
            print(f"  always-on instruction budget: about {rep['always_on_tokens']} tokens")
            print(f"  context maturity level (0-5): {rep['maturity_level']}")
        return 0

    if args.cmd == "skills":
        return skills_cli(root, args)

    if args.cmd == "keys":
        if not args.action:
            args.action, args.names, args.json = "list", [], False
        return keys_cli(root, args)

    if args.cmd == "author":
        return author_cli(root, args)

    if args.cmd == "mark-curated":
        cfg = load_config(root)
        cfg["last_curate"] = args.date or str(today())
        save_config(root, cfg)
        print(f"last_curate = {cfg['last_curate']}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
