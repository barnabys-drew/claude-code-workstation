#!/usr/bin/env python3
"""Topics live on; panes are slots. Swap a parked or new topic into a pane.

There are more topics than panes. A topic is a Claude conversation plus a
curated handoff note; a pane shows one topic at a time. When a topic is
needed and no pane shows it, the least recently active idle pane is parked
(its Claude wraps up and writes its note, via the /park-topic skill) and the
topic is opened in that pane:

  - small conversation (< RESUME_MAX tokens of context): resumed in full
    (claude --resume), so it picks up exactly where it was;
  - big one: a fresh Claude seeded with the note and the old transcript's
    path, so context stays lean and nothing is lost.

The pane keeps its id and its place in the layout.

Registry: ~/.local/share/voicecmd/topics.json, keyed by Claude session id:
  {name, cwd, session, note, keywords, status: open|parked, pane, at}
Notes: ~/.local/share/voicecmd/topics/<session>.md

  topics.py list                      parked and open topics (JSON)
  topics.py sync                      record every pane's current topic
  topics.py swap (--topic SESSION | --new NAME) [--prompt TEXT] [--slots P,P]
                                      park a pane, open the topic there, send TEXT
Log: ~/.cache/voicecmd/topics.log
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
DATA = HOME / ".local/share/voicecmd"
REG = DATA / "topics.json"
NOTES = DATA / "topics"
LOG = HOME / ".cache/voicecmd/topics.log"
HOME_PANE = HOME / ".cache/voicecmd/home"
HERDR = str(HOME / ".local/bin/herdr")
RESUME_MAX = 80_000   # tokens of context: resume below this, fresh from the note above it
PARK_WAIT = 900       # seconds a pane may take to wrap up
VOICE = "(voice, transcribed, may contain errors) "


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + msg + "\n")


def herdr(*args, check=True):
    r = subprocess.run([HERDR, *args], capture_output=True, text=True, timeout=60)
    if check and r.returncode:
        raise RuntimeError(f"herdr {' '.join(args[:2])}: {(r.stderr or r.stdout).strip()[:200]}")
    return json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}


def load():
    try:
        return json.loads(REG.read_text())
    except (OSError, ValueError):
        return {}


def save(reg):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = REG.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=1))
    tmp.replace(REG)


def transcript(session):
    hits = glob.glob(str(HOME / ".claude/projects/*" / f"{session}.jsonl"))
    return hits[0] if hits else None


def context_tokens(session):
    """Context size at the conversation's last reply, from its transcript."""
    path, last = transcript(session), 0
    if not path:
        return 0
    with open(path, errors="replace") as f:
        for line in f:
            if '"usage"' not in line:
                continue
            try:
                u = json.loads(line)["message"]["usage"]
                last = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            except (ValueError, KeyError, TypeError):
                pass
    return last


def last_active(session):
    path = transcript(session)
    return os.path.getmtime(path) if path else 0


def panes():
    out = []
    for a in herdr("agent", "list")["result"]["agents"]:
        out.append({"pane": a["pane_id"], "status": a.get("agent_status"), "cwd": a.get("cwd"),
                    "title": a.get("terminal_title_stripped") or "",
                    "session": (a.get("agent_session") or {}).get("value")})
    return out


def sync(reg=None):
    """Record what every pane shows now; anything no pane shows is parked."""
    reg = load() if reg is None else reg
    shown = {}
    for p in panes():
        s = p["session"]
        if not s:
            continue
        shown[s] = p["pane"]
        t = reg.setdefault(s, {"session": s, "keywords": [], "note": None})
        # The first real title names the topic; later titles drift with each
        # reply ("Garden ok"), and a name given on purpose must stick.
        if p["title"] and p["title"] != "Claude Code" and (not t.get("name") or t["name"] == "Claude Code"):
            t["name"] = p["title"]
        t.setdefault("name", p["title"] or s[:8])
        t.update(cwd=p["cwd"], status="open", pane=p["pane"])
    for s, t in reg.items():
        if s not in shown and t.get("status") == "open":
            t.update(status="parked", pane=None)
    save(reg)
    return reg


def pick_slot(slots=None):
    """The idle pane whose topic was active longest ago (never the home pane)."""
    home = HOME_PANE.read_text().strip() if HOME_PANE.exists() else None
    ok = [p for p in panes() if p["status"] in ("idle", "done") and p["pane"] != home and p["session"]
          and (not slots or p["pane"] in slots)]
    return min(ok, key=lambda p: last_active(p["session"])) if ok else None


