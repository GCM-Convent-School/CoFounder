#!/bin/bash
# Runs every test file at the same time. No network, no AI.
cd "$(dirname "$0")"
fail=0; n=4791; files=(); pids=()
for f in test_*.py; do
  n=$((n+1)); COFOUNDER_PORT=$n /usr/bin/python3 "$f" > "/tmp/cofounder-$f.log" 2>&1 &
  files+=("$f"); pids+=($!)
done
for k in "${!pids[@]}"; do wait "${pids[$k]}" || fail=1; echo "== ${files[$k]}"; tail -n 45 "/tmp/cofounder-${files[$k]}.log"; done
exit $fail
