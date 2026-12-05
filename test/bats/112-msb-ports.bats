#!/usr/bin/env bats
#
# 112-msb-ports.bats — bats port of scripts/test-acq.d/112-msb-ports.sh (ADR-0015,
# ADR-0025)
#
# Post-hoc `acq ports <sandbox> --publish H:G` on msb (backgrounded `msb ssh
# serve` + `ssh -L`), liveness failure handling, key-authorize-once, distinct
# serve ports, SI-10 validation, teardown, traversal guards, and LIST mode.
# Because acq BACKGROUNDS the serve/ssh children, every publish body runs in a
# `run bash -c '... ; ports_finish'` so the stubbed children finish appending to $CALLS
# before we read it (avoids the concurrency flake the legacy suite guarded).
#
# shellcheck shell=bats

setup() {
  acq_setup_stubs
  load_acq
  command -v python3 >/dev/null 2>&1 || skip "python3 unavailable for ssh listener stub"
  # Keep background stubs alive until assertions have observed their records.
  # A short lifetime can expire while the publishing shell is descheduled.
  local stub
  for stub in msb ssh; do
    sed 's/sleep "${STUB_MSB_SERVE_ALIVE:-0.6}"/"$STUBDIR\/hold-port-child"/; s/sleep "${STUB_SSH_ALIVE:-0.6}"/"$STUBDIR\/hold-port-child"/' \
      "$STUBDIR/$stub" > "$STUBDIR/$stub.new"
    mv "$STUBDIR/$stub.new" "$STUBDIR/$stub"
    chmod +x "$STUBDIR/$stub"
  done
  cat > "$STUBDIR/hold-port-child" <<'HOLD'
#!/usr/bin/env bash
tries=0
while [ ! -e "$STUBDIR/ports-release" ] && [ "$tries" -lt 600 ]; do
  sleep 0.1
  tries=$((tries + 1))
done
HOLD
  chmod +x "$STUBDIR/hold-port-child"
  # The listener must live for the same protocol as its ssh stub.
  sed 's/end = time.time() + 5/end = time.time() + 60/; s/while time.time() < end:/while time.time() < end and not __import__("os").path.exists(__import__("os").environ["STUBDIR"] + "\/ports-release"):/' \
    "$STUBDIR/ssh" > "$STUBDIR/ssh.new"
  mv "$STUBDIR/ssh.new" "$STUBDIR/ssh"
  chmod +x "$STUBDIR/ssh"
  export ACQ_MSB_FORWARD_PROBE_ATTEMPTS=600
  export -f ports_finish ports_wait_records
}
# Release any held port children first, so a test that failed before its own
# release does not leave them polling for up to a minute.
teardown() {
  [ -z "${STUBDIR:-}" ] || touch "$STUBDIR/ports-release" 2>/dev/null || true
  acq_teardown_stubs
}

load 'helper'

# Release only after the publishing shell has finished observing the children.
ports_finish() {
  touch "$STUBDIR/ports-release"
  wait
  rm -f "$STUBDIR/ports-release"
}

ports_wait_records() {
  local file="$STUBDIR/state/ports/$1.pids" count="$2" tries=0
  while [ "$tries" -lt 600 ]; do
    if [ -f "$file" ] && [ "$(wc -l < "$file")" -eq "$count" ]; then return 0; fi
    command sleep 0.1
    tries=$((tries + 1))
  done
  echo "timed out waiting for $count port records in $file" >&2
  return 1
}

free_tcp_port() {
  python3 - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
}

@test "msb ports: publish generates+authorizes the acq key once, serves, and opens the -L tunnel" {
  local hport; hport=$(free_tcp_port)
  run bash -c '
    export ACQ_SCRIPT_DIR="'"$REPO_ROOT"'"
    export ACQ_MSB_FORCE_SERVE_PORT=54321
    . "'"$REPO_ROOT"'/acq.backends/common.sh"
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" >/dev/null 2>&1
    ports_finish
  ' _ "$hport"
  local log; log=$(cat "$CALLS")
  assert_regex "$log" "ssh-keygen -t ed25519 -N  -f $STUBDIR/state/ssh/msb_id_ed25519"
  assert_regex "$log" "msb ssh authorize --file $(host_path "$STUBDIR/state/ssh/msb_id_ed25519.pub")"
  assert_regex "$log" 'msb ssh serve pbox --host 127.0.0.1 --port 54321'
  assert_regex "$log" -- "-L 127.0.0.1:${hport}:127.0.0.1:3000"
  assert_regex "$log" -- "-i $STUBDIR/state/ssh/msb_id_ed25519"
  assert_regex "$log" "UserKnownHostsFile=$STUBDIR/state/ssh/known_hosts"
  assert_regex "$log" 'IdentitiesOnly=yes'
  assert_regex "$log" 'BatchMode=yes'
  assert_regex "$log" 'NumberOfPasswordPrompts=0'
  assert_regex "$log" -- '-n'
  assert_regex "$log" -- '-F none'
  assert [ -f "$STUBDIR/state/ports/pbox.pids" ]
}

