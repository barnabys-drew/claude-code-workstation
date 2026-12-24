#!/usr/bin/env python3
"""Stop hook: speak a short British-voice (Piper "Jenny") briefing of the reply just finished.

Reads the hook JSON on stdin, takes the user's last message and Claude's
reply from the transcript, has Haiku write a 2-3 sentence spoken summary
that starts with the pane's name, and queues it for claude-speak-player
(one player for all panes, so briefings never overlap).

Off switch: `speak off` (touches ~/.cache/claude-speak/off). Also silent
while Herdr is muted (prefix+m). Never fails the session: errors go to
~/.cache/claude-speak/hook.log.
"""
import json, os, re, subprocess, sys, time
from pathlib import Path

CACHE = Path.home() / ".cache/claude-speak"
QUEUE = CACHE / "queue"
LOG = CACHE / "hook.log"
EMPTY = Path.home() / ".local/share/claude-speak/empty"
PLAYER = Path.home() / ".local/bin/claude-speak-player"


def log(msg):
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + msg + "\n")


def muted():
    if (CACHE / "off").exists():
        return True
    try:
        until = int((Path.home() / ".cache/herdr-mute-until").read_text().strip() or 0)
        return until > time.time()
    except (OSError, ValueError):
        return False


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def clean_user(t):
    t = re.sub(r"<system-reminder>.*?</system-reminder>", "", t, flags=re.S)
    t = re.sub(r"<(command-[a-z-]+|local-command-[a-z]+)>.*?</\1>", "", t, flags=re.S)
    return t.strip()


def last_turn(transcript):
    """(user's last message, Claude's final reply text) from the JSONL transcript."""
    user, reply = "", ""
    try:
        lines = Path(transcript).read_text(errors="replace").splitlines()
    except OSError:
        return user, reply
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        msg = e.get("message") or {}
        if e.get("type") == "assistant" and not reply:
            reply = text_of(msg.get("content")).strip()
        elif e.get("type") == "user" and not e.get("isMeta"):
            t = clean_user(text_of(msg.get("content")))
            if t:
                user = t
                break
    return user, reply


def pane_name(cwd):
    try:
        out = subprocess.run(["herdr", "pane", "current", "--current"], capture_output=True, text=True, timeout=5).stdout
        title = json.loads(out)["result"]["pane"].get("terminal_title_stripped", "").strip()
        if title and title.lower() != "claude code":
            return title
    except Exception:
        pass
    return Path(cwd or ".").name or "Claude"


PROMPT = """You write what a British assistant says aloud when a coding session finishes a reply.
On stdin: the pane's name, what the user asked, and the reply.
Write 2 to 4 short spoken sentences, plain text only:
1. Start with the pane's name, e.g. "Docs pane." (shorten a long name to a few words).
2. Say in a few words what the user asked or asked for.
3. Say what it found or did, the main answer, and anything the user must do or decide.
No markdown, lists, code, file paths, URLs or IDs. Say numbers the way a person would (24g is "24 gold").
Do not invent anything that is not in the reply."""


def summarize(name, user, reply):
    stdin = f"Pane: {name}\n\nUser asked:\n{user[:2000]}\n\nReply:\n{reply[:8000]}"
    env = dict(os.environ, CLAUDE_SPEAK_CHILD="1")
    EMPTY.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(
            ["claude", "-p", PROMPT, "--model", "haiku", "--setting-sources", "project",
             "--no-session-persistence", "--strict-mcp-config", "--tools", ""],
            input=stdin, capture_output=True, text=True, timeout=60, cwd=EMPTY, env=env)
        out = r.stdout.strip()
        if r.returncode == 0 and out:
            return out
        log(f"summary failed rc={r.returncode}: {r.stderr[:300]}")
    except Exception as e:
        log(f"summary error: {e}")
    # Fallback: the reply's first paragraph, stripped of markdown.
    para = re.split(r"\n\s*\n", reply.strip())[0] if reply.strip() else ""
    para = re.sub(r"[`*_#>|\[\]]", "", re.sub(r"\(https?://[^)]*\)", "", para))
    return f"{name}. {para[:400]}"


def main():
    if os.environ.get("CLAUDE_SPEAK_CHILD"):
        return
    # Headless runs (claude -p from scripts) are "sdk-cli": only speak for
    # interactive sessions.
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli") != "cli":
        return
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if muted():
        return
    user, reply = last_turn(data.get("transcript_path", ""))
    reply = (data.get("last_assistant_message") or reply or "").strip()
    if not reply:
        return
    name = pane_name(data.get("cwd"))
    speech = summarize(name, user, reply)
    QUEUE.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE / f".{time.time_ns()}.tmp"
    tmp.write_text(speech)
    tmp.rename(QUEUE / f"{time.time_ns()}.txt")
    subprocess.Popen([str(PLAYER)], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"hook error: {e!r}")
