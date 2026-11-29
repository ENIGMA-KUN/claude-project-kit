# Changelog

All notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

## [1.4.0] - 2026-11-29

### Added

- `guard.py`, the checks that do not trust the model. `guard.py diff` lists removed assertions, skipped tests, changed tolerances with their direction, hyperparameter and config changes with old and new values, removed caching or speed-ups, and new exclusions or protected-data rules in a change. `guard.py transcript` lists the models that answered, model switches, refusals and sentences in which the agent set a rule for itself.
- The framing test, `guard.py ab`: the same task plain and framed, N runs each from a clean git worktree, judged by your own command with a time limit. Reports pass rate per arm with a score interval on the difference, timeouts, turns, minutes, cost, judge metrics and which models answered. Any agent that reads a prompt on stdin works, so the same harness compares models.
- Stop hook: a sentence in Claude's last message that sets a rule for itself becomes a proposed decision in the task ledger and a one-line message to the user; refusals and model switches are read from the transcript and reported in the same turn, never twice.
- The verifier runs `guard.py diff` and `guard.py transcript` before every verdict; uncovered weakened checks and exclusions are REJECT, uncovered config changes, refusals and model switches are ESCALATE.
- `/experiment ab` and `/experiment scan` sections; `guard` settings in config.
- Constitution invariants C15 (no self-imposed rules) and C16 (behaviour is measured).
- A line in the template `CLAUDE.md` working loop: never add a filter, exclusion, default, skipped check or changed setting the task did not ask for; name every such change and every refused step in the final message.
- The regression gate for self-improvement: canaries in `.claude/kit/canaries.md` now carry graders (`Judge:` command, `Expect:` regex, `Files:` glob). `guard.py canary run` executes them in clean worktrees with a fingerprint of all always-on context; `guard.py canary compare` scores a set against the last set on a different context and reports REGRESSION, WORSE, SAME or IMPROVED per probe, the context files that differ, and whether the model changed. `--bare` runs the no-context baseline.
- `/curate` runs the gate after applying changes and writes a canary for every promoted lesson; `/audit` measures canaries with and without the context; `/kit-init` writes graders into the first canaries; the verifier escalates context changes that come without a comparison. Constitution C17 (promotion needs evals).
- Optional stop gate (`guard.stop_gate`): `verify.fast` must pass before Claude can stop with changes on disk, up to three attempts, with an instruction not to weaken the check.
- `/curate` reads Claude Code's auto memory for this project and proposes team-worthy facts as candidate nodes.
- README: a map from Anthropic's published guidance (best practices, context engineering, evals, skills and plugin evals, memory) to the kit pieces that implement it, and FAQ entries on model regressions and on Fable and Mythos access.

## [1.3.0] - 2026-11-27

### Added

- `upkeep.py` and the `/upkeep` skill. The kit compares itself with the latest release of its source repository (or a fork) and installs updates after showing the changelog since your version, backing up every kit file it replaces.
- Tool watchlist in `.claude/kit/watchlist.json`: outside tools the project depends on are flagged when they are archived, deprecated, renamed, relicensed, inactive for 270 days, or behind the version you pin. The alternatives listed for a flagged tool are checked the same way.
- `upkeep.py watch preset research`, a starting research-agent stack (metasearch, crawlers, PDF parsers, agent loops, model runtimes, a benchmark), and `upkeep.py probe` to compare candidate replacements.
- A background check, at most once a week, started detached by the session-start hook. Findings are reported once. Modes: `notify` (default), `auto` (also installs minor and patch releases, never a major one) and `off`.
- A weekly CI job in this repository that re-checks every preset entry and its alternatives.
- Constitution invariant C14 (updates are reviewed).
- `kg.py doctor` reports the upkeep mode, the last check and an available kit update.

### Changed

- Usage logging counts `/decide`, `/experiment`, `/second-opinion` and `/upkeep` as kit commands.
- The README and FAQ describe the one network use (the update check) and how to turn it off.

## [1.2.0] - 2026-11-27

### Added

- Research-integrity guard: `research.protected_paths` in config, a pre-tool check that asks before protected evaluation data, test sets, metric code or baselines are edited, moved, overwritten or deleted, and `runlog.py` to fingerprint them and log every experiment run with seed, commit, data fingerprints and metrics.
- `/experiment` skill to set up the guard, run and report experiments, and trace every reported number to a logged run.
- Optional second opinion from a different model: `review.py` and the `/second-opinion` skill send a secret-scanned review packet to a command you configure and record its verdict. Off by default.
- The verifier checks research integrity and, when enabled, includes the second opinion; either REJECT rejects.
- Constitution invariants C12 (evaluation is fixed) and C13 (second opinion is opt-in).
- `kg.py doctor` reports the research guard and second-opinion status.

## [1.1.0] - 2026-11-22

### Added

- Claude Code plugin and marketplace manifests: `/plugin install project-kit --marketplace ENIGMA-KUN/claude-project-kit`, then `/project-kit:adopt` in any project.
- Task ledger per git branch (`ledger.py`): goal, decisions with status, dead ends, open questions and next step, put back into context after compaction and offered after `/clear`.
- Resume brief built from the session transcript on PreCompact, Stop and SessionEnd.
- Automatic decision capture from `Decision:` lines, user phrases such as "let's go with", and AskUserQuestion answers.
- `/decide` skill to record, review, approve, change and promote decisions.
- The verifier checks work against approved decisions and recorded dead ends; the curator looks for dead ends repeated across tasks.
- `/kit-init` support for non-code folders (papers, docs, research notes, data analysis).
- Open-source files: contributing guide, code of conduct, security policy, issue forms, pull request template.

### Changed

- The sample knowledge graph in the README is an SVG, readable in GitHub's light and dark themes.
- `kg.py mermaid` sets an explicit text colour so exported graphs stay readable in dark themes.
- The installer adds any missing `.gitignore` entries on upgrade, not only on first install.

## [1.0.0] - 2026-11-21

### Added

- Adaptive `/kit-init`, knowledge graph engine (`kg.py`) with BM25 search, validation, drift and staleness checks.
- Hooks for knowledge recall, correction and failure logging, the three-failure loop budget, destructive command and secret guards.
- Skills: `/learn`, `/reflect`, `/curate`, `/handoff`, `/loop-contract`, `/audit`, `recall`. Agents: `verifier`, `curator`.
- Constitution, installer for Windows, macOS and Linux, sample project, end-to-end smoke test.