@test "msb ports: the recorded serve PID is the real msb process (teardown kill reaches it)" {
  # Regression for the function-wrapper $! trap (ADR-0029): backgrounding
  # `_acq_msb_cli ssh serve …` records the wrapper SUBSHELL pid, so a later kill
  # orphans the still-listening msb. The stub writes its own $$ for comparison.
  mkdir -p "$STUBDIR/state"
  cat >"$STUBDIR/msb" <<MSBPIDSTUB
#!/usr/bin/env bash
if [ "\${1:-}" = "--version" ]; then echo "msb 0.7.7"; exit 0; fi
if [ "\${1:-}" = "ssh" ] && [ "\${2:-}" = "serve" ]; then
  printf '%s' "\$\$" > "$STUBDIR/state/serve.pid"
  exec >/dev/null 2>&1
  exec sleep 30
fi
MSBPIDSTUB
  chmod +x "$STUBDIR/msb"
  run bash -c '
    export ACQ_MSB_FORCE_SERVE_PORT=54321
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    _acq_msb_serve_start pbox 54321 || exit 2
    pid="$_ACQ_MSB_LAST_BG_PID"
    tries=0
    while [ ! -s "$STUBDIR/state/serve.pid" ] && [ "$tries" -lt 600 ]; do
      command sleep 0.1
      tries=$((tries + 1))
    done
    [ -s "$STUBDIR/state/serve.pid" ] || { kill "$pid"; exit 3; }
    child=$(cat "'"$STUBDIR"'/state/serve.pid")
    printf "pid=%s child=%s\n" "$pid" "$child"
    [ "$pid" = "$child" ] && echo "pid-is-real-process" || echo "pid-is-wrapper"
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    if kill -0 "$child" 2>/dev/null; then echo "child-survived"; else echo "child-gone"; fi
  '
  assert_output --partial 'pid-is-real-process'
  assert_output --partial 'child-gone'
  refute_output --partial 'pid-is-wrapper'
}

@test "msb ports(S2): a serve that dies immediately fails the publish, no state recorded" {
  local hport; hport=$(free_tcp_port)
  run bash -c '
    export ACQ_MSB_FORCE_SERVE_PORT=54321 STUB_MSB_SERVE_DIE=1
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" 2>&1
    echo "RC=$?"
    ports_finish
  ' _ "$hport"
  assert_output --partial 'RC=1'
  refute_output --partial 'published host'
  assert [ ! -f "$STUBDIR/state/ports/pbox.pids" ]
}

@test "msb ports(S2): a forward that dies immediately fails the publish, no state recorded" {
  local hport; hport=$(free_tcp_port)
  run bash -c '
    export ACQ_MSB_FORCE_SERVE_PORT=54321 STUB_SSH_DIE=1
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" 2>&1
    echo "RC=$?"
    ports_finish
  ' _ "$hport"
  assert_output --partial 'RC=1'
  refute_output --partial 'published host'
  assert [ ! -f "$STUBDIR/state/ports/pbox.pids" ]
}

@test "msb ports(S2): a forward with no host listener fails the publish, no state recorded" {
  local hport; hport=$(free_tcp_port)
  run bash -c '
    export ACQ_MSB_FORCE_SERVE_PORT=54321 STUB_SSH_NO_LISTENER=1 \
      ACQ_MSB_FORWARD_PROBE_ATTEMPTS=1 ACQ_MSB_FORWARD_PROBE_DELAY=0
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" 2>&1
    echo "RC=$?"
    ports_finish
  ' _ "$hport"
  assert_output --partial 'RC=1'
  assert_output --partial "did not open host listener 127.0.0.1:${hport}"
  refute_output --partial 'published host'
  assert [ ! -f "$STUBDIR/state/ports/pbox.pids" ]
}

