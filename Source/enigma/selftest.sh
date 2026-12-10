#!/usr/bin/env bash
# Build GG2 with the self-test (selftest/*.gml) and run it once: the game runs
# the checks right after game_init, writes selftest.log and quits.
# Usage: selftest.sh [GG2 source dir, default ../gg2]
# Env: as build.sh; WORK defaults to ./build-selftest.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export GG2_SRC="${1:-$HERE/../gg2}"
export WORK="${WORK:-$HERE/build-selftest}"
PORT=8193 # fixed in selftest_run.gml

"$HERE/build.sh" --selftest

# The HTTP check fetches /selftest from this server.
SERVE="$(mktemp -d)"
printf 'gg2-selftest' > "$SERVE/selftest"
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$SERVE" >/dev/null 2>&1 &
server=$!
trap 'kill $server 2>/dev/null; rm -rf "$SERVE"' EXIT
for _ in $(seq 50); do
  python3 -c "import socket; socket.create_connection(('127.0.0.1', $PORT), 1)" 2>/dev/null && break
  sleep 0.1
done

rm -f "$WORK/selftest.log"
(cd "$WORK" && ./gg2) >"$WORK/selftest-run.log" 2>&1 &
game=$!
for _ in $(seq 600); do kill -0 "$game" 2>/dev/null || break; sleep 0.1; done
if kill -0 "$game" 2>/dev/null; then
  kill "$game"
  echo "game did not quit within 60 s; output in $WORK/selftest-run.log" >&2
  exit 1
fi

[[ -f "$WORK/selftest.log" ]] || { echo "no selftest.log; output in $WORK/selftest-run.log" >&2; exit 1; }
cat "$WORK/selftest.log"
grep -q '^SELFTEST ' "$WORK/selftest.log" && ! grep -q '^FAIL ' "$WORK/selftest.log"
