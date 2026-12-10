#!/usr/bin/env bats
load helper
setup() { acq_setup_stubs; }
teardown() { acq_teardown_stubs; }

@test "MSB CLI secret restart starts a target left stopped by modify" {
  printf 'stoppedbox\n' > "$STUBDIR/.msb_sandbox_list"
  mv "$STUBDIR/msb" "$STUBDIR/msb-original"
  cat > "$STUBDIR/msb" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  list) case " $* " in *' --running '*)
    [ ! -f "$STUBDIR/started" ] || printf 'stoppedbox\n'
    exit 0 ;;
  esac ;;
  start) touch "$STUBDIR/started" ;;
  exec) [ -f "$STUBDIR/started" ] || exit 1 ;;
esac
exec "$STUBDIR/msb-original" "$@"
STUB
  chmod 755 "$STUBDIR/msb"
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb ACQ_MSB_EXEC_READY_TIMEOUT=1 "$1" secret set stoppedbox github --restart' _ "$ACQ"
  assert_success
  assert [ -f "$STUBDIR/started" ]
  assert_regex "$(cat "$CALLS")" 'msb modify stoppedbox .*--restart'
  assert_regex "$(cat "$CALLS")" 'msb start stoppedbox'
  refute_output --partial 'startup restoration failed'
  refute_output --partial 'synthetic-key'
}

seed_broken_mapping() {
  mkdir -p "$STUBDIR/secrets/meta"
  printf 'malformed-private-metadata\n' > "$STUBDIR/secrets/meta/acq.$1"
}

@test "MSB CLI set explains invalid existing metadata before reading or storing" {
  seed_broken_mapping custom
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set -g custom' _ "$ACQ"
  assert_failure
  assert_output --partial 'cannot resolve the existing endpoint mapping'
  assert_output --partial '--host and --env'
  refute_output --partial 'malformed-private-metadata'
  assert [ ! -e "$STUBDIR/secrets/acq.custom" ]
  refute_regex "$(cat "$CALLS")" 'msb modify'
}

@test "MSB CLI set repairs invalid metadata with a complete validated replacement" {
  seed_broken_mapping custom
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set -g custom --host api.invalid --env CUSTOM_KEY' _ "$ACQ"
  assert_success
  assert [ -s "$STUBDIR/secrets/acq.custom" ]
  assert_equal "$(cat "$STUBDIR/secrets/meta/acq.custom")" "$(printf 'api.invalid\tCUSTOM_KEY')"
  refute_output --partial 'synthetic-key'
  refute_output --partial 'malformed-private-metadata'
}

@test "MSB CLI rotation explains invalid metadata and does not store a new value" {
  seed_broken_mapping usai
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" usai-rotate-api-key' _ "$ACQ"
  assert_failure
  assert_output --partial 'cannot resolve the existing endpoint mapping'
  assert_output --partial '--host and --env'
  assert [ ! -e "$STUBDIR/secrets/acq.usai" ]
  refute_output --partial 'malformed-private-metadata'
  refute_regex "$(cat "$CALLS")" 'msb modify'
}

@test "MSB CLI rotation succeeds after set repairs invalid metadata" {
  seed_broken_mapping usai
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set -g usai --host api.invalid --env ROTATION_KEY' _ "$ACQ"
  assert_success
  run bash -c 'printf "replacement-fixture\n" | ACQ_BACKEND=msb "$1" usai-rotate-api-key' _ "$ACQ"
  assert_success
  assert [ -s "$STUBDIR/secrets/acq.usai" ]
  assert_equal "$(cat "$STUBDIR/secrets/meta/acq.usai")" "$(printf 'api.invalid\tROTATION_KEY')"
  refute_output --partial 'replacement-fixture'
}

@test "MSB CLI metadata repair refuses to claim repair of an unknown stopped VM binding" {
  printf 'stoppedbox\n' > "$STUBDIR/.msb_sandbox_list"
  seed_broken_mapping stoppedbox.custom
  run bash -c 'printf "synthetic-key\n" | ACQ_BACKEND=msb "$1" secret set stoppedbox custom --host new.invalid --env NEW_KEY' _ "$ACQ"
  assert_failure
  assert [ -s "$STUBDIR/secrets/acq.stoppedbox.custom" ]
  assert_equal "$(cat "$STUBDIR/secrets/meta/acq.stoppedbox.custom")" "$(printf 'new.invalid\tNEW_KEY')"
  assert_output --partial 'previous sandbox binding is unknown'
  assert_output --partial '--secret-rm'
  refute_output --partial 'Applied to'
  refute_regex "$(cat "$CALLS")" 'msb modify|msb start'
}
