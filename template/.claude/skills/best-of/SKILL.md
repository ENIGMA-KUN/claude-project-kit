---
name: best-of
description: Spend more compute on a task that a command can judge. Runs the task several times in clean worktrees, judges each attempt with the project's own test, discards attempts that weakened a check, and keeps the best passing patch; later rounds can aggregate the best attempts. Use for a hard, well-specified change with a reliable test, when one attempt failed, or when the user asks for several attempts or more compute.
argument-hint: "<task file or text> --judge <command> [--n 4] [--rounds 2]"
disable-model-invocation: true
effort: medium
---

# Best of N

Arguments: `$ARGUMENTS`

One attempt at a hard task is one sample. Sampling several and keeping the one that passes a real check is the most reliable way to turn more compute into a better result, and it needs no trust in any attempt's own account of itself: every attempt is judged by the project's test, in a clean worktree, with the test files restored from `HEAD` first so no attempt can pass by editing them. This works only when a command can tell right from wrong; without a judge it is just N opinions.

Commands write `python`; use the interpreter from `.claude/kit/config.json` if it differs.

## 1. Write the task and the judge

- The task as a file (`task.md`): what to change, in the words a developer would use, with the acceptance test named. Commit the starting state; every attempt starts from `HEAD`.
- The judge: a command that exits 0 when the change is acceptable, ideally the project's own tests for that change (`pytest -q tests/test_limiter.py`), with a metric line if there is one to maximise (`speedup: 1.4`). If no such test exists, write it first, commit it, and name it in the task. A judge that passes on an empty change is useless: run it on `HEAD` once and make sure it fails.
- `--protect` adds to what the attempts must not change (default: test folders and test files at any depth, `conftest.py`, and test-runner config such as `pytest.ini`, `setup.cfg`, `tox.ini`, `jest.config.*`). The judge's own file belongs there if it is not a test file, and so does `pyproject.toml` when the judge reads its `[tool.pytest]` section, since that file is not protected by default (attempts often need to edit it).
- The judge's metrics are read from its output, last line wins; have the judge print the number itself after the code under test has finished, so that code cannot print a winning number.
- The run starts by judging the unchanged code. A judge that passes on `HEAD` and prints no metric stops the run (it cannot tell a change from none); a metric judge sets the baseline every attempt must beat.

## 2. Run

```
python .claude/kit/guard.py bestof --task task.md --judge "<command>" --n 4 --timeout 1200
```

Show the settings line first (`--dry-run` prints it without running). One attempt runs first; if it passes, that is the result and nothing more is spent. If it fails, the remaining attempts run (three in total by default) with `guard.bestof.escalate_agent`, the same Claude Code command at `--effort high` unless the user changed it; `--escalate-agent` overrides it for one run, for example to step to another model. The gain from more samples flattens quickly, and each attempt is a full headless session, so raise `--n` only with a reason. `--all` runs every attempt even when the first passes (for a metric to maximise). `--rounds 2` adds an aggregation round after Recursive Self-Aggregation: each new attempt sees the top `k` earlier attempts (diff and judge output) and is asked to combine what worked. By default the second round runs only when nothing passed in the first; `--refine` runs it anyway to improve on a passing attempt.

## 3. Read the report

`.claude/kit/bestof/<name>/report.md` lists every attempt: judge result, whether it weakened a check (removed assertions, skipped tests, edited protected files: these are disqualified even when the judge passed), whether it was an escalated attempt, seconds, turns, cost, size of the change, metrics. `winner.patch` is the best passing attempt that beats the `HEAD` baseline.

- Apply it only when the user says so: `git apply .claude/kit/bestof/<name>/winner.patch`, then run the judge again in the working tree and show the result.
- No winner: read the judge output of the attempts before spending more. The task may be under-specified, the judge too strict or flaky, or the change too large for one session. Splitting the task or fixing the judge usually beats a bigger N.
- Report the cost line. Best-of is the expensive path; say so when suggesting it. Attempts run one after another, so the wall clock is up to N times the time limit; add `--max-budget-usd` to the agent command when spend must be capped per attempt.

## When not to use it

Tasks without a reliable mechanical judge (design, writing, exploratory work), tasks with side effects outside the worktree (deploys, migrations against shared databases, anything that sends messages), and tasks where the judge can be gamed by a change the diff scan would not see. For those, the verifier and a second opinion are the right checks.
