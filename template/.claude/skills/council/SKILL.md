---
name: council
description: Put a question, a decision or a change in front of several models at once. Each answers on its own, each ranks all the answers without knowing who wrote which, and a chair writes the conclusion from the answers and the rankings. Use for choices no command can judge (architecture, approach, a research question, a design direction), or for a review where one second opinion is not enough.
argument-hint: "ask <question> | review <requirement>"
disable-model-invocation: true
effort: medium
---

# Council

Arguments: `$ARGUMENTS`

One model answering alone has one set of blind spots, and a model judging answers tends to favour the one that reads like its own. The council runs the same question past several models in parallel, has each rank the full set of answers behind anonymous labels, and gives a chair the answers, the names and the rankings to write the conclusion. It is the right tool where no command can check the answer. Where one can, the kit's judge (`/best-of`, the verifier, the canaries) is stronger than any number of opinions.

Commands write `python`; use the interpreter from `.claude/kit/config.json` if it differs.

## 1. Is it set up?

Read `council` in `.claude/kit/config.json`. It needs `enabled: true` and at least two `members`, each with a `name` and a `command` that reads a packet on stdin (or from `{prompt_file}`), plus an optional `chair` command (default: the first member). Do not enable it or add members yourself; every member is a provider that receives the packet, and that is the user's decision (constitution C13). Example commands, to be checked against each tool's own `--help`:

| Member | command |
|--------|---------|
| Codex CLI | `codex exec -` |
| Gemini CLI | `gemini -p "Answer the request on stdin in full."` |
| Claude, another model | `claude -p --model opus` |
| A local model behind a CLI | `ollama run <model>` |

Three members from at least two providers is the useful minimum: a council of one provider's models shares that provider's training.

## 2. Ask or review

- A question, decision or design direction: `python .claude/kit/council.py ask --question "<the question, with the constraints that matter>" --context-file <relevant file> ...`. Put the real constraints in the question (what must not change, what done means, what was already rejected); the ledger's goal and approved decisions belong in the context.
- A change: `python .claude/kit/council.py review --requirement "<requirement>" [--base <revision>] [--evidence-file <test output>]`. Same packet as `/second-opinion`, sent to every member; the chair's answer ends with a verdict.

`--dry-run` writes the packet to `.claude/kit/reviews/` and sends nothing; show the user the size and the member list first when the question carries anything they might not want to send. The packet is scanned for secrets before anything goes out, and a hit stops it.

## 3. Read the record

`.claude/kit/reviews/<stamp>-council.md` holds every answer with its author, the rankings as they were made (anonymously), the points, a self-preference line when a member ranked its own answer first, and the chair's conclusion. Read the answers, not just the chair: a chair can smooth over a split the user should see.

- `ask`: present the chair's conclusion with the split, if any, and the one or two answers that disagreed most, with their reasons. Record the user's choice with `/decide`.
- `review`: ACCEPT, REJECT or ESCALATE like `/second-opinion`; a REJECT from the council is a failed check until the defect is shown to be wrong; disagreement with the verifier goes to the user.

## Limits

Agreement is not verification. Several models can be wrong together, and they are, most often on exactly the facts a test would catch. Use the council for judgement, keep the judge for facts, and when the council's answer can be checked by a command afterwards, check it.
