#!/usr/bin/env bash
# reset-pane.sh PANE [NAME] [PROMPT]
# Detached helper for /new-topic: waits for the Claude in PANE to finish its
# turn, then clears it (/clear), optionally names it (/rename NAME) and sends
# the new topic's first prompt. The pane keeps its id and place in the layout,
# so the voice key's last/home pane stay valid. Log: ~/.cache/new-topic.log
set -u
pane=$1; name=${2:-}; prompt=${3:-}
H=~/.local/bin/herdr; LOG=~/.cache/new-topic.log
log() { echo "$(date '+%F %T') $pane: $*" >> "$LOG"; }
st() { $H pane get "$pane" 2>/dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin)["result"]["pane"].get("agent_status",""))' 2>/dev/null; }
# Wait (up to 10 min) for the turn that asked for this to end.
for _ in $(seq 1 600); do
  s=$(st); [ "$s" = idle ] || [ "$s" = done ] && break
  [ "$s" = blocked ] && { log "blocked on an approval, not clearing"; exit 1; }
  sleep 1
done
s=$(st); [ "$s" = idle ] || [ "$s" = done ] || { log "still '$s' after 10 min, not clearing"; exit 1; }
sleep 2
$H pane send-text "$pane" "/clear" && sleep 0.5 && $H pane send-keys "$pane" enter
sleep 4
if [ -n "$name" ]; then
  $H pane send-text "$pane" "/rename $name" && sleep 0.5 && $H pane send-keys "$pane" enter
  sleep 3
fi
if [ -n "$prompt" ]; then
  $H agent prompt "$pane" "$prompt" >/dev/null 2>&1 || log "prompt failed"
fi
log "cleared${name:+, named '$name'}${prompt:+, new topic sent}"
