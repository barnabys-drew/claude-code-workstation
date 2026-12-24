---
name: new-topic
description: "Finish the current topic in this Herdr pane and start fresh in the same pane: wrap up (nothing unpushed or unsaved left behind), then /clear so the pane gets a new name from the next topic. Use when the user says /new-topic, 'new topic', 'we're done with this', 'done with this topic', 'next topic is …', 'start fresh', 'reset this pane' or 'clear this pane for something else' (often by voice). Requires HERDR_ENV=1."
---

# new-topic

Ends this pane's topic and reuses the pane for the next one. The pane is
cleared in place, not closed: it keeps its id and its place in the layout,
so the Talk key's "last pane" and "home pane" stay valid. After `/clear` the
pane's name resets to "Claude Code" and Claude names it again from the next
topic's first prompt (tested 2026-12-24).

Arguments (all optional): the next topic, and a name in quotes or after
"call it". "/new-topic", "/new-topic flaky test triage", "/new-topic call it
Docs, rewrite the install guide".

## 1. Wrap up (in this turn, before anything is cleared)

The conversation is about to be erased, so nothing may live only in it.

- **Code:** for every repo this session changed, `git status --short` and
  `git log @{u}..` (or ahead/behind). Uncommitted or unpushed work of this
  session: commit and push it the usual way (CLAUDE.md: dev -> PR where there
  is a dev branch, otherwise main), or, if it isn't ready, say so and stop
  here; do not clear. Work you did not make: leave it, mention it.
- **Running things:** background tasks or processes this session started
  that would be orphaned: stop them, or say they keep running and why.
- **Memory:** save what a future session would need (decisions, where things
  stand, next steps for open work) into the right memory file. Skip if
  nothing new.
- **Topic note:** write the handoff note exactly as `/park-topic` step 2
  describes, to `~/.local/share/voicecmd/topics/<this session id>.md` (the id
  is `agent_session.value` in `herdr pane current --current`). The topic
  stays in the registry as parked, so it can be reopened by voice later.
- **Open questions** for the user: ask them now instead of clearing.

## 2. Reset the pane

When wrap-up is clean, start the helper detached; it waits for this turn to
end, then clears the pane, optionally renames it, and sends the next topic:

```bash
test "${HERDR_ENV:-}" = 1 || { echo "not in Herdr"; exit 1; }
setsid ~/.claude/skills/new-topic/reset-pane.sh "$HERDR_PANE_ID" "<name or empty>" "<next topic prompt or empty>" \
  </dev/null >/dev/null 2>&1 &
```

- Name: only when the user gave one. Otherwise leave it empty and let the next
  prompt name the pane.
- Next topic: pass their words as the prompt, prefixed "(voice, transcribed,
  may contain errors) " when their message was. Empty means the pane waits at
  a clear prompt.

## 3. Reply

Two or three short lines: what was wrapped up (pushed, saved, stopped), and
that the pane clears in a few seconds. The reply is spoken, so keep it short.

If the helper can't clear (the pane is waiting on an approval, or still busy
after 10 minutes) it does nothing and logs to `~/.cache/new-topic.log`.
