#!/bin/sh
# Inner test for a trusted package expanded and SHA-256-checked by the host.
# No package installation, provider access, or network is part of this run.
set -eu

fail() { printf 'Alpine acceptance failed: %s\n' "$*" >&2; exit 1; }
[ "$#" -eq 3 ] || fail "usage: sh smoke-alpine.sh /archive SHA256 EXPECTED_VERSION"
archive=$1
expected=$2
expected_version=$3
[ -n "$expected_version" ] || fail "expected a package version"
case "$archive" in /*) : ;; *) fail "archive root must be absolute" ;; esac
case "$expected" in ''|*[!0-9a-f]*) fail "expected a SHA-256 digest" ;; esac
[ "${#expected}" -eq 64 ] || fail "expected a 64-character digest"
bb=/bin/busybox
[ -x "$bb" ] || fail "missing Alpine BusyBox"
release=$("$bb" cat /etc/alpine-release)
[ "$release" = 3.23.8 ] || fail "unexpected Alpine userspace version: $release"
[ "$("$bb" uname -m)" = x86_64 ] || fail "expected x86-64"
[ -f /lib/ld-musl-x86_64.so.1 ] || fail "Alpine musl loader not found"
[ ! -e /lib64/ld-linux-x86-64.so.2 ] &&
[ ! -e /lib/ld-linux-x86-64.so.2 ] &&
[ ! -e /lib/libc.so.6 ] &&
[ ! -e /usr/lib/libc.so.6 ] || fail "unexpected GNU runtime"
for tool in gcc cc clang rustc cargo python python3; do
    if command -v "$tool" >/dev/null 2>&1; then fail "unexpected host tool: $tool"; fi
done
[ "$("$bb" id -u)" -eq 1000 ] && [ "$("$bb" id -g)" -eq 1000 ] ||
    fail "expected unprivileged UID and GID 1000"
[ "$("$bb" awk '$1 == "CapEff:" { print $2 }' /proc/self/status)" = 0000000000000000 ] ||
    fail "unexpected effective capabilities"
[ "$("$bb" awk '$1 == "NoNewPrivs:" { print $2 }' /proc/self/status)" = 1 ] ||
    fail "expected inherited no-new-privileges"
[ "$(ulimit -v)" = 131072 ] || fail "expected inherited 128 MiB RLIMIT_AS"

exe=$archive/bin/toyboxes
[ -f "$exe" ] && [ -x "$exe" ] || fail "missing extracted executable"
hash=$("$bb" sha256sum "$exe")
[ "${hash%% *}" = "$expected" ] || fail "binary differs from the verified archive"
printf '%s\n' "Alpine $release; x86_64; UID/GID 1000; CapEff=0; no-new-privileges=1; RLIMIT_AS=128MiB"
printf '%s\n' "Executable SHA-256: $expected"

sandbox=$("$bb" mktemp -d /work/accept.XXXXXXXX)
pool=$sandbox/pool
"$bb" mkdir "$sandbox/home" "$sandbox/empty-path" "$sandbox/tmp"
cd "$sandbox"
owner=
cleanup() {
    if [ -n "$owner" ]; then
        kill -KILL "$owner" 2>/dev/null || :
        wait "$owner" 2>/dev/null || :
    fi
}
trap 'cleanup' 0
trap 'exit 1' HUP INT TERM

run_cli() {
    "$bb" timeout 6 "$bb" env -i \
        HOME="$sandbox/home" TMPDIR="$sandbox/tmp" PATH="$sandbox/empty-path" \
        TOYBOXES_HOME="$pool" LC_ALL=C "$exe" "$@"
}

start_owner() {
    # env execs the exact trusted executable. This PID always belongs to
    # a test child started here, never to an existing host/provider job.
    [ -z "$owner" ] || fail "a foreground test owner already exists"
    "$bb" env -i HOME="$sandbox/home" TMPDIR="$sandbox/tmp" PATH="$sandbox/empty-path" \
        TOYBOXES_HOME="$pool" LC_ALL=C "$exe" "$@" >"$sandbox/owner.out" 2>"$sandbox/owner.err" &
    owner=$!
}

wait_owner() {
    want=$1
    until ! kill -0 "$owner" 2>/dev/null; do
        [ "$("$bb" date +%s)" -lt "$deadline" ] || fail "foreground owner timeout"
        "$bb" sleep 0.02
    done
    status=0
    wait "$owner" 2>/dev/null || status=$?
    owner=
    [ "$status" -eq "$want" ] || fail "foreground owner exit $status, expected $want"
}

wait_usage() {
    want=$1
    end=$(( $("$bb" date +%s) + 5 ))
    while :; do
        stats=$(run_cli stats) || fail "cannot read pool stats"
        if printf '%s\n' "$stats" | "$bb" grep -qx "Running: $want"; then
            bytes=$((want * 8388608))
            printf '%s\n' "$stats" | "$bb" grep -qx "Memory: $bytes/16777216 B" ||
                fail "unexpected memory reservation for $want running"
            printf '%s\n' "$stats" | "$bb" grep -qx 'Storage: 0/0 B' ||
                fail "unexpected storage reservation"
            printf '%s\n' "$stats" | "$bb" grep -qx "CPU: $want/2 millicores" ||
                fail "unexpected CPU reservation for $want running"
            return
        fi
        [ "$("$bb" date +%s)" -lt "$end" ] || fail "timeout waiting for $want running"
        "$bb" sleep 0.02
    done
}

expect_state() {
    name=$1
    want=$2
    records=$(run_cli list) || fail "cannot list guests"
    state=$(printf '%s\n' "$records" | "$bb" awk -v key="$name" '$1 == key { print $2 }')
    [ "$state" = "$want" ] || fail "$name state $state, expected $want"
}

expect_cli_error() {
    code=$1
    shift
    status=0
    output=$(run_cli "$@" --json 2>"$sandbox/cli.err") || status=$?
    [ "$status" -eq 1 ] && [ ! -s "$sandbox/cli.err" ] ||
        fail "expected one structured error for $code, got exit $status"
    printf '%s\n' "$output" | "$bb" grep -Fq "\"code\":\"$code\"" ||
        fail "missing expected error $code"
}

[ "$(run_cli --version)" = "$expected_version" ] || fail "unexpected CLI version"
[ "$(run_cli run "$archive/examples/hello.wasm" --memory 8MiB --storage 0B)" = 'Hello, ToyBoxes!' ] ||
    fail "Wasm greeting did not run"
expect_cli_error E_PYTHON_RUNTIME run "$archive/examples/python/main.py"
[ ! -e "$pool" ] || fail "standalone command created a managed pool"
printf '%s\n' "Wasm hello and explicit slim Python refusal passed on empty PATH"

run_cli init --memory 16MiB --storage 0B --cpu 0.002core >/dev/null
for name in west east; do
    run_cli create "$archive/examples/hosting/$name.toybox" >/dev/null
done
start_owner start west east --json
wait_usage 2
expect_cli_error E_BUSY start west
run_cli stop west >/dev/null
wait_usage 1
expect_state west stopped
expect_state east running
run_cli stop east >/dev/null
deadline=$(( $("$bb" date +%s) + 5 ))
wait_owner 1
[ ! -s "$sandbox/owner.err" ] || fail "unexpected foreground stderr"
"$bb" grep -Fq '"code":"E_STOPPED"' "$sandbox/owner.out" ||
    fail "foreground did not report the stop"
wait_usage 0
expect_state west stopped
expect_state east stopped
printf '%s\n' "Selective stop passed: two active, only east active, zero reservations"

start_owner start west east --json
wait_usage 2
kill -KILL "$owner"
deadline=$(( $("$bb" date +%s) + 5 ))
wait_owner 137
wait_usage 0
expect_state west interrupted
expect_state east interrupted
printf '%s\n' "Abrupt owner exit: both registrations interrupted and all allocations released"

start_owner restart east --json
wait_usage 1
expect_state east running
expect_state west interrupted
run_cli stop east >/dev/null
deadline=$(( $("$bb" date +%s) + 5 ))
wait_owner 1
[ ! -s "$sandbox/owner.err" ] || fail "unexpected restart stderr"
"$bb" grep -Fq '"code":"E_STOPPED"' "$sandbox/owner.out" ||
    fail "restart did not report the stop"
wait_usage 0
expect_state east stopped
run_cli remove west >/dev/null
run_cli remove east >/dev/null
[ "$(run_cli list --json)" = '{"ok":true,"data":[]}' ] || fail "registrations remain"
printf '%s\n' "Restart from interrupted registration and final cleanup passed"
