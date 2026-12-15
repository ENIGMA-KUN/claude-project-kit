---
name: design-loop
description: Run visual or interactive design work (a landing page, a screen, a slide, a chart, an animation) in judged rounds until it reaches a bar the user set. References instead of adjectives, mockups before the real build, a numeric bar scored by a judge that did not build the work, a ban list for patterns that make pages look machine-made, specific feedback, motion last. Use when the user asks for design work, for something that has to look good, or for round-based polish of anything visual.
argument-hint: "<what to design> [--bar 9/10] [--rounds 4] [--hours 2]"
disable-model-invocation: true
effort: high
---

# Design loop

Arguments: `$ARGUMENTS`

Code has tests; design has none, so the kit's usual judge (a command that exits 0) does not exist here. The next best thing is the loop designers who get good results from agents actually run: strong references and a short brief, a target before the build, a bar written as a number, a judge that did not build the work, a ban list for the patterns every model reaches for, specific feedback, and motion only after the still design is right. Each round is logged like an experiment, and the user is the final judge; a model's score is evidence, never acceptance (constitution C4).

Commands write `python`; use the interpreter from `.claude/kit/config.json` if it differs.

## 1. Brief, in a file

Write `design/brief.md` (create the folder) with:

- What it is, who it is for, and how it should feel, in three lines. Adjectives do little; the references do the work.
- References: six to twelve. Screenshots the user supplies, URLs the agent can open, an existing product to study, a reference folder. Save copies under `design/references/`. Ask for references before writing anything else; without them, stop and ask.
- The bar, as a number the judge will score against (default 9 out of 10), and the budget: rounds (default 4), wall-clock hours, and whether the user wants to be asked between rounds. The loop never extends its own budget.
- The ban list: `design/banned.md`, started from the list below and grown from what the user rejects. One pattern alone is a choice; several on one page are the machine-made look.
- Done means: the judge's score meets the bar in two consecutive rounds, or the budget is spent and the user picks the best round.

Starter ban list: beige or lavender gradient backgrounds, a hero with a blurred gradient blob, three identical cards in a row with icons, emoji as bullets, placeholder copy ("Lorem", "Your Company"), display fonts chosen at random, every section centred, uniform 16 px spacing everywhere, purple-to-blue buttons, stock-photo people, a feature grid with the same six icons, a fake testimonial carousel. Add the user's own.

## 2. Target first

Before the real build, three mockups of the main screen on one HTML page, no motion, each a different direction drawn from the references, plus a narrow-screen view of each. Ask the user to pick one or to combine; record the choice as `Decision: direction <n>, because <reason>` so it survives context resets. Mockups are cheap to change; the built product is not.

## 3. Build still, then check mechanically

Build the chosen direction without animation. Before any judge sees it, run the checks that need no judgement:

- The ban list as a search: `grep -n -i -f design/banned.grep <html and css files>` where `design/banned.grep` holds one regex per banned pattern (font names, colour values, class names). Any hit is fixed or defended in the round note.
- The project's own tools when present: a linter for CSS, an accessibility checker, a link checker, the build. `python .claude/kit/guard.py diff` for anything outside the design that changed.

## 4. The judge round

Hand the round to the `design-judge` agent with the brief, the references, the ban list and the rendered pages (screenshots if a tool can take them, otherwise the HTML and CSS). The judge starts with no memory of how the page was built and never reads the builder's reasoning; the builder never scores itself, because self-scores run high by every measurement there is. The judge returns a score out of 10, a rubric table with evidence, the ban-list count, and the three changes with the largest expected gain, each named by element, property and value.

For the final round, or when the user asks, add a judge from a different model: `/second-opinion` with `design/brief.md` as the requirement, when it is enabled. Scores from different models are not comparable; the bar is met per judge.

## 5. Rounds

Append to `design/rounds.md` after every round: round number, what changed, the judge's score and top three fixes, time and cost. Apply the fixes, not a general "make it better". Stop when the bar is met twice in a row, when the budget is spent, or when two rounds in a row do not move the score (then show the user the best round and the judge's open fixes rather than spending more).

## 6. Motion last

Only once the still design meets the bar: references as videos or GIFs; describe each movement and its timing in words first; add them one section at a time; re-run the judge with "motion" added to the rubric. Animations added before the layout is right hide layout problems and double the cost of every fix.

## 7. Feedback from the user

Ask for targets, not adjectives: which element, what should change, to what. A screenshot with marks on it is better than a paragraph. When the user knows something is wrong but not what, ask the builder to describe the page (sections, type, colours, spacing) in plain words; the right word usually shows up in that description. Anything the user rejects twice goes on the ban list.

## Limits

A model judge sees what a screenshot shows and reads what a rubric asks; it is not a user test, and two judges can disagree. The bar is the user's. Keep rounds few and feedback specific; the gain comes from references, a target and a judge that did not build the work, not from running longer.
