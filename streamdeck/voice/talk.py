#!/usr/bin/env python3
"""Talk to a Herdr pane by voice: the Stream Deck "Talk" key runs this.

One run = one utterance:
  1. listen   record the Windows default mic (WSLg RDPSource); stop after
              1.2 s of quiet once you have spoken (or a second key press)
  2. hear     faster-whisper small.en on the CPU, local
  3. route    Haiku picks the pane from what you said, given every pane's
              title and state ("the docs one", "the tests pane");
              "what's everyone doing" is a status rundown instead
  4. confirm  says "Sending to <pane>: <gist>" and waits CANCEL_S seconds;
              a key press in that window cancels (panes run in auto mode, so
              a misheard instruction would be acted on)
  5. send     herdr agent prompt <pane> "(voice) <message>"; never answers
              an approval prompt. The pane's spoken briefing (Stop hook,
              ~/.claude/hooks/speak_reply.py) brings the answer back.

Runs as a long-lived helper the herdr bridge starts (`talk.py --serve`):
loading Whisper takes ~8 s and its first transcription ~14 s, later ones
~1.7 s, so the model stays loaded and warm. Commands on stdin, one per line:
  go     handle one utterance (ignored while one is in progress, except:)
  poke   stop listening early, or cancel during the confirm window
State for the key face goes to ~/.cache/voicecmd/state.json.
"""
import array
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HOME = Path.home()
CACHE = HOME / ".cache/voicecmd"
STATE = CACHE / "state.json"
LAST = CACHE / "last_pane"
SPEAK_Q = HOME / ".cache/claude-speak/queue"
SPEAK_PLAYER = HOME / ".local/bin/claude-speak-player"
HOLD = HOME / ".cache/claude-speak/hold"  # present while the mic is open
VENV = HOME / ".local/share/voicecmd"
HERDR = str(HOME / ".local/bin/herdr")
FFMPEG = str(HOME / ".local/bin/ffmpeg")
EMPTY = HOME / ".local/share/claude-speak/empty"
CLAUDE = str(HOME / ".local/bin/claude")  # the bridge's PATH may not have ~/.local/bin

WHISPER = os.environ.get("VOICECMD_MODEL", "base.en")
RATE = 16000
FRAME = 480            # 30 ms
QUIET_END = 1.2        # seconds of quiet that end the utterance
WAIT_SPEECH = 7.0      # give up if nothing is said
MAX_LEN = 30.0
CANCEL_S = 4.0
VOICE_MARK = "(voice, transcribed, may contain errors) "

poked = False
busy = threading.Lock()
MODEL = None


def load_model():
    global MODEL
    from faster_whisper import WhisperModel
    import numpy as np
    # base.en with 4 threads: small.en stalled for minutes when other jobs
    # (simulation batches) had every core busy; fewer threads contend less.
    MODEL = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=4, num_workers=1,
                         download_root=str(VENV / "models"))
    # The first transcription is slow (~14 s); pay it now, not on the first command.
    noise = (np.random.default_rng(0).standard_normal(RATE * 2) * 0.01).astype(np.float32)
    list(MODEL.transcribe(noise, language="en", beam_size=1, vad_filter=False)[0])


def state(phase, **kw):
    CACHE.mkdir(parents=True, exist_ok=True)
    if phase in ("confirm", "sent", "error"):
        log(f"{phase}: {kw.get('name', '')} {kw.get('note', '')}".rstrip())
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"phase": phase, "at": time.time(), "pid": os.getpid(), **kw}))
    tmp.replace(STATE)


