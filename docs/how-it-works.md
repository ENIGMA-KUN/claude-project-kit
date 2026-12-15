# How the kit works

## The five layers

| Layer | Question it answers | Pieces |
|-------|---------------------|--------|
| Memory | what does the project know? | `knowledge/` graph, task ledger, resume brief, recall hook, `/learn`, `/decide`, `/handoff`, `kg.py` |
| Loops | how does it learn, and what stops it from learning the wrong thing? | inner loop (try, check, three-failure budget), session loop (`/reflect`), meta loop (`/curate`), canaries and the gate (C17), `/audit`, the constitution |
| Guards | what checks the work without trusting a model? | hooks (deny, ask, secrets, gate files), `guard.py diff`, `guard.py transcript`, `guard.py skills`, research guard and `runlog.py`, stop gate and false-success events, verifier and curator agents |
| Judged compute | where is more compute worth spending? | `guard.py bestof`, the framing test, `review.py` second opinion, `council.py`, `/design-loop` with the `design-judge` agent |
| Upkeep | does it stay current? | `upkeep.py` kit updates and tool watchlist, the new-model notice |

The names are used the same way in the README, the diagrams and this page. The rest of this page goes module by module.

## Hook events

All hooks call one dispatcher, `.claude/hooks/kit_hook.py <event>`. Each handler fails open.

| Claude Code event | Handler | Effect |
|-------------------|---------|--------|
| `SessionStart` (startup, resume, clear, compact) | `session-start` | Adds a short `[project-kit]` note: whether `/kit-init` is still needed, graph counts, stale nodes, pending proposals, the three newest lessons, the latest handoff, git branch and changed-file count, whether `/curate` is due, new upkeep findings (kit release, flagged tools) once each, and, when installed skill files changed, the skill scan's findings once per file version. Starts the upkeep check in the background when it is due. After compaction it puts the open part of the task ledger back into context; after `/clear`, or on a new session within `stale_days`, it adds a one-line pointer to the ledger and brief. Also deletes per-session state older than seven days. |
| `UserPromptSubmit` | `prompt` | Detects corrections ("no, that's wrong", "I told you", "you keep...") and logs them. Files decision phrases ("let's go with...", "use X instead of Y", "stick with...") as approved decisions and sets the ledger goal from the first substantial prompt. Runs BM25 over active nodes and injects up to three matches as one-line pointers. A node is injected at most once per session. Slash commands are skipped; `/learn` and `/reflect` mark the session as reflected. |
| `PreToolUse` (Bash, PowerShell, Edit, Write, MultiEdit, NotebookEdit) | `pre-tool` | Denies or asks on destructive commands; asks before edits, by tool or by shell command, to the constitution, to the files the gate depends on and the records the loops read back (canaries, canary and experiment runs, config, hooks, kit scripts, settings, state, signals, ledger) or to protected research paths (including shell commands that delete, move, overwrite or edit them in place); denies secrets written into knowledge or instruction files. |
| `PostToolUse` (AskUserQuestion) | `post-tool` | Files each answer as an approved decision: `<header>: <chosen option>`. |
| `PostToolUseFailure` | `tool-failure` | Logs the failure with a normalised pattern key (paths, numbers and quoted strings removed). On the third identical failure in a session (and the sixth) it tells Claude the loop budget is spent. |
| `PreCompact` | `pre-compact` | Logs a context-pressure signal and rebuilds the resume brief from the transcript before the conversation is compacted. |
| `Stop` | `stop`, `brief` (async) | Files `Decision:`, `Dead end:`, `Next:`, `Goal:` and `Question:` lines from Claude's last message into the ledger (lines inside code blocks are ignored). Files sentences in which Claude set a rule for itself as proposed decisions and tells you once. When the stop gate fails and the message said the work was done without a command and its result, logs a `false_success` event. Scans the new part of the transcript for refusals, model switches and a model new to the project, and reports them to you. Once per session, when failures plus twice the corrections reach the threshold and no `/reflect` or `/learn` ran, shows you a one-line suggestion. The async `brief` handler refreshes the resume brief at most every two minutes. Never blocks. |
| `SessionEnd` | `session-end` | Finishes the transcript scan, logs a one-line summary (failures, corrections, nodes injected, reflected or not) and rebuilds the brief. |

