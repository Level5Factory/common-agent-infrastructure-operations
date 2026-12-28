#!/bin/bash
# Runs the stages of a long build or test run in order, and goes on where an earlier run of the same code stopped.
#   Usage: stages.sh STAGES_FILE
# Each line of STAGES_FILE is `name: command`; `!name: command` marks a stage whose failure stops the run at once.
# Blank lines and lines that begin with # are skipped. A stage writes what it must keep into $STATE/<name>/.
# The log $STATE/run.log names each stage that passed, with the code it passed on (the tree of HEAD), and a later
# call on the same code passes over it. Each stage's output goes to $STATE/<name>.out. Exit status 1 where a stage
# failed, 2 for a file that cannot be read.
set -u
FILE=${1:?usage: stages.sh STAGES_FILE}
[ -r "$FILE" ] || { echo "stages.sh: cannot read $FILE" >&2; exit 2; }
STATE=${STATE:-run-state}
mkdir -p "$STATE" || exit 2
LOG=$STATE/run.log
CODE=$(git rev-parse HEAD^{tree} 2>/dev/null) || { echo "stages.sh: not in a git checkout" >&2; exit 2; }
say() { echo "$* $(date -u +%Y-%m-%dT%H:%M:%SZ) [$CODE]" >> "$LOG"; }
passed() { grep -qxF "$1 passed [$CODE]" <(sed -E 's/ [0-9T:-]+Z \[/ [/' "$LOG" 2>/dev/null); }
failed=0
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in ''|'#'*) continue ;; esac
  name=${line%%:*}; cmd=${line#*:}; cmd=${cmd# }
  stop=0; case "$name" in '!'*) stop=1; name=${name#!} ;; esac
  case "$name" in ''|*[!A-Za-z0-9_.-]*) echo "stages.sh: no name in: $line" >&2; exit 2 ;; esac
  if passed "$name"; then echo "$name: passed before, skipped"; continue; fi
  mkdir -p "$STATE/$name"
  say "$name start"
  if STAGE_STATE="$STATE/$name" bash -c "$cmd" < /dev/null > "$STATE/$name.out" 2>&1; then   # no stage reads the list
    say "$name passed"
  else
    say "$name FAILED: $(tail -n 1 "$STATE/$name.out")"
    failed=1
    [ "$stop" = 0 ] || { say "STOP after $name"; exit 1; }
  fi
done < "$FILE"
exit $failed
