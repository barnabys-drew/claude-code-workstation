---
name: park-topic
description: "Park this pane's topic so another can use the pane: wrap up and write a handoff note to the path given. Run by voice/topics.py (\"/park-topic <note path>\") when a pane is needed for another topic; also when the user says 'park this', 'park this topic' or 'save this topic for later'."
---

# park-topic

This pane is about to be given to another topic. This conversation may be
resumed later, or, if it is long, replaced by a fresh one that starts from
the note you write now. The note is the topic's memory: make it good.

The argument is the note's path. Without one, use
`~/.local/share/voicecmd/topics/<this session id>.md` (the session id is
`agent_session.value` in `herdr pane current --current`).

## 1. Wrap up

- **Code:** for every repo this session changed: commit and push its work the
  usual way (CLAUDE.md: dev -> PR where there is a dev branch, otherwise main).
  Work that isn't ready to push: commit it to a branch and push the branch,
  and say so in the note. Never leave this session's work only uncommitted.
  Work you did not make: leave it; mention it.
- **Running things:** stop background tasks this session started, or note
  that they keep running and how to check them.
- **Memory:** save durable facts and decisions to the right memory file, as
  usual.

If something can't be resolved without the user (a question only they can answer,
an approval), do not park: write the note anyway with `PARKED: no — <why>` as
its first line, and say why in your reply.

## 2. Write the note

Overwrite the note file. First line `PARKED: yes`. Then, tight, for a
reader who has none of this conversation:

```markdown
PARKED: yes
# <topic name>
Folder: <main working folder>   Repos: <repo (branch)>, …

## Goal
What the user wants from this topic, in their terms.

## Where it stands
Done, verified, pushed (with commit/PR ids). What is in progress.

## Decisions
Choices made and why, including ones the user made. Things ruled out.

## Next steps
Numbered, concrete, with commands or file paths.

## Key files and links
Paths, artifact URLs, PRs, logs worth opening.

## Open questions
For the user, if any.
```

Keep it under about 80 lines. Facts over narrative; no transcript summary.

## 3. Reply

One or two short lines (the reply is spoken): parked, what was pushed, and
anything left open.