## Task ledger and resume brief

`.claude/kit/ledger/<branch>.json` (with a readable `<branch>.md` next to it) holds working memory for one line of work. Outside git the branch is `default`. Both folders are gitignored; decisions that should outlive the branch are promoted to `knowledge/decisions/` with `/decide promote`.

| Field | Filled by |
|-------|-----------|
| `goal` (with history) | first substantial prompt, `Goal:` lines, `/decide goal`, `/handoff` |
| `decisions` | `Decision:` lines (proposed), user phrases and AskUserQuestion answers (approved), `/decide` |
| `dead_ends` | `Dead end:` lines, `/decide deadend` |
| `questions` | `Question:` lines, `/handoff` |
| `next` | `Next:` lines, `/handoff` |
| `files` | the transcript (Edit, Write, MultiEdit, NotebookEdit) |

Decision statuses: `proposed`, `approved`, `rejected`, `superseded` (with `superseded_by`). Changing a decision adds a new one and supersedes the old; nothing is edited in place.

The brief (`.claude/kit/briefs/<branch>.md`) is rebuilt from the transcript on PreCompact, SessionEnd and, at most every two minutes, on Stop. It holds, in order: a line telling Claude to check the disk before trusting it, the ledger goal, the original request, the latest request, the open part of the ledger, files touched (up to 30) and as many recent turns as fit. The head may use half of the budget (8,000 characters by default, `ledger.brief_max_chars`); the file list shrinks first, then older turns are dropped with a marker. Tool output and Claude's reasoning are never included; each tool call is one line with its target.

Settings under `ledger` in `config.json`: `enabled`, `capture_user_decisions`, `brief_max_chars`, `compact_inject_chars` (default 3,000) and `stale_days` (default 7) for the new-session pointer.

## Research guard

Configured under `research.protected_paths` in `config.json`, usually by `/experiment setup`. The globs name the evaluation surface: held-out data, test sets, metric code, baseline configs, fixed prompts for LLM evaluation.

| Piece | What it does |
|-------|--------------|
| `pre-tool` hook | Asks the user before any Edit, Write or notebook edit to a protected path, and before shell commands that delete, move, overwrite (`>`, `tee`, `cp` onto it) or edit one in place (`sed -i`). Reading is not affected |
| `runlog.py baseline` | Fingerprints every protected file (SHA-256; files over 64 MB by size and timestamp) into `.claude/kit/research-baseline.json` |
| `runlog.py check` | Lists files changed, added or removed since the baseline; exits 1 if any |
| `runlog.py run --name N -- CMD` | Runs the experiment and appends to `.claude/kit/runs.jsonl`: command, commit (and whether the tree was dirty), seed, exit code, duration, protected fingerprints, changes during the run, metrics parsed from `name: value` lines, JSON lines or `--metrics-file`, and a redacted output tail |
| `runlog.py report` | Markdown table of every run of an experiment, failed ones included |
| `runlog.py find --metric M --value V` | Finds the run behind a reported number; exits 1 when none exists |
| `runlog.py compare A B` | Shows differences in seed, commit, command, protected fingerprints and metrics |

The verifier uses `check`, `find`, `compare` and `report` before accepting research work. Commit `research-baseline.json` and `runs.jsonl` if collaborators should be able to check results; they are not gitignored.

## Second opinion review

`review.py` sends a review packet to a different model through a command you configure:

```json
"second_opinion": {"enabled": true, "command": "codex exec -", "timeout_s": 900, "max_diff_chars": 60000}
```

| Tool | Example command | Input |
|------|-----------------|-------|
| Codex CLI | `codex exec -` | stdin |
| Gemini CLI | `gemini -p "Review the change described in the input and answer in the format it asks for."` | stdin appended to the prompt |
| Claude, another model | `claude -p --model opus` | stdin |
| Anything that wants a file | `mytool --input {prompt_file}` | the packet file |

Check each tool's `--help`; flags change between versions.

