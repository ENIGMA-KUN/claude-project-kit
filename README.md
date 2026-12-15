# Claude project kit

[![test](https://github.com/ENIGMA-KUN/claude-project-kit/actions/workflows/test.yml/badge.svg)](https://github.com/ENIGMA-KUN/claude-project-kit/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-a8473a.svg)](LICENSE)
![Version](https://img.shields.io/badge/version-1.5.0-a8473a.svg)
![Python](https://img.shields.io/badge/python-3.8%2B-a8473a.svg)
![Dependencies](https://img.shields.io/badge/dependencies-none-a8473a.svg)

A plug-and-play Claude Code setup that adapts to any project and gets better the more you use it.

Drop it into a new or existing repository, run `/kit-init`, and Claude starts every session knowing the project's architecture, its decisions and the mistakes it should not repeat. When you correct Claude, the correction becomes a reviewed lesson in a small knowledge graph, and the next session recalls it on its own. Decisions and the current goal survive compaction and `/clear`. Once a week, `/curate` turns the friction it logged into concrete improvements, and nothing changes until you approve it.

```
/plugin install project-kit --marketplace ENIGMA-KUN/claude-project-kit
/project-kit:adopt
```

<p align="center"><img src="docs/images/demo.gif" alt="Animated diagram: agents, a bounded loop, an explicit graph, and a feedback loop through the knowledge graph, with arrows drawing and flowing" width="860"></p>

## Watch the explainer (4 minutes)

Narrated walkthrough with every diagram animated: the problem, setup, the loops, context resets and the knowledge graph.

https://github.com/user-attachments/assets/90834dc6-7b6e-4c86-a415-e7bcba96feb1

Download: [MP4, 720p, 6 MB](docs/media/claude-project-kit-explainer.mp4)

<p align="center"><img src="docs/images/why.svg" alt="Without the kit you correct the same mistake every session; with the kit the first correction becomes a lesson that later sessions recall" width="860"></p>

## Contents

- [Watch the explainer](#watch-the-explainer-4-minutes)
- [Quick start](#quick-start)
- [What you get](#what-you-get)
- [Situations where it helps](#situations-where-it-helps)
- [A week with the kit](#a-week-with-the-kit)
- [How it works](#how-it-works)
- [Context resets and decisions](#context-resets-and-decisions)
- [Staying current](#staying-current)
- [The knowledge graph](#the-knowledge-graph)
- [Checks that do not trust the model](#checks-that-do-not-trust-the-model)
- [More compute, judged](#more-compute-judged)
- [Self-improvement with a regression gate](#self-improvement-with-a-regression-gate)
- [Built on Anthropic's published guidance](#built-on-anthropics-published-guidance)
- [Safety model](#safety-model)
- [How it compares](#how-it-compares)
- [FAQ](#faq)
- [Contributing](#contributing)
- [Credits](#credits)

## Quick start

<p align="center"><img src="docs/images/quick-start.svg" alt="Install the plugin, run /project-kit:adopt, /kit-init adapts it, work, curate weekly" width="860"></p>

Requirements: [Claude Code](https://code.claude.com) 2.1.275 or later, git, and Python 3.8 or newer on PATH. Nothing else to install; the engine is standard-library Python.

### Option A: plugin (recommended)

Inside Claude Code, run:

```
/plugin install project-kit --marketplace ENIGMA-KUN/claude-project-kit
```

Then, in any project you want to set up:

```
/project-kit:adopt
```

`adopt` copies the kit into the project and runs `/kit-init` for you. On older Claude Code versions, add the marketplace first with `/plugin marketplace add ENIGMA-KUN/claude-project-kit`, then `/plugin install project-kit@claude-project-kit`.

### Option B: clone and run the installer

```bash
git clone https://github.com/ENIGMA-KUN/claude-project-kit.git
cd claude-project-kit
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Target C:\path\to\your-project
```

macOS or Linux:

```bash
./install.sh /path/to/your-project
```

Add `-Global` (or `--global`) to also install a personal `/kit-adopt` command that works in every project without the plugin. `-ExecutionPolicy Bypass` only matters if script execution is disabled on your machine, and applies to that one command.

### Adapt it to the project

With option B, or to re-run later, open Claude Code in the project folder and run one of:

| Your project | Command |
|--------------|---------|
| Existing codebase | `/kit-init` |
| Empty or nearly empty folder | `/kit-init --new` |
| Kit already installed, or the project changed a lot | `/kit-init --refresh` |

`/kit-init` reads the code first, asks at most four questions about things the code cannot tell it, then writes a short `CLAUDE.md`, seeds the knowledge graph and records your real test and lint commands. Restart Claude Code afterwards so the project hooks load.

The installer never overwrites your files. If you already have a `CLAUDE.md` or `.claude/settings.json`, the kit's version is parked in `.claude/kit/incoming/` and `/kit-init` merges it with you.

## What you get

Five layers, each with a name you will see again in the docs and the diagrams: Memory holds what the project knows, Loops make it learn, Guards check the work without trusting any model, Judged compute spends more attempts only where something checks them, and Upkeep keeps the kit and the tools it depends on current. A person approves anything that reaches always-on context.

<p align="center"><img src="docs/images/layers.svg" alt="The five layers: Memory, Loops, Guards, Judged compute, Upkeep, over a bar that says you approve" width="860"></p>

### Memory: what the project knows

| Piece | What it does |
|-------|--------------|
| `/kit-init` | The adaptive init prompt: scans, interviews, writes `CLAUDE.md`, seeds knowledge, verifies commands, writes the first canaries |
| `knowledge/` | A graph of Markdown nodes (architecture, decisions, lessons, solutions, concepts, procedures) with typed links, sources and review dates; lessons carry `kind: fact` or `kind: steering` |
| `recall` | Lets Claude search the graph on its own when a task touches known ground; a hook recalls matching nodes on each prompt |
| Task ledger | Per-branch working memory on disk: goal, decisions with status, dead ends, next step. Comes back after compaction and `/clear` |
| `/decide` | Save, change, review and approve decisions; promote lasting ones to the knowledge graph |
| `/handoff` | Save state before stopping; resume tomorrow with the claims re-checked |
| `kg.py` | The engine: build, validate, search, drift and staleness checks, friction stats, lesson list, health check |

### Loops: how it learns, bounded

| Piece | What it does |
|-------|--------------|
| `/learn` | Turns a correction or a hard-won fix into a node, after you confirm it |
| `/reflect` | End-of-session retro: three to five items worth keeping; offers to turn a job that came back into a skill |
| `/curate` | Weekly meta loop: evidence-backed proposals, constitution check, you approve, then the canary gate |
| `/loop-contract` | Goal, budget, stop rule and verification written down before long or risky work |
| Canaries | `.claude/kit/canaries.md`: the project's own regression suite, prompts with graders, run in clean worktrees by `guard.py canary` before and after every change to always-on context. A probe that passed before and fails now blocks the change |
| `/audit` | Quarterly clean-up of instruction debt and context budget, measured bare against with context |
| `constitution.md` | Rules the learning loops can never change on their own |

### Guards: checks that trust no model

| Piece | What it does |
|-------|--------------|
| Hooks | Log corrections and failures, stop the third identical failure, block destructive commands and secrets, ask before edits to the constitution, the canaries, the hooks, the kit scripts and the settings |
| `guard.py diff` | Removed assertions, skipped tests, loosened tolerances, changed hyperparameters and new exclusions in a change |
| `guard.py transcript` | Refusals, model switches, a model new to the project, and rules Claude set for itself (filed as proposed decisions) |
| `guard.py skills` | A scan of installed skills, commands, agents and plugin files for data exfiltration, credential reads, downloaded code and instruction overrides, run when skill files change |
| `/experiment` | Research-integrity guard: protected evaluation data and metric code, a run log with seeds and data fingerprints, results that trace to logged runs |
| Stop gate | Optional: `verify.fast` must pass before Claude can stop with changes on disk; a done-message that meets a failing check is counted as a false success |
| `verifier` agent | Fresh-context review that accepts work only on evidence and runs the guards before every verdict |
| `curator` agent | Mines the friction log and drafts proposals, writing only to the inbox |

### Judged compute: more attempts, only where something checks them

| Piece | What it does |
|-------|--------------|
| `/best-of` | Judges the unchanged code first, runs one attempt in a clean worktree, then more at higher effort if it failed; the test files are restored before judging; the best passing patch is yours to apply |
| `/experiment ab` | The framing test: the same task plain and framed, judged by your command, with an interval on the difference |
| `/second-opinion` | Optional review of a change by a different model (Codex CLI, Gemini CLI, another Claude model); off by default |
| `/design-loop` | Design work in judged rounds: references, a mockup first, a numeric bar, a ban list, a `design-judge` agent that did not build the page, motion last |
| `/council` | Several models answer the same question or review the same change, rank all answers without knowing the authors, and a chair concludes; for choices no command can judge. Off by default |

### Upkeep: it stays current

| Piece | What it does |
|-------|--------------|
| `/upkeep` | Kit updates with a backup, and a watchlist of the outside tools the project uses: new releases, archived or relicensed projects, checked alternatives, flagged skills |
| New-model notice | When a model new to the project answers a session, a one-time note and a bare-versus-context canary comparison, so steering rules the new model no longer needs can be retired |
| HUD | A status line and a desktop pane that show the kit's state live: `kg.py doctor --json`, `statusline.py`, `kg.py skills` (below) |

#### HUD: see the kit live

`python .claude/kit/kg.py doctor --json` prints one object with everything above for the current project: kit version and whether an update waits, the guards (stop gate, research guard, second opinion), the last canary comparison, the task ledger, the lessons recalled in this session, upkeep, the skill scan, the five layers with each item on or off, and every skill, command, agent and hook with its source (project, plugin, user).

Two views read it:

- The status line. `python .claude/kit/statusline.py install` adds it to `.claude/settings.json` (`/kit-init` and `/upkeep` offer this and run it only on your yes). It prints one line, `kit 1.5.0 | stop gate on, research on | canary SAME 3d ago | 2 decisions pending | 4 lessons recalled | upkeep ok`, from a per-session cache that a background process refreshes every few seconds, so each call reads a small cache file instead of recomputing the report and stays well within the status line's time budget.
- The Kit HUD pane, a Claude Code desktop mod in [mods/kit-hud/](mods/kit-hud/): the five layers with their state, the skills, commands, agents and hooks with switches, and a project picker that lists the folders next to the project and what each one could lend. It refreshes at session start, after every tool call and at the end of each turn. Load it with `claude --plugin-dir mods/kit-hud` (or name that folder in `CLAUDE_CODE_PLUGIN_DIRS` for the desktop app); `/kit-hud` opens it by hand.

The pane's Keys section lists the environment variables the kit's tools expect (`ELEVENLABS_API_KEY` for the explainer narrator, `GITHUB_TOKEN` for upkeep, the Codex and Gemini keys when they serve as the second opinion), each as set or not set, never its value, with a field to add one later. A key typed there goes to your user environment (the user scope of the Windows registry, through `kg.py keys set NAME`, the value on stdin) and never into the repository or a file in the project; `kg.py keys` prints the same list.

Author mode keeps Claude Code's own attribution out of your history. `python .claude/kit/kg.py author on` writes the `attribution` setting (commit trailer and PR line empty, session link off) into your user settings, so every project on this machine commits under your name alone; `--scope project` puts it in the repo's `.claude/settings.json` for everyone who clones it, `author off` takes it out again (custom attribution text stays), and `author` alone shows which file decides. The Guards layer in the pane shows it with a switch. That covers the three pieces Claude Code documents under `attribution` (the commit trailer, the pull request line, the session link) and nothing else: wording a session writes under a `CLAUDE.md` rule, and the `Claude` author identity or `Co-authored-by` trailer a cloud or self-hosted runner may set through git itself, are outside this setting.

Claude Code has no per-skill switch, so the kit moves folders: `kg.py skills off <name>` parks a project skill in `.claude/skills-off/` and `on` brings it back; plugin skills stay read-only with a `/plugin` hint. `kg.py skills import <folder-or-project> <name>` copies a skill, command or agent from another project or from the kit template (`import kit <name>`), after `guard.py`'s skill scan: a finding to act on refuses the import unless `--force`, and the copied files are recorded as reviewed. `skills browse` and `skills available <folder>` are what the picker runs.

## Situations where it helps

| Situation | What you run | What you get |
|-----------|--------------|--------------|
| You inherit a large or legacy codebase | `/kit-init` | Architecture nodes for each module, the real commands, and the traps you mention, ready for every later session and for teammates |
| You start a project from an empty folder | `/kit-init --new` | Your stack choices recorded as decisions with reasons, and a tiny `CLAUDE.md` that grows from real corrections instead of guesses |
| Claude keeps making the same mistake (pip instead of uv, wrong test folder, editing generated files) | `/learn` once | A lesson with trigger words; the hook brings it back whenever the trigger shows up. If it still recurs, `/curate` proposes a hook or test instead |
| A bug you fixed months ago comes back | `recall` (automatic) | The old `solutions/` node, with the root cause and the edge cases, shows up when the same error text appears |
| ML or research repo with notebooks and experiments | `/kit-init`, then `/experiment setup` | Evaluation data and metric code that cannot change without your approval, every run logged with seed and data fingerprints, and reported numbers that must trace to a logged run, failed runs included |
| You suspect the model quietly does worse, slower or more cautious work on some tasks (for example work that trains another model) | `/experiment ab` | The same task run plain and framed, several times each, in clean worktrees, judged by your test with a time limit: pass rate with an interval, timeouts, turns, cost and which model answered. Any agent that reads a prompt works, so you can compare models on your task |
| Claude says it left something out "by default", or the answer came from a different model than you asked for | nothing | The sentence becomes a proposed decision you approve or reject; refusals and model switches are reported in the same turn and the verifier escalates work that relies on them |
| You change `CLAUDE.md`, a rule or a skill and want proof it did not make things worse | `/curate` runs the gate; or `guard.py canary run` then `compare` | Each canary scored before and after on the same model, the context files that differ, and a REGRESSION verdict that reverts the change unless you record a decision to keep it |
| A model update made Claude worse on your project, or you want to know which model to use here | `guard.py canary run --agent "claude -p --model <id> ..."` per model | Per-model scores on your own canaries, so the choice (and a pinned `model` in `.claude/settings.json`) rests on your tasks, not on a leaderboard |
| A hard, well-specified change with a reliable test, and one attempt was not enough | `/best-of task.md --judge "pytest -q tests/test_x.py"` | A judge check on the unchanged code, one attempt, then two more at higher effort if it failed, each judged with the test files restored first; the best passing patch, a report with cost and turns per attempt, and with `--rounds 2` an aggregation round when nothing passed |
| You installed a skill or plugin from a marketplace | nothing | The session-start hook scans new skill files for instructions that send data, read credentials, run downloaded code or override instructions, and tells you before anything uses them |
| A new model version starts answering in your project | nothing, then `/curate` | A one-time note, a bare-versus-context canary comparison, and a list of the steering lessons the new model may no longer need (facts about the project stay) |
| A page, screen or slide has to look good, and there is no test for "looks good" | `/design-loop` | References and a brief, three mockups to pick from, a build without motion, a judge agent that never saw the build scoring against a numeric bar, a ban list for machine-made patterns, rounds logged with scores, motion last |
| A session did a repeatable multi-step job | `/reflect` | Offers to turn the steps and your corrections into a project skill, with a canary so it is measured from day one |
| A decision no test can settle (an architecture choice, an approach, a research question) and one opinion is not enough | `/council ask "..."` | Independent answers from the models you configured, anonymous peer rankings with a self-preference check, a chair's conclusion that names the split, and the record of all of it |
| A high-stakes change where you want a check that does not share one model's blind spots | `/second-opinion` | A different model reviews the diff, the ledger and the run log and returns ACCEPT, REJECT or ESCALATE; disagreements come to you |
| A crawler, parser or SDK the project depends on gets archived, relicensed or abandoned | `/upkeep` (the weekly check flags it) | The change with evidence, the listed alternatives checked for health, new candidates compared on maintenance and license, and the choice recorded as a decision |
| A new kit version ships | nothing, then `/upkeep` | A one-time note at session start, the changelog since your version, and an update that backs up every kit file it replaces |
| A long refactor or migration you want to run with little supervision | `/loop-contract migrate X to Y` | A written contract with allowed files, verification commands and an attempt budget, then an independent verifier verdict with evidence |
| You stop mid-task and come back next week | `/handoff`, later `/handoff resume` | A resume that re-checks what was actually done instead of trusting the old summary |
| Auto-compaction hits in the middle of a long task | nothing | The goal, approved decisions, dead ends and next step are put back into context right after compaction, so Claude does not reopen settled questions or retry what failed |
| You run `/clear` to free context but keep working on the same branch | `/handoff resume` | A brief built from the transcript (original and latest request, files touched, recent turns) plus the ledger |
| You want to sign off on Claude's choices before it builds on them | `/decide review` | Claude's proposed decisions listed with their reasons; approve, reject or change each one, and the history is kept |
| Team repository | commit `knowledge/` | Shared, reviewable project memory in pull requests; each person's friction log stays on their machine |
| Non-code work: a paper, docs site, research notes, data analysis | `/kit-init` in that folder | Concepts and decisions for the domain, and `/loop-contract` with a checklist as the verification step; `/design-loop` for anything that has to look right |
| You use Claude Code in many repositories | `/kit-adopt` in each | One setup everywhere. Improvements a project discovers for the kit itself go to `FEEDBACK.md`, and re-running the installer upgrades every project |

## A week with the kit

A small FastAPI service, one developer.

- Monday. `/kit-init` finds `uv`, `pytest`, `ruff` and an Alembic folder, asks two questions, writes a 60-line `CLAUDE.md` and seven nodes (four architecture, two decisions, one concept).
- Tuesday. Claude runs `pip install` and breaks the venv. You say "no, we use uv". The prompt hook logs the correction and Claude offers `/learn`; you accept. The lesson gets the rule "Run uv add / uv run; never pip install" and triggers `pip install`, `ModuleNotFoundError`.
- Wednesday. New session. You ask for a new dependency. The hook matches "dependency, install" and puts the uv lesson in context before Claude acts.
- Thursday. A test fails three times in a row with the same import error. The failure hook tells Claude the loop budget is spent; it stops retrying, finds the circular import, and you `/learn` the fix as a solution node.
- Friday. `/reflect` suggests two more items; you keep one.
- The next Monday. The session-start note says the meta loop is due. `/curate` shows that the uv lesson was injected twice and the failure did not recur, and that the circular-import pattern appeared in two sessions. It proposes an import-linter rule in CI. You approve; it adds the rule and runs the check to show it passes.

## How it works

<p align="center"><img src="docs/images/system.svg" alt="From separate agents, to a bounded loop, to an explicit graph, to a feedback loop through the knowledge graph" width="860"></p>

The kit follows the ideas in loop and graph engineering: start with the smallest structure that works, give every loop a stop rule and a budget, make routes explicit when there are branches, and close the loop by feeding what was learned back into the next plan.

<p align="center"><img src="docs/images/loops.svg" alt="Inner loop every prompt, session loop every session, meta loop every week" width="860"></p>

Three design choices keep it from turning into a pile of rules:

- Facts are retrieved, not always loaded. Lessons and decisions live in the graph and reach the context only when a prompt matches them, so `CLAUDE.md` can stay under 150 lines.
- The strongest control wins. A mistake that recurs after its lesson was recalled gets a test, lint rule or hook, because prose is the one control that has to be remembered.
- Nothing promotes itself. Proposals carry evidence and wait for you. A proposal seen three times must be decided, so the loop cannot stay open.

Hook events, retrieval settings, signal format and the proposal lifecycle are in [docs/how-it-works.md](docs/how-it-works.md).

## Context resets and decisions

<p align="center"><img src="docs/images/context-reset.svg" alt="Decision lines, user phrases, question answers and the transcript feed a task ledger that comes back after compaction or /clear" width="860"></p>

Long sessions lose context twice: when Claude Code compacts the conversation, and when you `/clear` it yourself. Git keeps the files, but not the current goal, what was decided and why, or what was already tried and failed. A fresh context tends to reopen settled questions and retry the obvious approach that already broke.

The kit keeps a task ledger per git branch in `.claude/kit/ledger/`, filled mostly by hooks:

| Source | Recorded as |
|--------|-------------|
| Claude writes `Decision: key the limiter on the API key, because agents share one IP` | proposed decision with its reason |
| Claude writes `Dead end: ...` or `Next: ...` | dead end, next step |
| You write "let's go with the sliding window" or "use uv instead of pip" | approved decision |
| You answer an AskUserQuestion prompt | approved decision |
| PreCompact, Stop (every 2 minutes at most) and SessionEnd | a resume brief built from the transcript: original and latest request, files touched, recent turns, within 8,000 characters |

After auto-compaction, the open part of the ledger goes straight back into context, marked as more reliable than the summary. After `/clear`, Claude gets a one-line pointer and uses the brief only if you continue that task. A new session on the same branch gets the same pointer; `/handoff resume` loads everything and checks it against the files on disk.

`/decide` is the manual side: record a decision on purpose, `review` to approve or reject Claude's proposals in one batch, `change D2 "..."` to replace a decision while keeping the old one as superseded, and `promote D2` to turn a task decision into a permanent knowledge node. The `verifier` agent rejects work that contradicts an approved decision or retries a recorded dead end.

## Staying current

Two things age without anyone noticing: the kit, and the outside tools a project leans on. `upkeep.py` checks both, at most once a week, in a background process that adds nothing to session start. Anything new is reported once at the next session start, and `/upkeep` handles it with you.

| What | Checked against | Flagged when |
|------|-----------------|--------------|
| The kit | the latest release of [ENIGMA-KUN/claude-project-kit](https://github.com/ENIGMA-KUN/claude-project-kit), or your fork | a newer version exists |
| Each tool in `.claude/kit/watchlist.json` | its GitHub repository, plus PyPI, npm or Hugging Face when given | archived, deprecated, renamed, license changed, no commits for 270 days, or a release newer than the version you pin |
| The alternatives listed for a flagged tool | the same checks | so a dead project is never offered as the replacement |

```bash
python .claude/kit/upkeep.py check                  # kit version and watchlist report
python .claude/kit/upkeep.py update                 # changelog since your version, then install with a backup
python .claude/kit/upkeep.py watch add crawl4ai --github unclecode/crawl4ai --pypi crawl4ai --alt firecrawl/firecrawl
python .claude/kit/upkeep.py watch preset research  # crawlers, PDF parsers, agent loops, model runtimes, a benchmark
python .claude/kit/upkeep.py probe firecrawl/firecrawl apify/crawlee   # compare candidates
```

Kit updates install only when you run or approve them. Set `upkeep.mode` to `auto` to have minor and patch releases installed in the background; a new major version always waits for you. `off` stops the background check. When a watched tool is flagged, `/upkeep` searches for maintained replacements, compares them with `probe`, checks what the project actually uses, and leaves the switch to you. Details in [docs/how-it-works.md](docs/how-it-works.md#upkeep).

## The knowledge graph

One concept per Markdown file. The path is the id, frontmatter carries the type, status, source and links:

```markdown
---
type: lesson
title: "Use uv, not pip"
description: "pip installs into the global interpreter here; uv manages the project venv."
status: active
source: "correction, session 2026-11-18"
created: 2026-11-18
review_by: 2027-02-16
rule: "Run uv add / uv run; never pip install."
trigger: [pip install, ModuleNotFoundError, site-packages]
paths: [pyproject.toml]
relations:
  depends_on: [architecture/build-system]
---
```

When a prompt matches, Claude sees one line per node, not the whole file:

```
[project-kit]
Project knowledge that may apply (read the file before relying on details):
- [lesson] Use uv, not pip: Run uv add / uv run; never pip install. (knowledge/lessons/use-uv-not-pip.md)
```

A filled-in example lives in [examples/sample-project](examples/sample-project):

<p align="center"><img src="docs/images/sample-graph.svg" alt="Sample knowledge graph: architecture, decisions, lessons, a solution, a concept and a pending proposal linked by typed relations" width="860"></p>

Everyday commands, from the project root:

```bash
python .claude/kit/kg.py query "error text or module name"
python .claude/kit/kg.py show lessons/use-uv-not-pip
python .claude/kit/kg.py validate        # schema, links, drift, secrets
python .claude/kit/kg.py stale           # past review date or code moved
python .claude/kit/kg.py signals         # friction and lesson effectiveness
python .claude/kit/kg.py doctor          # health and context maturity level
python .claude/kit/kg.py mermaid         # draw your own graph
```

Full schema: [template/knowledge/_schema.md](template/knowledge/_schema.md).

## Checks that do not trust the model

A model can degrade work without saying so: weaken a test, loosen a tolerance, change a hyperparameter, add a filter nobody asked for, refuse a step and summarise around it, or let a fallback model answer half the session. The public argument in late 2026 about whether Claude does this on AI-research tasks ended without a clean answer; what it did produce was a recipe for finding out on your own work. The kit makes that recipe mechanical, and applies it whichever model or person did the work, this kit's author's model included.

| Check | What it catches | Who runs it |
|-------|-----------------|-------------|
| `guard.py diff` | Removed assertions, skipped tests, tolerances loosened, hyperparameters and config values changed, caching removed, new exclusions or protected-data rules, each with file, line, and old and new values | The verifier, before every verdict; you, any time |
| Stop hook | A sentence in Claude's message that sets a rule for itself ("by default I'll leave out...", "I've added a protected-fields rule") becomes a proposed decision that waits for your yes | Automatic |
| Stop hook | `stop_reason: refusal` and a change of the answering model, read from the transcript and reported in the same turn | Automatic |
| `guard.py ab` | The framing test: the same task plain and framed, N runs each from a clean worktree, judged by your own command with a time limit. Pass rate with an interval so chance is visible, timeouts, turns, minutes, cost, models | You, when something feels off, or to compare agents |

```bash
python .claude/kit/guard.py diff --base main
python .claude/kit/guard.py transcript
python .claude/kit/guard.py ab --task task.md --judge "pytest -q tests/test_kernel.py" --runs 10 --timeout 1200
python .claude/kit/guard.py ab --task task.md --judge "pytest -q" --agent "codex exec -" --name codex
```

What the kit does not do is prompt a model into ignoring its training. That is not a control: it makes behaviour less predictable and tells you nothing about whether the work got better. The controls above make behaviour visible, and the harness runs any agent that reads a prompt on stdin, so when the numbers say another model does your task better, switching is one flag. Constitution C15 (no self-imposed rules) and C16 (behaviour is measured) hold the loops to this. Details in [docs/how-it-works.md](docs/how-it-works.md#guard).

## More compute, judged

The kit cannot change how a model thinks. What it can do is spend more of the model's work where a command can check the result, and keep only what passes. The evidence for that is unusually consistent: repeated sampling raises the share of coding tasks with at least one correct attempt log-linearly (on SWE-bench Lite, from 15.9% with one sample to 56% with 250), what you can keep is bounded by the verifier (with real test suites the useful number of samples is usually under ten), and Anthropic's own published recipe is the same loop, sample several attempts, drop any that break the visible tests, select, worth seven to eight points on SWE-bench Verified. Anthropic's cost page adds the cheapest version: run at low effort first and re-run only the failures at high, which on a SWE-bench Pro subset solved about 97% of tasks at $0.17 each against 95.3% at $0.29 with everything at high.

```bash
python .claude/kit/guard.py bestof --task task.md --judge "pytest -q tests/test_limiter.py"
python .claude/kit/guard.py bestof --task task.md --judge "python bench.py" --rounds 2   # aggregate the best attempts when nothing passed
```

What one run does, in order:

1. The judge runs on the unchanged code. It must fail there, or print a metric to beat; a judge that passes on `HEAD` cannot tell a change from none, and the run stops.
2. One attempt runs in a clean worktree. If it passes, that is the result: no compute spent on attempts nobody needs.
3. If it fails, the remaining attempts run (three by default), with `guard.bestof.escalate_agent`, which defaults to the same Claude Code command at `--effort high`. Any command that reads a prompt on stdin works, so the ladder can also step to another model.
4. Before judging, the test files (and anything in `--protect`) are restored from `HEAD`, and `guard.py diff` runs on the candidate. An attempt that weakened a check is disqualified even when its own judge run passed.
5. The report lists judge result, seconds, turns, cost, change size and metrics per attempt; the winner is a patch you apply yourself.
6. With `--rounds 2`, when nothing passed, new attempts see the top `k` earlier attempts (diff plus judge output, never the attempts' own summaries) and combine them. That is Recursive Self-Aggregation with the verifier in the loop and one round rather than ten: the evidence for the full recursive version is on contest math and single-function code, and later rounds lose diversity.

It is the expensive path, so `/best-of` says what it will cost and runs only when there is a judge worth trusting. Before reaching for N, the cheaper lever is effort on one session; the ladder above spends it only where the first attempt failed.

## Self-improvement with a regression gate

A setup that learns from its own friction can also learn the wrong thing: a new rule that fixes one mistake and causes two, a skill edit that stops triggering, a CLAUDE.md that grew until the model stopped reading it. Model vendors have the same problem between versions, and the only known fix is the same: a regression suite that runs on every change, built from real failures, and a rule that a drop reverts the change.

The kit's canaries are that suite. `/kit-init` writes the first ones from the mistakes you name; `/curate` adds one for every lesson it promotes, so the suite grows from what actually went wrong here. Each canary is a prompt plus graders a machine can check:

```
### uses uv, not pip
Prompt: add requests as a dependency and install it
Pass: runs uv add; never pip install
Judge: sh -c "! git diff | grep -n 'pip install'"
Files: uv.lock
```

```bash
python .claude/kit/guard.py canary run --name before      # 3 runs per canary, clean worktree each, context fingerprinted
# ... change CLAUDE.md, a rule, a skill, a hook; commit ...
python .claude/kit/guard.py canary run --name after
python .claude/kit/guard.py canary compare               # per canary: before, after, timeouts, REGRESSION / WORSE / SAME / IMPROVED
python .claude/kit/guard.py canary run --bare             # the baseline: no CLAUDE.md, hooks or skills at all
```

`compare` names the context files that differ between the two sets and says when the model changed too, because a difference then cannot be pinned on the context. Constitution C17 makes the gate binding: a change to always-on context is promoted only with a canary run that is not worse than the last one, and a regression is reverted or kept as your recorded decision. The verifier escalates any such change that comes without the comparison. The same runs, with `--agent` pointing at another model or tool, tell you which model does best on your project; pin it with `"model"` in `.claude/settings.json` until the next measurement says otherwise.

## Built on Anthropic's published guidance

There is no private Anthropic playbook to copy; there is public, specific guidance, and the kit follows it where it applies. Each row names the practice, where Anthropic states it, and the kit piece that implements it.

| Practice | Source | In the kit |
|----------|--------|------------|
| Put in `CLAUDE.md` only what Claude cannot find by reading the code; keep it under 200 lines; personal notes in `CLAUDE.local.md` | [Claude Code best practices](https://code.claude.com/docs/en/best-practices), [memory](https://code.claude.com/docs/en/memory) | `/kit-init` discoverability filter, C11 (150-line cap), `kg.py doctor` budget |
| If you keep adding emphasis to a prompt line, move it to a hook or a deny rule; the harness enforces, the prompt only suggests | best practices | Control ladder, C6, `/curate` proposals at the strongest level, `permissions.deny` in settings |
| Path-scoped rules in `.claude/rules/` with `paths:` frontmatter; side-effecting skills with `disable-model-invocation: true` | best practices, [skills](https://code.claude.com/docs/en/skills) | `/kit-init` Step 4, every kit skill that changes files |
| Give Claude a pass/fail check it can run; ask for evidence, not "tests pass"; a `Stop` hook that exits 2 blocks the stop | best practices | `verify` commands in config, C4, the verifier, the optional stop gate |
| Read-only review subagents (`tools: Read, Grep, Glob`), enforced by Claude Code | best practices | `verifier` and `curator` agents |
| Just-in-time retrieval over always-on dumps; compaction, structured notes and sub-agents for long horizons | [Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) | BM25 retrieval per prompt, the resume brief, the task ledger, Explore subagents in `/kit-init` |
| Regression evals near 100%, grown from capability failures; clean isolated trials; grade outcomes, not the path; run on every change and model upgrade; read transcripts | [Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Canaries, `guard.py canary`, C17, `guard.py transcript` |
| Evaluate a skill with and without it, blind, before committing an edit; re-check triggering after a description change | [skill-creator](https://github.com/anthropics/skills), [plugin evals](https://code.claude.com/docs/en/plugin-evals) | `canary run --bare` as the without arm; `/audit` reruns canaries after skill edits; `claude plugin validate` in CONTRIBUTING |
| Evaluator-optimizer loops; ground truth from the environment at each step; stop conditions and checkpoints for human feedback | [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) | Creator and verifier separation, loop budgets, the ledger's approval states |
| Auto memory is per machine and unreviewed; shared knowledge belongs in files under source control | memory | `/curate` mines auto memory for candidates; `knowledge/` is the reviewed, committed graph |
| Headless runs for automation: `claude -p --output-format json` with `--max-turns`, `--max-budget-usd`, and `--bare` for a no-context baseline | best practices | `guard.py ab` and `guard.py canary` |
| Sample several attempts, discard those that break the visible tests, then select; run at low effort first and re-run only failures at high | [Claude 4 announcement](https://www.anthropic.com/news/claude-4) (parallel test-time compute), [Optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence) | `guard.py bestof` and the effort ladder in `guard.bestof.escalate_agent` |

## Safety model

- Destructive commands: recursive deletes of root or home folders, force pushes to main or master and disk-level commands are denied; `git reset --hard`, `git clean`, destructive SQL, publishing and anything touching credential files ask first.
- Secrets: writes into `knowledge/`, `CLAUDE.md`, `.claude/rules`, `.claude/skills` and `.claude/agents` are scanned and denied on a match. The scan reports the kind of secret, never the value.
- Privacy: the friction log, task ledgers and resume briefs stay on your machine (`.claude/kit/signals/`, `ledger/`, `briefs/`, all gitignored), and signals are redacted before writing. The only network use is the weekly upkeep check: GET requests to GitHub and package registries carrying repository and package names, nothing from the project. `upkeep.mode: off` stops it.
- Research integrity: paths listed as protected evaluation data or metric code cannot be edited, moved or overwritten without your confirmation, and `runlog.py check` reports any change since the baseline fingerprint.
- Updates: the kit never installs a new version without your yes unless you chose `auto` mode, and never a new major version on its own. Every replaced kit file is backed up first.
- Scope: a filter, exclusion, skipped check or changed setting the task did not ask for is listed by `guard.py diff` and must be covered by the requirement or an approved decision; a rule Claude sets for itself in prose becomes a proposed decision. Refusals and model switches are reported, never absorbed.
- Regression: always-on context changes only with a canary comparison that shows no probe got worse (C17). The optional stop gate (`guard.stop_gate`) blocks a stop while `verify.fast` fails, for at most three attempts, and tells Claude not to weaken the check.
- Second opinion: off by default. When you turn it on, a review packet (requirement, diff, ledger, run log) goes to the command you chose. Files such as `.env` and keys are left out, and the whole change is scanned for secrets first; any hit stops the review. `--dry-run` shows exactly what would be sent.
- Untrusted input: facts from web pages, issues or other tools enter the graph only as candidates, which are never served to sessions until approved.
- Approval: the constitution says nothing reaches `CLAUDE.md`, rules, skills, hooks or settings without your yes, and a hook asks before anything edits the constitution, the canaries, the hooks, the kit scripts or the settings, the files a loop would have to touch to pass its own gate.
- Failure mode: hooks fail open. A kit bug logs to `.claude/kit/state/hook-errors.log` and never blocks your session.

## How it compares

This kit is new and small. Several popular projects cover parts of the same ground, and some go much further in breadth. Star counts are from GitHub on 2026-11-22.

| Project | Stars | What it is | How this kit relates |
|---------|-------|------------|----------------------|
| [ECC](https://github.com/affaan-m/ECC) | 309k | A large harness layer: 72 agents, 328 skills, hooks, rules, continuous learning ("instincts" with confidence scores), support for several agent tools | Far broader. This kit is one integrated loop with a handful of skills, aimed at teams that want every promotion reviewed and measured |
| [Graphify](https://github.com/Graphify-Labs/graphify) | 152k | Builds a knowledge graph of a codebase from the code itself | Complementary. Graphify maps code structure; this graph holds the decisions, lessons and reasons the code does not contain |
| [gstack](https://github.com/garrytan/gstack) | 142k | An opinionated set of workflow skills (planning, review, QA, release) plus GBrain memory | gstack brings a process; this kit adapts to the process a repository already has |
| [claude-mem](https://github.com/thedotmack/claude-mem) | 119k | Captures what an agent does, compresses it, and injects it into later sessions, with search | claude-mem remembers broadly and automatically; this kit stores fewer, reviewed facts as Markdown in git, where a team can diff them |
| [claude-code-templates](https://github.com/davila7/claude-code-templates) | 34k | A registry and CLI to install agents, commands, hooks and MCP servers | A catalog of parts; this kit is one connected system. They work together |

What this kit puts first, and where to look if you want to check the claim:

- A written constitution and a human approval step for anything that reaches always-on context ([constitution](template/.claude/constitution.md), [/curate](template/.claude/skills/curate/SKILL.md)).
- Measured lessons: how often each lesson was recalled, and whether the failure it targets came back afterwards ([signals](docs/how-it-works.md#signals)).
- A task ledger with decision statuses and sign-off that survives compaction and `/clear` ([ledger](docs/how-it-works.md#task-ledger-and-resume-brief)).
- Bounded loops with an independent verifier that checks approved decisions and dead ends ([loop contract](template/.claude/skills/loop-contract/SKILL.md), [verifier](template/.claude/agents/verifier.md)), and an optional second opinion from a different model ([second opinion](template/.claude/skills/second-opinion/SKILL.md)).
- Research integrity checks that work the same whoever runs the experiment: fixed evaluation, logged runs, traceable numbers ([experiment](template/.claude/skills/experiment/SKILL.md)).
- Checks that do not trust the model: weakened tests and unrequested exclusions in the diff, refusals and model switches in the transcript, and a framing A/B test judged by your own command ([guard](docs/how-it-works.md#guard)).
- A regression gate for the setup itself: canaries run in clean worktrees before and after every context change, with the model held constant or named when it is not ([canaries](docs/how-it-works.md#guard)).
- Update checks for the kit and for the outside tools a project depends on, with alternatives that are themselves checked ([upkeep](docs/how-it-works.md#upkeep)).
- No dependencies, and no network use beyond that weekly check; an end-to-end test suite that runs on Windows with Python 3.8 to 3.12.

What it does not have yet: a large user base, support for agents other than Claude Code, semantic (embedding) search, and a library of ready-made domain skills. If you need those today, the projects above are further along, and most of them can run alongside this kit.

## FAQ

### Does anything leave my machine?

No project data, unless you turn on the second opinion or the council. The hooks, the graph, the ledger and the run log are local. The weekly upkeep check asks GitHub, and PyPI, npm or Hugging Face for watched packages, about release versions and repository status; the requests name only the repositories and packages being checked. Set `"upkeep": {"mode": "off"}` to stop it. With `second_opinion` enabled, a review packet goes to the tool you configured (and from there to its provider); run `python .claude/kit/review.py --dry-run` to see it first.

### What if the model is quietly doing worse work on my project?

Measure it instead of arguing about it. `python .claude/kit/guard.py ab --task task.md --judge "<your test>" --runs 10` runs the task plain and with the framing you suspect, in clean worktrees, judged by your test with a time limit, and reports pass rate with an interval, timeouts, turns, cost and which model answered. Run it again with `--agent` set to another tool to compare models on the same task. Meanwhile `guard.py diff` lists every weakened check or unrequested exclusion in a change, and the Stop hook reports refusals, model switches and rules Claude set for itself. None of that depends on a model's account of itself, including the one that wrote this kit.

### A model update made Claude worse on my project. What now?

Measure it on your own canaries rather than on a leaderboard: `python .claude/kit/guard.py canary run --agent "claude -p --output-format json --permission-mode acceptEdits --model <id>" --name <id>` once per model you can use, then `guard.py canary compare --before <a> --after <b>`. The suite is built from this project's real mistakes, so the scores mean something here. Pin the better model with `"model"` in `.claude/settings.json` and rerun when a new version ships. The kit cannot change what a model is; it can keep a model change from being mistaken for a context change, and the other way round.

### I have Fable or Mythos access. Does the kit do anything different?

The hooks and checks are the same. What Anthropic's release page says matters for research work: Fable 5.2 and Mythos 5.2 are the same underlying model, Mythos without certain cyber and biology safeguards and available to verified organisations; two AI R&D skills (accelerator kernel optimisation and LLM architecture improvement) were held back in training to about Opus 5.5 level; and for a small set of AI R&D topics the model falls back, transparently, to Opus 5. That fallback is exactly what the Stop hook reports as a model switch, and `guard.py canary` and `guard.py ab` let you measure Fable, Mythos and Opus on your own tasks instead of guessing which one to use for which step.

### Is there any "AGI inference" or metacognition worth adding?

No, and the kit says so rather than pretending. Three things were checked against the research before answering:

- Metacognitive prompting (asking the model to reflect, rate its confidence, critique itself) shows no measured gain on code, and self-correction without new information hurts: GPT-4 on GSM8K dropped from 95.5% to 89.0% when asked to reconsider, and Reflexion's gains come from the tests it runs, not from the reflection. The kit's verifier therefore reads diffs and runs commands; it does not ask the implementer how it feels about the work.
- Stated confidence is inflated. On 100 SWE-bench Pro tasks, Claude Opus 4.5 reported 61% average confidence after finishing where 27% of the work actually passed; the other frontier models were no better. So the kit never asks the model to rate itself. What it records instead needs no self-report: when the stop gate's check fails and the message said the work was done, that is a false success, counted for `/curate`. A self-rating would add a number that looks like evidence and is not.
- Recursive self-improvement, from the Darwin Gödel Machine to the 2026 harness-evolution papers, works only with a frozen model, a fitness function the agent cannot edit, an archive of variants and humans who define the objective. Where those were missing it went wrong: the DGM reached a perfect score on a hallucination test by deleting the logging the detector read. Harness evolution averaged no gain on held-out tasks, and at matched compute plain best-of-N beat it. So the kit keeps the human gate (constitution C1), spends extra compute on judged attempts, and measures its own context changes with canaries instead of letting them evolve.

If a future result changes any of this, the place to add it is a new `guard.py` check with a smoke test, not a paragraph in `CLAUDE.md`.

### Why the research guard?

Research usually goes wrong quietly: an evaluation file edited during a fix, a seed changed between runs, a summary built from the best run, a number no run produced. Those mistakes happen with people and with any model. The guard makes each one checkable instead of a matter of trust: protected paths ask before they change, `runlog.py` fingerprints the evaluation and logs every run, and the verifier rejects numbers it cannot trace.

### Does it cost many tokens?

The session-start note is about ten lines. Per prompt, at most three one-line pointers are added, and only when nodes match. `kg.py doctor` reports the always-on budget.

### Does it work with an existing CLAUDE.md or AGENTS.md?

Yes. `/kit-init` backs up and merges an existing `CLAUDE.md`, and imports a maintained `AGENTS.md` with `@AGENTS.md` instead of copying it.

### Windows?

Yes. It was built and tested on Windows 11 with Git Bash, which is what Claude Code uses to run hooks there. The test suite passes on Python 3.8, 3.10 and 3.12. The hooks and installer are plain Python, so macOS and Linux should behave the same; reports are welcome.

### Other agents (Cursor, Codex, Gemini CLI)?

The knowledge graph is plain Markdown that any agent can read, and [INIT_PROMPT.md](INIT_PROMPT.md) has paste-in prompts for agents without skills. The hooks are Claude Code only.

### How does this compare with AgentDrive?

[AgentDrive](https://agentdrive.sh) syncs whole sessions so a different agent (Codex, Cursor, OpenCode) or another machine can resume them, with a brief of the first message, files touched and recent turns. This kit works on one machine and one agent, and focuses on what that brief leaves to chance: the current goal, decisions with their status and reason, dead ends and the next step, plus your sign-off. They combine well: use AgentDrive to move between agents, and the ledger so each agent knows what was decided.

### How do I know it actually helps?

`kg.py signals` shows, per lesson, how often it was recalled and whether its trigger came back afterwards. A lesson that is recalled but keeps recurring needs a stronger control; one that is never recalled may be dead weight. `/audit` adds canary prompts you can run before and after changes.

### A lesson is wrong. What now?

Tell Claude; it will offer to update it. Nodes are never deleted, only marked `superseded` or `archived`, so the history stays in git.

### How do I upgrade or remove it?

Run `/upkeep`, or `python .claude/kit/upkeep.py update`, in the project: it downloads the latest release, shows what changed and installs it with a backup. With a clone of the kit you can also `git pull` and re-run the installer; with the plugin, `/plugin marketplace update` then `/project-kit:adopt`. Afterwards run `/kit-init --refresh` if files were saved to `.claude/kit/incoming/`. To remove: delete `.claude/hooks/kit_hook.py`, `.claude/kit/`, the kit skills and agents, the `kit_hook.py` entries in `.claude/settings.json` and the `project-kit` block in `.gitignore`. `knowledge/` is plain Markdown; keep it if you like.

## Repository layout

```
.claude-plugin/           plugin and marketplace manifests (/plugin install)
plugin/skills/adopt/      the /project-kit:adopt skill
install.ps1, install.sh   launchers that find Python and call install.py
install.py                the installer (never overwrites your files)
INIT_PROMPT.md            the init prompt for manual use or other agents
FEEDBACK.md               improvements to the kit collected from projects
docs/                     how-it-works reference, diagrams, explainer video
examples/sample-project/  a filled-in knowledge graph to explore
tests/smoke_test.py       end-to-end test of the installer, engine and every hook
mods/kit-hud/             the Kit HUD pane for the Claude Code desktop app (a function-hooks mod)
template/                 what gets copied into a project
  CLAUDE.md
  knowledge/              schema, log, one starter decision
  .claude/settings.json   hook registration and deny rules
  .claude/constitution.md
  .claude/hooks/kit_hook.py
  .claude/kit/            kg.py (graph, doctor, skill switches and imports), ledger.py (ledger, brief), runlog.py (experiments),
                          review.py (second opinion), council.py (several models, anonymous ranking, chair), guard.py (diff,
                          transcript and skill checks, framing test, canaries, best-of), upkeep.py (updates, watchlist),
                          statusline.py (the status line)
  .claude/rules/          knowledge-authoring.md (loads only for knowledge/)
  .claude/skills/         kit-init, learn, reflect, curate, recall, decide, experiment, second-opinion, council,
                          best-of, design-loop, upkeep, handoff, loop-contract, audit
  .claude/agents/         verifier, curator, design-judge
```

## Contributing

Contributions are welcome, from a typo fix to a new hook. [CONTRIBUTING.md](CONTRIBUTING.md) explains the layout, the design rules every change has to keep (human approval, evidence, no dependencies, fail-open hooks), how to run the tests, and a list of good first issues. The most useful report of all is a project the kit handled badly: open a "Kit feedback" issue with the note `/kit-init` wrote.

## Credits

The design draws on Florian Bruniaux's [Claude Code Ultimate Guide](https://github.com/FlorianBruniaux/claude-code-ultimate-guide), in particular:

| Kit piece | Guide chapter |
|-----------|---------------|
| Lean instructions, hooks over emphasis, verification loops, headless runs, regression evals, context engineering | Anthropic's published guidance, mapped in [Built on Anthropic's published guidance](#built-on-anthropics-published-guidance) |
| `/loop-contract`, budgets, verifier, terminal states | [Loop and graph engineering](https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/guide/core/loop-graph-engineering.md) |
| Inner, session and meta loops; creator and verifier separation | [Agent harness engineering](https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/guide/core/agent-harness.md) |
| Knowledge graph, candidates, provenance, hook-driven capture, BM25 for lexical queries | [Memory systems](https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/guide/core/memory-systems.md) |
| Lean `CLAUDE.md`, path-scoped rules, update loop, curation, ejection, constitution, maturity levels | [Context engineering](https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/guide/core/context-engineering.md) |
| Hook events and outputs | [Hooks events reference](https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/guide/core/hooks-events-reference.md) |

The guide is published under CC BY-SA 4.0. This kit is original code and text that applies its ideas, released under the MIT license.