def say(text, urgent=True):
    """Queue speech; urgent lines sort ahead of pane briefings."""
    if (HOME / ".cache/claude-speak/off").exists():
        return
    SPEAK_Q.mkdir(parents=True, exist_ok=True)
    name = f"{'0-' if urgent else ''}{time.time_ns()}.txt"
    tmp = SPEAK_Q / f".{name}.tmp"
    tmp.write_text(text)
    tmp.rename(SPEAK_Q / name)
    subprocess.Popen([str(SPEAK_PLAYER)], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def chime(freq):
    """A short beep through the same Pulse path, so you know it is listening."""
    subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                      f"sine=frequency={freq}:duration=0.12", "-af", "volume=0.3,apad=pad_dur=0.5",
                      "-f", "pulse", "voicecmd"], env=dict(os.environ, PULSE_SERVER="unix:/mnt/wslg/PulseServer"),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def listen():
    """Raw 16 kHz mono PCM until quiet after speech. Returns bytes or None."""
    proc = subprocess.Popen(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "pulse", "-i", "RDPSource",
         "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
        env=dict(os.environ, PULSE_SERVER="unix:/mnt/wslg/PulseServer"))
    pcm = bytearray()
    floor, spoke, quiet, t, voiced = None, False, 0.0, 0.0, 0
    try:
        while t < MAX_LEN and not poked:
            chunk = proc.stdout.read(FRAME * 2)
            if not chunk:
                break
            pcm += chunk
            t += FRAME / RATE
            a = array.array("h", chunk)
            rms = math.sqrt(sum(x * x for x in a) / max(1, len(a)))
            if t < 0.4:  # the start beep can reach the mic: skip it
                continue
            if t < 0.7:  # then the noise floor
                floor = rms if floor is None else max(floor, rms)
                continue
            loud = rms > max((floor or 0) * 3, 250)
            if loud:
                voiced += 1
                quiet = 0.0
                if voiced >= 8:  # 240 ms of sound counts as speech, a click does not
                    spoke = True
            elif spoke:
                quiet += FRAME / RATE
                if quiet >= QUIET_END:
                    break
            elif t > WAIT_SPEECH:
                return None
    finally:
        proc.kill()
    return bytes(pcm) if spoke or poked else None


def log(msg):
    print(time.strftime("%F %T ") + msg, file=sys.stderr, flush=True)


