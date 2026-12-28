#!/bin/bash
# Runs the stages of a long build or test run in order, and goes on where an earlier run of the same code stopped.
#   Usage: stages.sh STAGES_FILE
# Each line of STAGES_FILE is `name: command`; `!name: command` marks a stage whose failure stops the run at once.
# Blank lines and lines that begin with # are skipped. A name is letters, digits, `_`, `.` and `-`, not `.`, `..` or
# `run.log`, and appears once. The whole file is checked before the first stage runs.
# A stage writes what later stages or a later run need into $STAGE_STATE ($STATE/<name>/): a run that goes on from a
# stopped one starts from a fresh checkout, so anything a skipped stage left elsewhere is gone.
# The log $STATE/run.log names each stage that passed, with the code it passed on (the tree of HEAD), and a later call
# on the same code passes over it. Passes are only recorded on a checkout without changes to tracked files, so that a
# pass always belongs to committed code. Each stage's output goes to $STATE/<name>.out. No stage reads standard input.
# Exit status: 0 when every stage passed, 1 when one failed, 2 when the file cannot be read or has a bad line, when this
# is no git checkout, or when tracked files have changes.
set -u
FILE=${1:?usage: stages.sh STAGES_FILE}
[ -r "$FILE" ] || { echo "stages.sh: cannot read $FILE" >&2; exit 2; }
STATE=${STATE:-run-state}
CODE=$(git rev-parse 'HEAD^{tree}' 2>/dev/null) || { echo "stages.sh: not in a git checkout" >&2; exit 2; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "stages.sh: tracked files have changes; commit them first" >&2; exit 2; }

names=() cmds=() stops=()
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in ''|'#'*) continue ;; esac
  case "$line" in *:*) ;; *) echo "stages.sh: no ':' in: $line" >&2; exit 2 ;; esac
  name=${line%%:*}; cmd=${line#*:}; cmd=${cmd# }
  stop=0; case "$name" in '!'*) stop=1; name=${name#!} ;; esac
  case "$name" in ''|.|..|run.log|*[!A-Za-z0-9_.-]*) echo "stages.sh: not a stage name: '$name'" >&2; exit 2 ;; esac
  [ -n "$cmd" ] || { echo "stages.sh: no command for $name" >&2; exit 2; }
  for seen in "${names[@]+"${names[@]}"}"; do
    [ "$seen" != "$name" ] || { echo "stages.sh: $name appears twice" >&2; exit 2; }
  done
  names+=("$name"); cmds+=("$cmd"); stops+=("$stop")
done < "$FILE"

mkdir -p "$STATE" || exit 2
LOG=$STATE/run.log
say() { echo "$* $(date -u +%Y-%m-%dT%H:%M:%SZ) [$CODE]" >> "$LOG"; }
passed() { [ -f "$LOG" ] && sed -E 's/ [0-9T:-]+Z \[/ [/' "$LOG" | grep -qxF "$1 passed [$CODE]"; }
failed=0
for i in "${!names[@]}"; do
  name=${names[$i]}
  if passed "$name"; then echo "$name: passed before, skipped"; continue; fi
  mkdir -p "$STATE/$name" || exit 2
  say "$name start"
  if STAGE_STATE="$STATE/$name" bash -c "${cmds[$i]}" < /dev/null > "$STATE/$name.out" 2>&1; then
    say "$name passed"
  else
    say "$name FAILED"
    failed=1
    [ "${stops[$i]}" = 0 ] || { say "STOP after $name"; exit 1; }
  fi
done
exit $failed