@test "msb ports: a second publish reuses the key, refreshes auth, and opens its own tunnel" {
  local hport1 hport2
  hport1=$(free_tcp_port)
  hport2=$(free_tcp_port)
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" >/dev/null 2>&1
    ports_finish
    : > "'"$CALLS"'"
    acq_backend_ports pbox --publish "$2:4000" >/dev/null 2>&1
    ports_finish
  ' _ "$hport1" "$hport2"
  local log; log=$(cat "$CALLS")
  refute_regex "$log" 'ssh-keygen'
  assert_regex "$log" 'msb ssh authorize'
  assert_regex "$log" -- "-L 127.0.0.1:${hport2}:127.0.0.1:4000"
}

@test "msb ports: stale acq authorization marker does not skip msb authorize" {
  local hport; hport=$(free_tcp_port)
  mkdir -p "$STUBDIR/state/ssh"
  : > "$STUBDIR/state/ssh/.authorized"
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports pbox --publish "$1:3000" >/dev/null 2>&1
    ports_finish
  ' _ "$hport"
  local log; log=$(cat "$CALLS")
  assert_regex "$log" 'msb ssh authorize'
}

@test "msb ports: two publishes in one process get distinct serve ports" {
  # This case checks records and distinct serve ports; listener readiness has
  # separate coverage. Avoid binding real sockets for the bookkeeping check.
  local hport1=18080 hport2=18081
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    export STUB_SSH_NO_LISTENER=1
    _acq_msb_forward_listener_ready() { return 0; }
    acq_backend_ports mpbox --publish "$1:3000" || { ports_finish; exit 1; }
    ports_wait_records mpbox 1 || { ports_finish; exit 1; }
    acq_backend_ports mpbox --publish "$2:4000" || { ports_finish; exit 1; }
    ports_wait_records mpbox 2 || { ports_finish; exit 1; }
    ports_finish
  ' _ "$hport1" "$hport2"
  assert_success
  local lines ports
  lines=$(wc -l < "$STUBDIR/state/ports/mpbox.pids" | tr -d ' ')
  ports=$(awk '{print $3}' "$STUBDIR/state/ports/mpbox.pids" | sort -u | wc -l | tr -d ' ')
  assert_equal "$lines" "2"
  assert_equal "$ports" "2"
}

@test "msb ports: invalid --publish values are rejected before any ssh/serve/keygen" {
  local bad
  for bad in "0:3000" "8080:70000" "abc:def" "8080"; do
    : > "$CALLS"
    run bash -c '. "'"$REPO_ROOT"'/acq.backends/msb.sh"; acq_backend_ports badbox --publish "$1" 2>&1' _ "$bad"
    assert_failure
    local log; log=$(cat "$CALLS")
    refute_regex "$log" -- '-L 127.0.0.1'
    refute_regex "$log" 'msb ssh serve'
  done
}

@test "msb: SUPPORTS_PORT_FORWARD is 1 (post-hoc publish wired)" {
  run bash -c '. "'"$REPO_ROOT"'/acq.backends/msb.sh" 2>/dev/null; printf "%s" "$ACQ_BACKEND_SUPPORTS_PORT_FORWARD"'
  assert_output '1'
}

@test "msb ports: rm and stop tear down recorded port state; un-published teardown is a no-op" {
  local hport1 hport2
  hport1=$(free_tcp_port)
  hport2=$(free_tcp_port)
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports rmbox --publish "$1:3000" >/dev/null 2>&1
    [ -f "'"$STUBDIR"'/state/ports/rmbox.pids" ] || exit 3
    touch "$STUBDIR/ports-release"
    acq_backend_terminate rmbox >/dev/null 2>&1
  ' _ "$hport1"
  assert [ ! -f "$STUBDIR/state/ports/rmbox.pids" ]
  rm -f "$STUBDIR/ports-release"
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports stopbox --publish "$1:7000" >/dev/null 2>&1
    touch "$STUBDIR/ports-release"
    acq_backend_stop stopbox >/dev/null 2>&1
    acq_backend_terminate neverbox >/dev/null 2>&1
  ' _ "$hport2"
  assert_success
  assert [ ! -f "$STUBDIR/state/ports/stopbox.pids" ]
}