def save_wav(pcm):
    """The last recording, for checking what the mic heard."""
    import wave
    with wave.open(str(CACHE / "last.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def transcribe(pcm, hint):
    import numpy as np
    if MODEL is None:
        load_model()
    model = MODEL
    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                               initial_prompt="Herdr panes: " + hint)
    return " ".join(s.text.strip() for s in segs).strip()


def panes():
    out = subprocess.run([HERDR, "agent", "list"], capture_output=True, text=True, timeout=10)
    agents = json.loads(out.stdout)["result"]["agents"]
    me = os.environ.get("HERDR_PANE_ID")
    return [{"pane": a["pane_id"], "title": a.get("terminal_title_stripped") or a["pane_id"],
             "status": a.get("agent_status"), "cwd": a.get("cwd")} for a in agents if a["pane_id"] != me]


ROUTER = """You route a spoken command to one of the user's Claude Code panes.
Input JSON: panes (pane id, title, status), parked (topics no pane shows now: id, name, note excerpt), last (pane id last spoken to, may be null), said (speech-to-text, may have errors), earlier (null, or the command you just asked a question about: then "said" is probably the answer, so route to the pane "said" picks, and the message is the full text of the earlier command, never the word "earlier").
Reply with ONLY one JSON object, no prose:
- {"action":"send","pane":"<id>","name":"<2-4 word spoken name of the pane>","message":"<the instruction, cleaned of the pane-naming words and filler, keep the user's meaning>","gist":"<under 12 words, for reading back>"}
- {"action":"open","topic":"<parked topic id>","name":"<its 2-4 word name>","message":"<the instruction, cleaned>","gist":"<under 12 words>"} when what they say is about a PARKED topic (no pane shows it): it is swapped into a pane.
- {"action":"new","name":"<2-4 word name for the topic>","message":"<the instruction>","gist":"<under 12 words>"} only when they explicitly ask for a new topic or pane of its own ("start a new topic for X", "open a pane for X").
- {"action":"parked"} if they ask which topics are parked / what else we have going.
- {"action":"status"} if they ask what the panes are doing / for an update on everything.
- {"action":"ask","question":"<spoken question, under 15 words, naming at most 3 candidate panes by a 2-3 word name>"} if the pane is unclear (several fit and none is clearly meant), or nothing usable was said.
If "home" is set, that pane is the user's main assistant: send there anything about the voice setup itself, general questions, or any subject no pane's title is clearly about (sharing a broad word like "game" or "repo" is not a match: the specific project or page named must be the pane's subject), instead of asking.
If they say a pane's topic is finished and they want it fresh ("we're done with that", "new topic", "reset the X pane", "clear it for something else"), send to that pane with message "/new-topic" followed by the next topic in their words, if they gave one (and "call it <name>" if they named it).
Pick the pane by its title meaning, not exact words. If two or more panes could fit what was said (for example "the api one" with several API panes), do NOT guess: use "ask" and name the candidates briefly in the question, unless "last" is one of them and nothing points elsewhere. Words like "it", "that one", "same pane", or no pane named mean the last pane, if there is one."""


HOME_PANE = HOME / ".cache/voicecmd/home"  # pane id of the main assistant pane


TOPICS = Path(__file__).with_name("topics.py")


def parked_topics():
    """Parked topics for the router: id, name and the start of their note."""
    try:
        reg = json.loads((HOME / ".local/share/voicecmd/topics.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for sid, t in reg.items():
        if t.get("status") != "parked":
            continue
        gist = ""
        try:
            gist = " ".join(Path(t["note"]).read_text(errors="replace").split())[:240] if t.get("note") else ""
        except OSError:
            pass
        out.append({"id": sid, "name": t.get("name", sid[:8]), "note": gist})
    return out


def route(said, ps, earlier=None):
    last = LAST.read_text().strip() if LAST.exists() else None
    payload = json.dumps({"panes": [{k: p[k] for k in ("pane", "title", "status")} for p in ps],
                          "parked": parked_topics(),
                          "last": last, "said": said, "earlier": earlier,
                          "home": HOME_PANE.read_text().strip() if HOME_PANE.exists() else None})
    EMPTY.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([CLAUDE, "-p", ROUTER, "--model", "haiku", "--setting-sources", "project",
                        "--no-session-persistence", "--strict-mcp-config", "--tools", ""],
                       input=payload, capture_output=True, text=True, timeout=60, cwd=EMPTY,
                       env=dict(os.environ, CLAUDE_SPEAK_CHILD="1"))
    out = r.stdout.strip()
    start, end = out.find("{"), out.rfind("}")
    return json.loads(out[start:end + 1])


def status_line(ps):
    parts = []
    for st, word in (("blocked", "waiting on you"), ("done", "finished"), ("working", "working"), ("idle", "ready")):
        names = [p["title"] for p in ps if p["status"] == st]
        if names:
            parts.append(f"{word}: " + ", ".join(names))
    return ("Here's everyone. " + ". ".join(parts) + ".") if parts else "No panes found."


def pending_question():
    """The command from the last press, if it ended in a question under 90 s ago."""
    try:
        st = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return None
    if st.get("note") == "asked" and time.time() - st.get("at", 0) < 90:
        return st.get("said")
    return None


def handle():
    global poked
    poked = False
    earlier = pending_question()
    state("listening")
    chime(880)
    HOLD.touch()  # the speech player waits between items while we listen
    # ...and a line already playing is cut off; the player queues it again.
    subprocess.run(["pkill", "-f", "pulse claude-speak"], capture_output=True)
    try:
        pcm = listen()
    finally:
        HOLD.unlink(missing_ok=True)
    if not pcm:
        state("idle", note="heard nothing")
        chime(440)
        return
    chime(660)
    state("thinking", secs=round(len(pcm) / 2 / RATE, 1))
    save_wav(pcm)
    t0 = time.time()
    ps = panes()
    said = transcribe(pcm, ", ".join(p["title"] for p in ps))
    if not said:
        state("idle", note="heard nothing")
        say("Sorry, I didn't catch that.")
        return
    log(f"heard {len(pcm) / 2 / RATE:.1f}s in {time.time() - t0:.1f}s: {said!r}")
    state("thinking", said=said)
    try:
        r = route(said, ps, earlier)
    except Exception as e:
        state("error", said=said, note=f"router: {e}"[:120])
        say("Sorry, I couldn't work out which pane that was for.")
        return
    if r.get("action") == "parked":
        names = [t["name"] for t in parked_topics()]
        state("idle", said=said, note="parked list")
        say(("Parked: " + ", ".join(names) + ".") if names else "Nothing is parked.")
        return
    if r.get("action") in ("open", "new"):
        return swap_in(r, said)
    if r.get("action") == "status":
        state("idle", said=said, note="status")
        say(status_line(ps))
        return
    if r.get("action") != "send" or not r.get("pane") or not any(p["pane"] == r["pane"] for p in ps):
        q = r.get("question") or "Which pane is that for?"
        state("idle", said=earlier or said, note="asked", question=q)
        log(f"asked: {q!r}")
        say(q)
        return
    if earlier and len(r.get("message", "")) < 15:
        r["message"] = earlier  # the router echoed a placeholder instead of the command
    pane = next(p for p in ps if p["pane"] == r["pane"])
    name = r.get("name") or pane["title"]
    if pane["status"] == "blocked":
        state("idle", said=said, note=f"{name} is blocked")
        say(f"{name} is waiting on an approval, so I didn't send it. You'll need to look at that pane.")
        return
    poked = False
    state("confirm", said=said, pane=pane["pane"], name=name, until=time.time() + CANCEL_S)
    say(f"Sending to {name}: {r.get('gist') or r['message']}")
    end = time.time() + CANCEL_S
    while time.time() < end and not poked:
        time.sleep(0.1)
    if poked:
        state("idle", said=said, name=name, note="cancelled")
        say("Cancelled.")
        return
    m = r["message"].strip()
    if m.startswith("/"):  # a slash command must come first; the marker goes in its arguments
        cmd, _, rest = m.partition(" ")
        msg = cmd + (" (voice, transcribed, may contain errors) " + rest if rest else "")
    else:
        msg = VOICE_MARK + m
    out = subprocess.run([HERDR, "agent", "prompt", pane["pane"], msg], capture_output=True, text=True, timeout=30)
    if out.returncode:
        err = (out.stderr or out.stdout).strip()[:160]
        state("error", said=said, name=name, note=err)
        say(f"Couldn't send to {name}.")
        return
    LAST.write_text(pane["pane"])
    state("sent", said=said, pane=pane["pane"], name=name)


def swap_in(r, said):
    """Park the least recently active idle pane and open the topic there.
    topics.py does the slow part (the pane wraps up first) in the background."""
    global poked
    name = r.get("name") or "the topic"
    m = (r.get("message") or "").strip()
    msg = (VOICE_MARK + m) if m else ""
    poked = False
    state("confirm", said=said, name=f"open {name}", until=time.time() + CANCEL_S)
    say(f"Opening {name}. I'll park the least used pane first. {r.get('gist') or ''}".strip())
    end = time.time() + CANCEL_S
    while time.time() < end and not poked:
        time.sleep(0.1)
    if poked:
        state("idle", said=said, name=name, note="cancelled")
        say("Cancelled.")
        return
    args = [sys.executable, "-I", str(TOPICS), "swap"]
    args += ["--topic", r["topic"]] if r.get("action") == "open" else ["--new", name]
    if msg:
        args += ["--prompt", msg]
    subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=open(CACHE / "topics.err", "a"))
    state("sent", said=said, name=f"opening {name}")


def run_one():
    try:
        handle()
    except Exception as e:
        state("error", note=str(e)[:160])
        say("Voice command failed.")
        print(f"talk: {e!r}", file=sys.stderr, flush=True)
    finally:
        busy.release()


def serve():
    global poked
    state("starting")
    load_model()
    state("idle")
    for line in sys.stdin:
        cmd = line.strip()
        if cmd == "go":
            if busy.acquire(blocking=False):
                threading.Thread(target=run_one, daemon=True).start()
        elif cmd == "poke":
            poked = True
    state("off")


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve()
    else:  # one utterance, loading the model on the spot (slow; for testing)
        busy.acquire()
        run_one()
