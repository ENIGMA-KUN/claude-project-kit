# Kit HUD

A pane beside the chat for projects that use [Claude Project Kit](https://github.com/ENIGMA-KUN/claude-project-kit). It renders `python .claude/kit/kg.py doctor --json` for the session's project folder and refreshes at session start, after every tool call and when a turn ends.

What it shows:

- Layers: Memory, Loops, Guards, Judged compute and Upkeep, each item with its on/off state and a one-line status (stop gate, research guard, second opinion, canary gate, task ledger, upkeep, status line, author mode). A row with a switch, such as author mode, flips its setting from the pane (`kg.py author on|off`, Claude Code's commit and PR attribution).
- Skills: every skill, command, agent and hook the project sees, with its source (project, plugin, user). Project skills switch off and on from the pane (`kg.py skills off|on`); plugin skills point at `/plugin`.
- Import: a picker over the folders next to the project (and up from there), what each offers, and the kit template. Import copies a skill, command or agent after `guard.py`'s skill scan; a finding to act on blocks the import until you read the file and press "import anyway".

- Keys: the environment variables the kit's tools expect (ElevenLabs narrator, GitHub token for upkeep, Codex and Gemini keys for the second opinion), each shown as set or not set, never its value, with a field to add one. A typed key goes to your user environment on this machine through `kg.py keys set` (the value on stdin), never into the repository or a file in the project; "add another" remembers a further variable name to watch.

Run in the kit checkout itself, the pane shows the template folder that ships with the kit.

Setup: the mod needs a project with the kit installed (`python install.py .`, then `/kit-init`). It opens on session start when it finds one; `/kit-hud` opens it by hand. Load it with `claude --plugin-dir <this folder>`, or name that folder in `CLAUDE_CODE_PLUGIN_DIRS` for the desktop app.
