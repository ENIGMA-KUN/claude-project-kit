---
name: curate
description: Meta loop for the project's Claude setup. Mines friction signals, stale knowledge and pending proposals, drafts evidence-backed changes at the right control level, checks them against the constitution, and applies only what the user approves. Run about weekly or when the session-start note says it is due.
argument-hint: "[--days N]"
disable-model-invocation: true
effort: high
---

# Curate the setup

Arguments: `$ARGUMENTS` (default window: 14 days).

The inner loop catches problems during a task. This loop changes the system so the same problem stops happening. It closes only through the user's decisions: you propose, they approve (constitution C1). A curator that writes reports nobody acts on is an open loop, so keep the batch small and every item decidable.

Commands write `python`; use the interpreter from `.claude/kit/config.json` if it differs.

## 1. Gather (delegate to keep your context clean)

Start the `curator` agent with this brief: "Analyse the last N days of signals and the knowledge graph; write proposals to knowledge/_inbox/ per your instructions; return a summary table." While it works, or if subagents are unavailable, the inputs are:

```
python .claude/kit/kg.py signals --days N
python .claude/kit/kg.py validate
python .claude/kit/kg.py stale
python .claude/kit/kg.py doctor
```

`false_success` events in the signals (the stop gate failed while the message said the work was done) are evidence about the reports, not the code: a cluster of them is a reason to propose a stronger check before "done" (a test in `verify.fast`, the stop gate, the verifier), not a reason to add prose about being careful.

plus every `knowledge/_inbox/*.md` with `status: proposed`.

Also read Claude Code's own auto memory for this project, if it exists: `~/.claude/projects/<project folder, non-alphanumerics replaced by ->/memory/MEMORY.md` and its topic files. Those notes are per machine and unreviewed. A fact there that the whole team should have (a convention, a gotcha, a decision with its reason) becomes a proposal for a knowledge node with `source: auto memory, <date>` and `status: candidate`; nothing is copied without the user's yes (constitution C8).

## 2. Check what the agent produced

Read each new or updated proposal. Reject on sight any that:

- has no evidence (event keys, excerpts, session dates, or a failing command),
- targets `.claude/constitution.md`,
- would add a line to CLAUDE.md that a test, lint rule or hook could enforce instead,
- duplicates or contradicts an active node or rule without saying which should win.

Run the constitution check yourself: read `.claude/constitution.md` and confirm each proposal violates no invariant. Run a conflict check: grep `CLAUDE.md` and `.claude/rules/` for rules on the same topic.

## 3. Apply suppression

If a proposal has `times_proposed` of 3 or more, it must be decided today: accept, reject with a written reason, or defer with a date. Silent repetition is the open-loop failure.

## 4. Present a decision batch

Use AskUserQuestion, at most four questions per call, one proposal per question, most impactful first. Each question states: the change in one line, the evidence in one line, the control level, and the target file. Options: "Apply", "Apply as candidate only" (knowledge nodes), "Reject", "Defer".

Also present, as one multi-select question, ejection candidates from the agent's report: active lessons never injected in the window with no recurrences, nodes stale past review, rules that no session touched. Options per item: keep (bump `review_by`), update, archive.

When the signals show a `model_new` event in the window (a model that had not answered in this project before), add the hobbling check: `python .claude/kit/kg.py lessons --kind steering` lists the lessons that compensate for a model weakness, and `python .claude/kit/guard.py canary compare --before <bare set> --after <normal set>` (after `canary run --bare` and `canary run` on the new model) shows what the context buys per probe. A steering lesson whose canary passes bare as well as with context is dead weight for this model: propose archiving it (C9, archive, never delete). The bar before proposing: the probe passed bare in two bare sets on the same model id, or in at least five bare runs, and the compare shows no WORSE verdict on it; the proposal says the canary stays in `canaries.md` and the lesson can be reactivated. A `Lesson:` line in the canary ties the probe to the lesson, so `canary list` shows which probe speaks for which rule. `fact` lessons are not candidates on a model change; the model did not learn the project's facts by getting smarter.

## 5. Apply accepted changes

- Knowledge nodes: write or edit, set `updated`, then build and validate.
- CLAUDE.md or rules: apply the exact text from the proposal. Keep CLAUDE.md under 150 lines; if it would go over, move something to a path-scoped rule or archive a dormant line into `.claude/CLAUDE-archive.md` with date and reason.
- Skills, hooks, tests, lint config: make the change, then run the relevant verification command from `config.json` and show its result.
- Mark each proposal `status: accepted`, `rejected` (with the reason in its Decision section) or `deferred` (with a date). Keep the files: rejected proposals are evidence for later rounds.
- Proposals with `scope: kit` describe improvements to the kit template itself. Append them to `<kit_home>/FEEDBACK.md` if `kit_home` is set in config, otherwise to `.claude/kit/kit-feedback.md`.

## 5b. The regression gate (constitution C17)

A change that was applied to always-on context (CLAUDE.md, `.claude/rules/`, skills, agents, hooks, settings) must prove it did not make things worse before the round closes:

1. If no canary set exists for the context as it was before this round, say so; from now on run `python .claude/kit/guard.py canary run --name before-<date>` at the start of each round, before applying anything.
2. After applying the accepted changes, commit them (the runs use `HEAD`), then `python .claude/kit/guard.py canary run --name after-<date>` and `python .claude/kit/guard.py canary compare`.
3. A REGRESSION (a canary that passed before and fails now) reverts the change that caused it, unless the user records a decision to keep it (`/decide`). A WORSE result that is still above the threshold is reported, not acted on. If the report says the model changed between the two sets, the comparison settles nothing about the context change; say so.
4. Each accepted lesson gets a canary, so the suite grows from real failures (Anthropic's eval guidance: regression evals come from capability failures that were fixed). Draft it with the lesson's trigger as the prompt and the strongest grader available: the test or lint rule that now catches the mistake, a grep for the wrong pattern, or a file that must exist. Append it to `.claude/kit/canaries.md`.

Canary runs cost tokens (each run is a headless session). Three runs per canary is the floor; a probe that sits at 100% for months can drop to one run.

## 6. Self-consistency

Compare what the setup claims with what is true: commands in CLAUDE.md exist in the manifests, paths in the context index exist, the doctor's maturity level matches what CLAUDE.md implies. Fix mismatches (with approval) or file proposals.

## 7. Close the round

```
python .claude/kit/kg.py build
python .claude/kit/kg.py validate
python .claude/kit/kg.py log "curate: <a> accepted, <r> rejected, <d> deferred, <e> archived"
python .claude/kit/kg.py mark-curated
```

Report: decisions made, files changed, verification results, and the one metric to watch next round (for example "pattern X: 9 failures this window; check it drops after the new hook").