def wait_status(pane, want, timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            st = herdr("pane", "get", pane)["result"]["pane"].get("agent_status")
        except RuntimeError:
            st = None
        if st in want:
            return st
        time.sleep(2)
    return None


def park(slot):
    """Ask the pane's Claude to wrap up and write its note. True when it did."""
    note = NOTES / f"{slot['session']}.md"
    NOTES.mkdir(parents=True, exist_ok=True)
    before = note.stat().st_mtime if note.exists() else 0
    herdr("agent", "prompt", slot["pane"], f"/park-topic {note}")
    time.sleep(5)
    if wait_status(slot["pane"], ("idle", "done", "blocked"), PARK_WAIT) not in ("idle", "done"):
        return False, "it did not finish wrapping up"
    if not note.exists() or note.stat().st_mtime <= before:
        return False, "it wrote no note"
    head = note.read_text(errors="replace")[:400]
    if re.search(r"^PARKED:\s*no", head, re.M | re.I):
        why = re.search(r"^PARKED:\s*no[^\n]*", head, re.M | re.I).group(0)
        return False, why
    return True, ""


def stop_claude(pane):
    herdr("pane", "send-text", pane, "/exit")
    time.sleep(0.5)
    herdr("pane", "send-keys", pane, "enter")
    end = time.time() + 60
    while time.time() < end:
        if not herdr("pane", "get", pane)["result"]["pane"].get("agent"):
            return True
        time.sleep(1)
    return False


def agent_name(name):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "topic"
    if not base[0].isalpha():
        base = "t-" + base
    return f"{base}-{int(time.time()) % 10000}"


def start_claude(pane, name, cwd, args):
    herdr("pane", "run", pane, f"cd {json.dumps(cwd)}")
    time.sleep(1)
    r = subprocess.run([HERDR, "agent", "start", agent_name(name), "--kind", "claude", "--pane", pane,
                        "--timeout", "90000", "--", *args], capture_output=True, text=True, timeout=120)
    if r.returncode:
        log(f"agent start {pane}: {(r.stderr or r.stdout).strip()[:200]}")
    wait_status(pane, ("idle", "done"), 120)


def swap(args):
    reg = sync()
    slots = set(args.slots.split(",")) if args.slots else None
    slot = pick_slot(slots)
    if not slot:
        log("swap: no idle pane to park")
        return 2
    old = reg[slot["session"]]
    log(f"swap: parking {old['name']!r} in {slot['pane']}")
    ok, why = park(slot)
    if not ok:
        log(f"swap: could not park {old['name']!r}: {why}")
        return 3
    old.update(status="parked", pane=None, note=str(NOTES / f"{slot['session']}.md"), at=time.time())
    save(reg)
    if not stop_claude(slot["pane"]):
        log(f"swap: claude in {slot['pane']} did not exit")
        return 4

    prompt = args.prompt or ""
    if args.topic:
        t = reg[args.topic]
        tokens = context_tokens(t["session"])
        if tokens and tokens < RESUME_MAX:
            log(f"swap: resuming {t['name']!r} in full ({tokens} tokens)")
            start_claude(slot["pane"], t["name"], t["cwd"], ["--resume", t["session"]])
            first = prompt
        else:
            log(f"swap: reopening {t['name']!r} fresh from its note ({tokens} tokens)")
            start_claude(slot["pane"], t["name"], t["cwd"], [])
            first = (f"Picking up the topic \"{t['name']}\". Read its handoff note {t.get('note')} first; "
                     f"the full earlier conversation is {transcript(t['session'])} if you need a detail "
                     f"(read only the part you need, it is long). Then: " + (prompt or "say in two lines where it stands."))
        if first:
            herdr("agent", "prompt", slot["pane"], first)
    else:
        log(f"swap: new topic {args.new!r} in {slot['pane']}")
        start_claude(slot["pane"], args.new, args.cwd or str(HOME / "code"), [])
        if prompt:
            herdr("agent", "prompt", slot["pane"], prompt)
    time.sleep(3)
    reg = sync(reg)
    now = next((p["session"] for p in panes() if p["pane"] == slot["pane"]), None)
    if now in reg:
        if args.new:
            reg[now]["name"] = args.new
        elif now != args.topic and args.topic in reg:
            # Reopened fresh: the new conversation carries the topic on; the old
            # one is reachable through its note's transcript pointer.
            old_t = reg.pop(args.topic)
            reg[now].update(name=old_t["name"], keywords=old_t.get("keywords", []), note=old_t.get("note"),
                            earlier=(old_t.get("earlier") or []) + [old_t["session"]])
        save(reg)
    log("swap: done")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("sync")
    s = sub.add_parser("swap")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--topic")
    g.add_argument("--new")
    s.add_argument("--prompt")
    s.add_argument("--cwd")
    s.add_argument("--slots", help="comma-separated pane ids to choose from (testing)")
    a = ap.parse_args()
    if a.cmd == "list":
        print(json.dumps(sync(), indent=1))
    elif a.cmd == "sync":
        sync()
    else:
        try:
            sys.exit(swap(a))
        except Exception as e:
            log(f"swap failed: {e!r}")
            sys.exit(1)


if __name__ == "__main__":
    main()
