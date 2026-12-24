# Voice: talk to your Claude panes without leaving your game

[← back to the Stream Deck plugin](../README.md)

One Stream Deck key sends a spoken command to exactly one Claude Code pane in
[Herdr](../../docs/herdr.md), and every pane's answer comes back as speech
through a single queue. Only one thing ever makes sound, and the part that
picks the pane remembers almost nothing, so voices never overlap and
conversations never mix. Pressing a deck key doesn't take focus, so you stay
in whatever full-screen app you were in.

![The full loop: a key press becomes a prompt in one pane; the pane's spoken summary comes back through one queue and one player](img/loop.svg)

Everything runs locally except two Haiku calls (picking the pane, and
summarising a reply for speech), which go through `claude -p`.

## Why voices never talk over each other

![Many writers, one queue, one locked player; an open mic pauses playback between lines](img/queue.svg)

- **One player.** [`speak/claude-speak-player`](speak/claude-speak-player)
  takes an exclusive `flock`. Every hook run and every key line starts a
  player, but only the first gets the lock; the rest exit at once. The lock
  holder plays the queue in file-name order until it is empty.
- **One ordered queue.** Speech is a text file in
  `~/.cache/claude-speak/queue/`, written as a dot file and renamed, so the
  player never reads half a line. Names are nanosecond timestamps, so lines
  play in the order they were made.
- **The key's own lines go first.** "Sending to…", questions and "Cancelled"
  are named `0-<time>.txt`, which sorts ahead of pane summaries. They wait
  for a line already playing; they don't cut it off.
- **Silence while the mic is open.** [`talk.py`](talk.py) touches
  `~/.cache/claude-speak/hold` while it records, and the player waits between
  items while it exists, so a pane's reply can't end up in your command. A
  hold older than 45 s is ignored, so a crashed helper can't mute everything.
- **Pressing the key cuts a line that is playing.** `talk.py` stops the
  player's ffmpeg; the player sees the hold, puts that line back in the queue
  as `1-<time>.txt` (after the key's own `0-` lines, before everything else)
  and plays it again from the start once you've finished speaking.
- **Beeps** (listening, heard, nothing heard) are 0.12 s tones on their own
  stream.
- **Off switches.** `speak off` (or a Herdr mute) stops new summaries;
  `speak stop` empties the queue and kills the current line.

## Why conversations don't get tangled

![The router sees only pane titles and states, the last pane, what you just said, one pending question and the home pane; the command goes into one pane's own session](img/router.svg)

Each pane is its own Claude Code session with its own context, and the voice
layer keeps almost no memory of its own.

- **One pane per command.** `talk.py` sends it with
  `herdr agent prompt <pane>`, so it becomes the next message of that pane's
  conversation and nowhere else, exactly as if you had typed it there.
- **Marked as voice.** Every message starts "(voice, transcribed, may contain
  errors)", so the pane reads it charitably and asks when a word looks wrong.
- **A stateless router.** Each routing call is a fresh `claude -p` with no
  session persistence, no tools, no user hooks, run from an empty folder. It
  sees only what the diagram shows. Nothing from earlier conversations reaches
  it, so it can't drift.
- **The only voice-layer memory**, in `~/.cache/voicecmd/`:
  - `last_pane`: where the last command went, so "same pane" or "and also…"
    go there.
  - `state.json`: the last press. If it ended in a question ("which pane?")
    under 90 s ago, the next press is the answer, and the original command
    goes to the pane you name. After 90 s it's forgotten.
  - `home`: optional pane id that takes anything no pane is specifically about
    (questions about this setup, a project with no pane open) instead of a
    question back.
- **No voice approvals.** A pane waiting on an approval is reported, not sent
  to. `talk.py` never presses keys in a pane; it only sends prompts.
- **Summaries see one turn.** The Stop hook's Haiku call sees only that pane's
  last question and reply, and starts with the pane's name so you know who's
  talking.
- **No echo loops.** The routing and summary calls run with
  `CLAUDE_SPEAK_CHILD=1`, and the hook speaks only for interactive sessions
  (`CLAUDE_CODE_ENTRYPOINT=cli`), so they never trigger more summaries.

## Ending a topic

When a pane's topic is done, say so: "the docs pane, we're done, next topic
is the install guide". The router sends that pane
[`/new-topic`](../../docs/skills.md#new-topic) with the next topic, which
wraps up (pushes the work, saves notes, asks open questions), then clears and
renames the pane in place. Clearing rather than closing keeps the pane id, so
"same pane" and the home pane still point at it. A slash command stays at
the start of the message; the "(voice…)" marker moves into its arguments.

## More topics than panes: parking

Topics outlive panes. You may have fifteen things going and room for eight
panes, so panes are slots and topics take turns in them.
[`topics.py`](topics.py) keeps a registry
(`~/.local/share/voicecmd/topics.json`, keyed by Claude session id) of every
topic: its name, folder, handoff note, and whether it's open in a pane or
parked.

- **Mention a parked topic** ("how's the install guide going?") and the
  router answers `open`. You hear "Opening Install guide, I'll park the least
  used pane first" (4 s to cancel), then `topics.py swap` runs in the
  background:
  1. picks the idle pane whose conversation was active longest ago (never
     the home pane, never a working or blocked one);
  2. sends it [`/park-topic`](../../docs/skills.md#park-topic): it pushes its
     work, stops what it started, and writes a handoff note (goal, where it
     stands, decisions, next steps, key files, open questions) headed
     `PARKED: yes`, or `PARKED: no — why`, which cancels the swap;
  3. exits that Claude and starts the topic in the same pane. A conversation
     under 80k tokens of context is resumed in full (`claude --resume`); a
     bigger one starts fresh from its note plus a pointer to the old
     transcript, so context stays lean and nothing is lost;
  4. sends your command to it.
- **"Start a new topic for X"** does the same with a fresh Claude.
- **"What's parked?"** reads you the parked topics.
- [`/new-topic`](../../docs/skills.md#new-topic) also writes the note, so a
  topic ended that way can be reopened later.

The pane keeps its id and its place in the layout; only what it shows
changes. Log: `~/.cache/voicecmd/topics.log`.

## A press, step by step

1. **Press.** The bridge sends `go` to `talk.py --serve`. A press while it is
   listening stops it early; a press during the countdown cancels.
2. **Listen.** Beep, red key. It records the Windows default mic through WSLg
   (`RDPSource`), skips the first 0.4 s (the beep), learns the room's noise
   floor, needs 240 ms of sound to count as speech, and stops after 1.2 s of
   quiet (7 s with nothing said; 30 s at most).
3. **Hear.** faster-whisper `base.en` transcribes on the CPU, with the pane
   titles as a hint for names. The model stays loaded in the helper.
4. **Route.** Haiku answers `send`, `status` (a spoken rundown of every pane)
   or `ask` (one short question naming at most three panes).
5. **Confirm.** "Sending to X: gist", then 4 s to tap and cancel, because the
   panes act on what they're given.
6. **Answer.** The pane works; when it finishes, its Stop hook queues the
   spoken summary.

## The code

| File | What it does |
|---|---|
| [`talk.py`](talk.py) | The helper: `--serve` reads `go` / `poke` on stdin; listen, transcribe, route, confirm, send; writes `state.json` for the key face |
| [`topics.py`](topics.py) | Topic registry and `swap`: park the least recently active idle pane, open a parked or new topic in it (resume or fresh from the note) |
| [`../bridges/herdr-bridge.py`](../bridges/herdr-bridge.py) | Starts the helper (and restarts it if it died), passes `talk` presses, adds the helper's state to what the plugin sees |
| [`../src/actions.ts`](../src/actions.ts) | The `Talk` key: loading, listening (red), thinking, a countdown to cancel, sent, error |
| [`speak/speak_reply.py`](speak/speak_reply.py) | Claude Code Stop hook: last question and reply → Haiku → 2-4 spoken sentences → queue |
| [`speak/claude-speak-player`](speak/claude-speak-player) | The one player: lock, hold, Piper → ffmpeg → WSLg Pulse, Windows SoundPlayer as a fallback |
| [`speak/speak`](speak/speak) | `speak on\|off\|stop\|status\|test\|voice [jenny\|alba\|alan]` |

## Setup

WSL2 with WSLg (for the mic and speakers), Herdr, Claude Code, and a static
`ffmpeg` with Pulse support in `~/.local/bin`.

```bash
# speech-to-text for talk.py
python3 -m venv ~/.local/share/voicecmd/venv
~/.local/share/voicecmd/venv/bin/pip install faster-whisper

# text-to-speech for the player (Piper, plus a voice from rhasspy/piper-voices)
python3 -m venv ~/.local/share/claude-speak/venv
~/.local/share/claude-speak/venv/bin/pip install piper-tts
mkdir -p ~/.local/share/claude-speak/voices   # put en_GB-*.onnx and .onnx.json here

# the player, the switch and the hook
ln -s "$PWD/speak/claude-speak-player" "$PWD/speak/speak" ~/.local/bin/
ln -s "$PWD/speak/speak_reply.py" ~/.claude/hooks/
```

Register the hook in `~/.claude/settings.json`:

```json
"hooks": { "Stop": [ { "hooks": [ { "type": "command", "command": "python3 ~/.claude/hooks/speak_reply.py", "async": true, "timeout": 90 } ] } ] }
```

Then add the **Talk to a pane** key in the Stream Deck app. The first press
after the plugin starts waits while Whisper loads (about 8 s, longer when
other jobs fill the CPU).

Logs: `~/.cache/voicecmd/talk.log` (what it heard, asked and sent; the last
recording is `last.wav`) and `~/.cache/claude-speak/hook.log`.

## Limits

- Whisper runs on the CPU. With every core busy, loading takes about 40 s and
  a command 1 to 20 s instead of under 2 s; `VOICECMD_MODEL` picks another
  model.
- A line already playing is never cut off; a new one waits for it.
- Pane names come from the titles Claude gives its terminals. Two similar
  titles get a question, not a guess.