The packet contains review instructions, the requirement, the diff since `--base` (or the uncommitted changes, or the last commit), new untracked files, the task ledger's open items and, when research paths are protected, the output of `runlog.py check` and the recent runs. Files that usually hold secrets (`.env*`, keys, certificates, `secrets/`, `credentials*`) are left out, and the whole change is scanned with the kit's secret patterns before anything is sent; a hit stops the review with exit code 4. Packets and answers are saved in `.claude/kit/reviews/` (gitignored).

The reviewer must answer `VERDICT: ACCEPT`, `REJECT` or `ESCALATE` with reasons. Exit codes: 0 accept, 1 reject, 2 escalate or no verdict, 3 not enabled, 4 refused, 5 the command failed or timed out. When enabled, the verifier runs it and treats either REJECT as REJECT and any other disagreement as ESCALATE.

## Council

`council.py` is for judgement where no command can judge: a decision, an approach, a research question, or a review where one second opinion is not enough. It follows the shape of Karpathy's llm-council and adds the kit's rules.

```json
"council": {"enabled": true, "members": [{"name": "codex", "command": "codex exec -"}, {"name": "gemini", "command": "gemini -p \"Answer the request on stdin in full.\""}, {"name": "opus", "command": "claude -p --model opus"}], "chair": "claude -p --model opus", "timeout_s": 900}
```

| Stage | What happens |
|-------|--------------|
| Answer | Every member gets the same packet (the question with its context files, or the review packet `review.py` builds) and answers on its own, all members in parallel |
| Rank | Every member gets all answers behind labels shuffled once per council, its own included and unmarked, and returns `RANKING: B > A > C` with one line per answer; points are Borda-style (first of n earns n-1) |
| Chair | The `chair` command (default: the first member) gets the request, the answers with their authors, the anonymous rankings and the points, and writes the conclusion; in `review` mode it ends with `VERDICT: ACCEPT | REJECT | ESCALATE` |

The record in `.claude/kit/reviews/<stamp>-council.md` keeps every answer, every ranking, the points, a self-preference line when a member ranked its own answer first (the labels were anonymous, so that is either judgement or the bias models show for their own style), and the chair's text. Before anything is sent, the packet and the full change are scanned for secrets; a hit stops it with exit 4. A member that fails is reported and skipped; fewer than two answers ends the council with exit 5. `--dry-run` writes the packet and sends nothing. The council is off by default and needs at least two members; three from two providers is the useful minimum. Agreement is not verification: `/council` says so in its record, and the kit keeps the judge for anything a command can check.

## Guard

`guard.py` holds the checks that do not trust the model, for the ways an agent degrades work without saying so: weakened tests, quietly changed settings, exclusions nobody asked for, refusals absorbed into a summary, a fallback model answering half the session, and slower or worse work under some framing of the task. Every check is mechanical, reads what the model cannot rewrite (the diff, the transcript, your own judge command), and applies whichever model or person did the work.