@test "msb ports: an unsafe sandbox name cannot escape the state dir on record/teardown" {
  mkdir -p "$STUBDIR/state/ports"
  local canary="$STUBDIR/state/traversal-canary.pids"
  printf 'DO-NOT-DELETE\n' >"$canary"
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    _acq_msb_ports_record "../traversal-canary" 111 222 20001 8080:3000 >/dev/null 2>&1
    _acq_msb_ports_teardown "../traversal-canary" >/dev/null 2>&1
  '
  assert [ -f "$canary" ]
  assert [ ! -e "$STUBDIR/state/traversal-canary.pids.pids" ]
}

@test "msb ports: LIST mode surfaces create-time + post-hoc ports without host_bind junk" {
  printf '%s\n' '{"active_config":{"network":{"ports":[{"guest_port":3000,"host_bind":"127.0.0.1","host_port":3000,"protocol":"tcp"},{"guest_port":4096,"host_bind":"127.0.0.1","host_port":4096,"protocol":"tcp"},{"guest_port":8443,"host_bind":"127.0.0.1:9","host_port":8443,"protocol":"tcp"}]}},"name":"listbox","status":"Running"}' \
    >"$STUBDIR/.msb_inspect_json"
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    _acq_msb_ports_record listbox 111 222 54321 9090:8080
    acq_backend_ports listbox
  '
  assert_success
  assert_output --partial '3000'
  assert_output --partial '4096'
  assert_output --partial '8080'
  assert_output --partial 'sandbox 3000 -> host 127.0.0.1:3000 (create-time -p)'
  assert_output --partial 'sandbox 8443 -> host 127.0.0.1:8443 (create-time -p)'
  refute_output --regexp '127\.0\.0\.1:(1|9|16|00|256)( |$)'
}

@test "msb ports: LIST mode lists every port when jq emits CRLF line endings (Windows)" {
  printf '%s\n' '{"active_config":{"network":{"ports":[{"guest_port":3000,"host_port":3000},{"guest_port":4096,"host_port":4096},{"guest_port":8443,"host_port":8443}]}}}' \
    >"$STUBDIR/.msb_inspect_json"
  cat >"$STUBDIR/jq" <<'CRLFJQ'
#!/bin/sh
cat >/dev/null
printf '3000:3000\r\n4096:4096\r\n8443:8443\r\n'
CRLFJQ
  chmod +x "$STUBDIR/jq"
  run bash -c '
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports listbox
  '
  assert_success
  assert_output --partial 'sandbox 3000 -> host 127.0.0.1:3000 (create-time -p)'
  assert_output --partial 'sandbox 4096 -> host 127.0.0.1:4096 (create-time -p)'
  assert_output --partial 'sandbox 8443 -> host 127.0.0.1:8443 (create-time -p)'
}

@test "msb ports: LIST mode with zero ports exits 0 (empty list, not an error)" {
  run bash -c '. "'"$REPO_ROOT"'/acq.backends/msb.sh"; acq_backend_ports emptybox'
  assert_success
}

@test "msb ports: LIST degrades gracefully when the JSON has no recognizable port field" {
  printf '{"name":"absentbox","state":"running"}\n' >"$STUBDIR/.msb_inspect_json"
  run bash -c '. "'"$REPO_ROOT"'/acq.backends/msb.sh"; acq_backend_ports absentbox >/dev/null 2>&1'
  assert_success
}

@test "msb ports: LIST exits 0 under set -euo pipefail with empty ports (live-host regression)" {
  printf '{"active_config":{"network":{"ports":[]}}}\n' >"$STUBDIR/.msb_inspect_json"
  run bash -c '
    set -euo pipefail
    . "'"$REPO_ROOT"'/acq.backends/msb.sh"
    acq_backend_ports emptybox >/dev/null 2>&1
  '
  assert_success
}

@test "msb ports: a genuinely bad arg (--frobnicate) still errors, not swallowed by LIST mode" {
  run bash -c '. "'"$REPO_ROOT"'/acq.backends/msb.sh"; acq_backend_ports badargbox --frobnicate 2>&1'
  assert_failure
  assert_output --partial 'unsupported argument'
}
