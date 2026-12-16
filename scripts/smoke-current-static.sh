#!/bin/sh
# Extra local acceptance for exact legacy or diagnostics static Slim archives.
# Called only by test-alpine-static.py with a verified archive and disposable mount.
set -eu

fail() { printf 'Static batch acceptance failed: %s\n' "$*" >&2; exit 1; }
[ "$#" -eq 4 ] || fail "usage: /verify-current.sh /archive SHA256 VERSION legacy|diagnostics"
archive=$1
flavor=$4
case "$flavor" in legacy|diagnostics) : ;; *) fail "invalid expected diagnostics flavor" ;; esac

# Reuse the Alpine identity, tool absence, UID/capability/rlimit, exact binary,
# selective-stop, owner-exit/restart and Slim fallback checks unchanged.
/bin/sh /verify.sh "$archive" "$2" "$3"
bb=/bin/busybox
exe=$archive/bin/toyboxes
packaged_hello=$archive/examples/hello.wasm
hash=$("$bb" sha256sum "$packaged_hello")
[ "${hash%% *}" = a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5 ] ||
    fail "unexpected packaged Wasm greeting fixture"
scratch=$("$bb" mktemp -d /work/static-batch.XXXXXXXX)
"$bb" mkdir "$scratch/home" "$scratch/empty-path" "$scratch/tmp"
hello=$scratch/hello.wasm
# Config uses a regular relative entry sharing the manifest directory.
"$bb" cp "$packaged_hello" "$hello"
cd "$scratch"

cli() {
    "$bb" timeout 6 "$bb" env -i HOME="$scratch/home" TMPDIR="$scratch/tmp" \
        PATH="$scratch/empty-path" TOYBOXES_HOME="$pool" LC_ALL=C "$exe" "$@" --json
}

init() {
    pool=$scratch/$1.pool
    mem_bytes=$2
    disk_bytes=$3
    cpu_millis=$4
    cli init --memory "${mem_bytes}B" --storage "${disk_bytes}B" --cpu "$5" > /dev/null ||
        fail "cannot initialize a test pool"
    zero='{"ok":true,"data":{"capacity":{"memory":'"${mem_bytes}"',"storage":'"${disk_bytes}"',"cpu":'"${cpu_millis}"'},"used":{"memory":0,"storage":0,"cpu":0},"running":0}}'
}

make_job() {
    job=$1
    printf '%s\n' \
        "name = \"$job\"" 'entry = "hello.wasm"' 'memory = "8MiB"' \
        'storage = "1KiB"' 'cpu = "0.001core"' 'fuel = 100000' \
        'filesystem = "private"' 'network = "deny"' > "$scratch/$job.toybox"
    cli create "$scratch/$job.toybox" > /dev/null || fail "cannot register $job"
}

expect_zero() {
    [ "$(cli stats)" = "$zero" ] || fail "unexpected retained allocation"
}

expect_logs() {
    log='{"ok":true,"data":"Hello, ToyBoxes!\n"}'
    for job in "$@"; do
        [ "$(cli logs "$job")" = "$log" ] || fail "unexpected persisted log for $job"
    done
}

expect_jobs() {
    outcome=$1
    burnt=$2
    shift 2
    expected='{"ok":true,"data":['
    comma=''
    for job in "$@"; do
        expected=$expected$comma'{"name":"'"$job"'","entry":"'"$hello"'","runtime":"wasm","limits":{"memory":8388608,"storage":1024,"cpu":1},"state":"'"$outcome"'","fuel_used":'"$burnt"',"error":null}'
        comma=','
    done
    expected=$expected']}'
    [ "$(cli list)" = "$expected" ] || fail "unexpected registration states or fuel after $outcome"
}

complete() {
    expected='{"ok":true,"data":['
    comma=''
    for job in "$@"; do
        expected=$expected$comma'{"name":"'"$job"'","fuel_used":70,"logs":"Hello, ToyBoxes!\n","error":null}'
        comma=','
    done
    expected=$expected']}'
    output=$(cli start "$@" 2>"$scratch/cli.err") || fail "finite batch failed"
    [ "$output" = "$expected" ] && [ ! -s "$scratch/cli.err" ] || fail "unexpected finite batch result"
    expect_jobs succeeded 70 "$@"
    expect_logs "$@"
    expect_zero
}

for n in 4 8; do
    init "batch$n" "$((n * 8388608))" "$((n * 1024))" "$n" "0.00${n}core"
    set --
    i=1
    while [ "$i" -le "$n" ]; do
        name=short-$i
        make_job "$name"
        set -- "$@" "$name"
        i=$((i + 1))
    done
    expect_jobs created 0 "$@"
    expect_zero
    complete "$@"
    printf '%s\n' "$n finite jobs: exact Wasm results and logs, 70 fuel each, all leases released"
done

for dimension in memory storage cpu; do
    case "$dimension" in
        memory) init "$dimension" 8388608 8192 8 0.008core
                message='configured logical pool memory ceiling exceeded (8388608 bytes)' ;;
        storage) init "$dimension" 33554432 1024 8 0.008core
                 message='configured logical pool storage ceiling exceeded (1024 bytes)' ;;
        cpu) init "$dimension" 33554432 8192 1 0.001core
             message='configured logical pool CPU ceiling exceeded (1 millicore)' ;;
    esac
    [ "$flavor" != legacy ] || message='requested resources exceed available pool capacity'
    make_job test-a
    make_job test-b
    expect_jobs created 0 test-a test-b
    expect_zero
    status=0
    output=$(cli start test-a test-b 2>"$scratch/cli.err") || status=$?
    [ "$status" -eq 1 ] && [ ! -s "$scratch/cli.err" ] || fail "unexpected $dimension exception exit or stderr"
    [ "$output" = '{"ok":false,"error":{"code":"E_POOL","message":"'"$message"'"}}' ] ||
        fail "unexpected structured $dimension refusal"
    expect_jobs created 0 test-a test-b
    expect_zero
    for job in test-a test-b; do
        [ "$(cli logs "$job")" = '{"ok":true,"data":""}' ] || fail "denied $dimension job has a log"
    done
    printf '%s\n' "$dimension overflow: E_POOL; $message; no guests started or resources reserved"
done