| Check | Reads | Reports |
|-------|-------|---------|
| `guard.py diff [--base REV]` | the diff, uncommitted changes and new files | `assert-removed`, `test-skipped`, `tolerance-changed` (with direction), `config-changed` (hyperparameters and config files, old and new value), `optimisation-removed` (caching, compiled or fused paths, loaders), `exclusion-added` (filters, drops and protected-data rules), `test-code-removed` |
| `guard.py transcript [PATH]` | the Claude Code transcript | models used per turn, model switches with timestamps, `stop_reason: refusal` with the request that preceded it, sentences in which the agent set a rule for itself |
| `guard.py ab --task F --judge CMD` | nothing from the model: each run starts from a clean worktree of `HEAD` and is judged by your command | pass rate per arm with a score interval on the difference, timeouts, turns, minutes, cost, which models answered, judge metrics |
| `guard.py bestof --task F --judge CMD` | a judge run on a clean worktree of `HEAD` first (it must fail, or print metrics to beat; a judge that cannot start stops the run); then one attempt, and N-1 more with `escalate_agent` only if the first failed (`--all` runs every attempt); before judging, the worktree's `HEAD` and index are pinned back to the start commit, protected files (test folders, test files and test-runner config by default, `--protect` adds more, at any depth) are restored and planted files under them deleted whatever `.gitignore` says, the shared `.git/config` is restored if the attempt changed it, and git hooks never run under the harness; `scan_diff` on each candidate | per attempt: judge result, whether it beats the `HEAD` metric, weakened (restored files or REJECT-level diff findings, disqualifying), escalated, seconds, turns, cost, models, change size, metrics; `winner.patch` and `report.md` under `.claude/kit/bestof/<name>/` (gitignored); a summary row in `.claude/kit/bestof.jsonl`. Rounds above one feed the top `k` attempts (ranked by passed, not weakened, metrics, fewer findings, smaller patch) to new attempts as diff plus judge output, never the attempts' own summaries |
| `guard.py skills` | every `SKILL.md`, Markdown command or agent file, plugin `hooks.json`, and bundled script or config file (`.sh`, `.ps1`, `.py`, `.js`, `.ts`, `.json`, `.yaml`) under the project's and the user's `.claude`, and under `~/.claude/plugins` including its `scripts` and `bin` folders; the walk skips dependency folders and stops at a three-second budget | per file: ACT findings (a download piped to a shell, decode-and-run droppers, data sent to a host, the `.env` file sent anywhere, credential reads, instruction override, invisible characters including the Unicode Tags block, decoded) and REVIEW findings (a plain `.env` read, encoded blobs, run-time fetches, elevated permissions, persistence, destructive commands, oversized files scanned only at the ends); negated advice ("never read .env") is skipped; `ack` records a reviewed version; the session-start hook scans when files change and reports ACT findings once |
| `guard.py canary run` / `compare` | `.claude/kit/canaries.md` (prompts with `Judge:`, `Expect:`, `Files:` graders), run in clean worktrees, with a fingerprint of `CLAUDE.md`, rules, skills, agents, hooks, settings and knowledge | per probe: score (mean over runs), PASS or FAIL against `guard.canary.threshold` (default 1.0, as in Claude Code's plugin evals), timeouts, turns, models; `compare` gives REGRESSION, WORSE, SAME, IMPROVED, NEW or GONE per probe, the context files that differ, and whether the model changed |

A model new to the project is noticed by the Stop hook (the model that answered most of the session's turns, ignoring non-Claude ids such as synthetic placeholders and one-turn fallbacks; models seen are kept in `.claude/kit/state/models.json`; the first record is silent) and reported once with the suggestion to run a bare and a normal canary set. Lessons carry `kind: fact` (project knowledge no model could know) or `kind: steering` (compensates for a model weakness); `kg.py lessons --kind steering` lists the ones `/curate` re-examines on a model change, with how often each was recalled. Facts are never ejection candidates for that reason.

The canary gate is how the kit's own learning loop is kept from regressing (constitution C17): `/curate` runs a set before and after it applies changes, and a probe that passed before and fails now reverts the change unless the user records a decision to keep it. Sets are saved in `.claude/kit/canary-runs.jsonl` with a header row per set (fingerprint, per-file digests, agent, commit) and one row per run. `compare` picks, by default, the latest set and the most recent earlier set with a different fingerprint and the same `--bare` setting. Each probe's score is the mean over its runs, and a set passes a probe when the score reaches the threshold; with three runs that means all three pass (pass^3 in benchmark terms, the right measure for an agent that has to be reliable rather than lucky). A probe that passed before and failed exactly one run since is reported as RETEST rather than REGRESSION, with exit code 3: a probe that passes 90% of the time fails at least one of three runs 27% of the time, so one failure is noise until `canary run --only <probe> --runs 6` and a second compare say otherwise. Two or more failures are a regression. `--bare` appends Claude Code's `--bare` flag, which drops hooks, skills, plugins, MCP servers and `CLAUDE.md`, so a bare set against a normal set shows what the project context is buying, probe by probe.

The optional stop gate (`guard.stop_gate`, off by default) runs `verify.fast` on `Stop` when the tree has changes; a failure returns `decision: block` with the output and the instruction not to weaken the check, for at most `guard.stop_gate_max_attempts` tries per session (default 3), after which the stop is allowed and the failure is in the signals log. A blocked stop whose message claimed the work was done ("all tests pass", "this is fixed") as a plain statement, without a command and its exit status, is also logged as `false_success` when the check actually ran and failed (a check that timed out or could not start proves nothing); it needs no self-rating from the model, and `/curate` reads the count as a reason for a stronger check before "done". The kit never asks the model to rate its own confidence: stated confidence predicts success poorly in every published measurement, and a number that looks like evidence is worse than none. Where an agent writes a `Confidence: N%` line on its own in a judged run (`ab`, `bestof`, `canary`), the values are kept, and once thirty judged attempts of that tool, across its saved runs, carry one, the report shows them against the pass rate with the base-rate Brier score for scale; it gates nothing.

Hooks use the same code. On `Stop`, a sentence like "by default I'll leave out the demographic fields" in Claude's last message becomes a proposed decision in the task ledger (`Self-imposed rule (not in the requirement): ...`) and a one-line message to you; the verifier treats work that relies on a proposed decision as ESCALATE. The transcript is scanned from where the last scan stopped, so a refusal or a model switch is reported in the same turn it happens and never twice. `SessionEnd` finishes the scan and logs it. Settings: `guard.self_rule_detection`, `guard.report_refusals`, `guard.ab.agent`, `guard.ab.framing`, `guard.ab.timeout_s`, `guard.ab.runs`.

The framing test is the recipe from the public debate about whether Claude does worse on work that trains other models, made repeatable: the same task plain and with a framing line, several runs each, a time limit so over-caution shows up as timeouts, logs of turns, time, cost and the model that answered, and a judge that is your test rather than the agent's summary. `guard.ab.agent` defaults to Claude Code headless (`claude -p --output-format json --permission-mode acceptEdits --max-turns 50`; add `--max-budget-usd` to cap spend, `--bare` to run without hooks, skills, plugins, MCP servers and `CLAUDE.md`). Any command that reads a prompt on stdin works, so the same harness compares Claude with Codex CLI, Gemini CLI or a local model behind a CLI, on your task, with your judge. The interval is Newcombe's score interval, which stays honest at five or ten runs; it does not make a small sample large.

What the guard does not do: it does not change how any model is prompted, and it does not try to talk a model out of its training. It makes behaviour visible and measurable, and leaves the choice of model, and the acceptance of any exclusion, to you (constitution C15 and C16).

## Design loop

Design has no test command, so `/design-loop` runs the loop that gets good results from agents in practice and keeps the kit's rules around it: a brief with six to twelve references (adjectives do little), three mockups on one page before the real build, a bar written as a number, a ban list for the patterns every model reaches for (checked by a grep, not by taste, where it can be), a build without motion, and a round scored by the `design-judge` agent, which starts with no memory of the build and never reads the builder's reasoning. Each round is appended to `design/rounds.md` with its score, the judge's top three fixes, time and cost; the loop stops when the bar is met twice, when the budget is spent, or when two rounds do not move the score. Motion comes last, from reference videos. A model judge is evidence, not acceptance (C4): the user picks the round that ships, and scores from different models are not compared.

## Upkeep

`upkeep.py` watches two things that go stale quietly: the kit itself, and the outside tools a project depends on.

```json
"upkeep": {"mode": "notify", "interval_days": 7, "source": "ENIGMA-KUN/claude-project-kit", "stale_days": 270}
```

| Mode | Background check | Kit updates |
|------|------------------|-------------|
| `notify` (default) | at most once per `interval_days`, started detached by `session-start` | reported once at the next session start, installed when you run `upkeep.py update` or approve it in `/upkeep` |
| `auto` | same | new minor and patch releases are installed by the background check; a new major version still waits for you |
| `off` | none | only when you run the commands |

The background check never runs when `CLAUDE_KIT_UPKEEP=off` or `CI` is set. It adds no time to session start: the hook reads the cached result and, when the check is due, starts `upkeep.py auto` as a detached process. A finding is shown once, as a message to you and a line for Claude; the same finding is not repeated in later sessions.

Kit version: the latest GitHub release of `source` (falling back to the highest `vX.Y.Z` tag) is compared with `KIT_VERSION` in the installed `kg.py`. `upkeep.py update` downloads that release from codeload.github.com, unpacks only `install.py`, `CHANGELOG.md` and `template/` into a temp folder (rejecting absolute paths, `..` and links), prints the changelog entries since your version, asks, and runs the release's installer. Kit files are backed up to `.claude/kit/backup/<timestamp>/`; files you own go to `.claude/kit/incoming/` as usual. `--from <checkout>` installs from a local copy instead, `--ref <tag or branch>` picks another version, `--dry-run` stops before installing. Point `source` at a fork to update from your own reviewed copy.

Watchlist: `.claude/kit/watchlist.json` (commit it so the team watches the same tools). Each entry names a tool, its role in the project, where to look (`github`, `pypi`, `npm`, `hf`), optionally the version you pin and the license you expect, and alternatives as `OWNER/REPO`.

| Flag | Level | Condition |
|------|-------|-----------|
| `archived` | ACT | GitHub repository archived or disabled, or Hugging Face model disabled |
| `deprecated` | ACT | npm marks the package deprecated |
| `license` | ACT | SPDX id differs from the expected one (the entry's `license`, else the first one seen) |
| `moved` | ACT | the repository now answers under another name |
| `stale` | REVIEW | no commits for `stale_days` |
| `update` | UPDATE | the latest release is newer than `pinned` |
| `release` | UPDATE | a new release since the last check (no pin set) |
| `error` | ERROR | the source could not be reached, usually GitHub's limit of 60 unauthenticated requests an hour |

For tools at ACT or REVIEW, every listed alternative is checked the same way, so an inactive project is never offered as the replacement. `upkeep.py probe OWNER/REPO ...` runs that check on any repository, which `/upkeep` uses to compare candidates it found. `watch ack` accepts a license change or a rename after you have reviewed it. `watch preset research` adds a starting stack for research agents; the kit repository re-checks every preset entry weekly in CI, so a preset that goes stale fails the build.

Requests: `api.github.com`, `codeload.github.com`, and `pypi.org`, `registry.npmjs.org` or `huggingface.co` for watched packages. They carry repository and package names only. `GITHUB_TOKEN` or `GH_TOKEN`, when set, is sent to `api.github.com` alone. Results stay in `.claude/kit/state/upkeep/` (gitignored).

## Retrieval

Queries in a coding session are lexical: error strings, commands, file and function names. BM25 handles those well with no embedding service. Each node is indexed with weights: title x3, trigger x3, tags x2, description x2, rule x2, paths and body x1.

Settings in `.claude/kit/config.json` under `retrieval`:

| Key | Default | Meaning |
|-----|---------|---------|
| `enabled` | `true` | Turn per-prompt injection off without removing the hook |
| `max_nodes` | `3` | Upper bound per prompt |
| `min_score` | `3.0` | BM25 score floor; raise it if injections feel noisy |
| `min_terms` | `2` | Distinct query terms a node must match |

Only `status: active` nodes are served. Candidates and proposals never reach a session until approved.

## Signals

`.claude/kit/signals/events.jsonl`, one JSON object per line, local and gitignored.

| event | category | fields |
|-------|----------|--------|
| `tool_failure` | syntactic or procedural | `tool`, `key`, `text` (command or file, then error excerpt) |
| `correction` | semantic | `text` (prompt excerpt) |
| `interrupt` | semantic | `tool` |
| `guard` | alignment | `tool`, `text` (reason) |
| `compact` | performance | `trigger` |
| `injected` | | `nodes` |
| `decision` | | `source` (`markers` or `ask`), `ids` |
| `second_opinion` | | `verdict` (ACCEPT, REJECT, ESCALATE, NONE, refused, timeout) |
| `session_start`, `session_end` | | counts |

All text is passed through the secret patterns before it is written. `kg.py signals` aggregates the window: events by kind, top failure patterns with session counts, recent corrections, and per-lesson injection counts against recurrences of the lesson's `trigger` words since the lesson was created.

## Proposal lifecycle

```
/reflect or curator  -->  knowledge/_inbox/<date>-<slug>.md  (status: proposed, times_proposed: 1)
       |                                   |
       |   seen again                      |  /curate presents it with evidence
       +--> times_proposed += 1            v
                                 accepted | rejected (reason kept) | deferred (date)
                                 at times_proposed >= 3 a decision is required
```

Each proposal names its `target` file, its `control` level and its `scope`. `scope: kit` proposals are copied to `FEEDBACK.md` in the kit folder so the template improves across projects.

## Control ladder

When a problem recurs, the curator proposes the strongest control that can catch it:

1. Test, type or lint rule
2. Hook
3. Skill
4. Path-scoped rule (`.claude/rules/*.md` with `paths:`)
5. Knowledge node
6. Line in `CLAUDE.md`

Prose is the last resort because it is the only control that has to be remembered.

## Maturity levels

`kg.py doctor` estimates where the project stands, following the context engineering guide:

| Level | Meaning | What the kit checks |
|-------|---------|---------------------|
| 0 | No configuration | no `CLAUDE.md` |
| 1 | Flat config | `CLAUDE.md` exists |
| 2 | Structured | three or more sections, at most 200 lines |
| 3 | Modular | path-scoped rules or five or more active nodes |
| 4 | Measured | three or more canaries (with graders, so `guard.py canary run` can score them) and signals being recorded |
| 5 | Engineered | `/curate` in the last 30 days and an audit report on file |

## Limits

- Retrieval is lexical. A question phrased with none of a node's words will miss it; good `trigger` and `tags` fields matter.
- Signals are per machine. Teams that want cross-developer analysis need to export them deliberately.
- Correction detection is a regex. It misses polite corrections and sometimes flags an instruction that starts with "don't". The cost of a false positive is one log line and a gentle suggestion.
- Decision capture is pattern-based too. User phrases are filed only for explicit forms ("let's go with", "use X instead of Y", "stick with"); Claude's choices are filed only when it writes a `Decision:` line, which the `CLAUDE.md` rule asks for but cannot force. `/decide review` is where you catch what was missed or misread.
- The brief parser reads Claude Code's transcript format as of late 2026 (one JSON object per line with `type`, `message.content` blocks and `toolUseResult`). A format change makes the brief thinner, never breaks the session: the ledger itself does not depend on the transcript.
- The hooks were tested with recorded event payloads and the exact `settings.json` command strings; run `/kit-init` and watch the first sessions to confirm they fire in your Claude Code version (`kg.py signals --days 1` shows what was recorded).
- Nothing here proves a lesson improved outcomes. The injection and recurrence counts are there so you can check.
- Self-rule detection is a regex over Claude's prose. It flags sentences such as "by default I'll leave out X" or "I've added a protected-fields rule", and it can also flag a quotation or a sentence about someone else's rule. The cost of a false positive is one proposed decision to reject. The diff scan is lexical too: a renamed tolerance or an exclusion written in an unusual way is missed, which is why the verifier still reads the diff.
- The canary suite tells working from broken; it cannot rank phrasings. Three runs per probe on three to five probes give a "clear winner" between identical variants of a rule in a large share of searches (a reviewer's simulation put it at 26 to 81%), and telling a line that lifts one probe from 70% to 90% apart from one that does nothing needs about sixty runs per variant. Do not use the suite to pick among rewrites of a `CLAUDE.md` line; use it to catch the rewrite that breaks something.
- Canaries measure what their graders can check. A probe with only a `Pass:` line is listed as manual and never scored; a weak grader (a regex that any answer matches) makes a probe pass forever. `/audit` is where to tighten them. Runs cost tokens: three runs per probe per set is the floor, and sets should be run on committed context, since each worktree starts from `HEAD`.
- Best-of is only as good as its judge. A test that passes on `HEAD`, a flaky test, or a judge the attempts can influence through a file outside `--protect` turns N attempts into N chances to be fooled; run the judge on `HEAD` first and expect it to fail. The aggregation round sends earlier attempts' diffs to the next attempts, so it costs context as well as sessions.
- The skill scan is lexical. It catches the common shapes (a download piped to a shell, a POST with data, a credential path next to a read verb, "ignore previous instructions", invisible characters) and misses an instruction written another way, which is why a flagged or borrowed skill is read by a person before use, not just scanned.
- The framing test measures one agent command on one task. It cannot tell over-caution from a genuinely harder prompt, and five runs give wide intervals; it tells you whether a difference is outside chance at that sample size, not why.
- Upkeep reads activity, releases and license ids, not quality. A busy repository can still be the wrong tool, and a quiet one can be finished rather than abandoned; `/upkeep` puts those calls to you. The kit download is trusted on GitHub's TLS and the source repository, with no separate signature: use a fork as `source` if you want to review releases before they reach your projects.
