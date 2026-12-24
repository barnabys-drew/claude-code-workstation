# Skills

[← back to README](../README.md)

Claude Code skills: copy each folder under [`skills/`](../skills/) to
`~/.claude/skills/`, and Claude picks them up by name or from what you say.

## /regrid

Re-tiles the current Herdr tab into an even grid. Running processes and agents
are kept; only the geometry changes.

It picks the number of rows that makes the panes look most square for the
window's actual size, counting a terminal cell as about twice as tall as it is
wide. Rows stay balanced, so panes split 2 + 2 or 3 + 2, never 3 + 1. Six panes
come out as 3 + 3 on a wide window and 2 + 2 + 2 on a squarer one.

Say "regrid" or "tidy the panes", or run it directly:

```bash
python3 ~/.claude/skills/regrid/regrid.py --dry-run   # preview
python3 ~/.claude/skills/regrid/regrid.py             # apply
```

Requires `HERDR_ENV=1`, which Herdr sets in its panes. Tests:
`python3 -m unittest discover -s skills/regrid`.

## /new-topic

Ends the current pane's topic and reuses the pane for the next one, so panes
don't pile up or keep a stale name. Clearing in place beats closing and
recreating: the pane keeps its id and its place in the layout.

1. **Wrap up** in the same turn, because the conversation is about to be
   erased: commit and push this session's work (or stop and say it isn't
   ready), stop anything it started, save what a later session needs to
   memory, and ask any open questions.
2. **Reset**: a detached `reset-pane.sh` waits for the turn to end, then sends
   `/clear`, an optional `/rename <name>`, and the next topic's first prompt.
   After `/clear` the pane's title is "Claude Code" until the next prompt names
   it again.

```text
/new-topic
/new-topic flaky test triage
/new-topic call it Docs, rewrite the install guide
```

By voice, through the [Talk key](../streamdeck/voice/README.md): "the docs
pane, we're done, next topic is the install guide". Requires `HERDR_ENV=1`.
Log: `~/.cache/new-topic.log`.

## /park-topic

Parks the current pane's topic so another topic can use the pane. It is what
the voice [topic swap](../streamdeck/voice/README.md#more-topics-than-panes-parking)
runs in the pane it frees, and you can say "park this" yourself.

It pushes this session's work (an unfinished change goes to a pushed branch,
never left uncommitted), stops anything it started, saves memory, and writes
a handoff note for a reader with none of the conversation: goal, where it
stands, decisions, next steps, key files and links, open questions. The note
starts `PARKED: yes`, or `PARKED: no — <why>` when it needs you first, in
which case nothing is swapped. Notes live in
`~/.local/share/voicecmd/topics/`.

## /orchestrate

Runs the [workboard orchestrator](orchestrator.md) in the current pane. It is
linked by `orchestrator/setup.sh` rather than copied, because it calls the
scripts in `orchestrator/`.

## /dark and /light

Run [`term-theme`](terminal-and-theme.md#term-theme) with `--restart`, then tell
you to type `herdr` in the shell that appears once Herdr has restarted. Say "no
restart" to skip that step.
