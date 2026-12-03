#!/bin/bash
# Host side of the RC7 validation batch. Compatible with macOS Bash 3.
set -eu
set -o pipefail

usage() {
    cat <<'EOF'
RC7 flash-ready check for the existing offline OrbStack bench
  --check       Verify the staged RC7 candidate and local inputs, then exit.
  --foreground  Follow the new run in this terminal and return its exit code.
  --help        Show these options.

The default starts a detached run. Closing Terminal leaves the run active.
The command prints the results and log paths. DN2_BENCH_DIR overrides the
default bench at ~/Desktop/sharq/DN2bench.
EOF
}

die() { echo "$*" >&2; exit 2; }
case "${1:-}" in --help|-h) usage; exit 0 ;; esac
[[ $# -ge 2 ]] || { usage >&2; exit 2; }
release="$(cd "$1" && pwd -P)" || die "Cannot find the RC7 release at $1"
bundle="$(cd "$2" && pwd -P)" || die "Cannot find the extracted validator at $2"
shift 2
mode="${1:---detach}"
case "$mode" in
    --help|-h) usage; exit 0 ;;
    --check|--detach|--foreground) [[ $# -le 1 ]] || die "Unexpected extra arguments" ;;
    --supervise) [[ $# -eq 2 ]] || die "Missing supervisor result directory" ;;
    *) usage >&2; die "Unknown option: $mode" ;;
esac

export PATH="$HOME/.orbstack/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"
export DOCKER_CONTEXT=orbstack
bench="${DN2_BENCH_DIR:-$HOME/Desktop/sharq/DN2bench}"
bench="$(cd "$bench" && pwd -P)" || die "Offline bench unavailable. Set DN2_BENCH_DIR to its directory."
name=DN2mod-v0648t2-rc7
digest=f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9
results="$release/results"
lock="$results/.rc7-matrix.lock"
active="$results/.rc7-matrix-run"
container=dn2mod-v0648t2-rc7-full-matrix

sha256() { /usr/bin/shasum -a 256 < "$1" | /usr/bin/awk '{print $1}'; }
preflight() {
    local f
    for f in "$release/$name-UNVALIDATED.syx" "$release/source/VERSION" \
        "$release/source/scripts/gen_mfx2_asm.py" "$release/source/scripts/gen_waverider_sharc.py" \
        "$release/source/scripts/gen_waverider_code.py" "$release/source/scripts/gate_sections.py" \
        "$release/source/scripts/ship_gate.py" \
        "$release/runner/"{inside.sh,costs.json,sched.patch,verify.py} \
        "$bundle/runner/"{inside.sh,costs.json,sched.patch,scheduler_patch.py,verify.py,verify_base.py} \
        "$bundle/runner/"{install_gate.py,dtim_gate_fix.py,matrix_contract.py,matrix_exec.py,matrix-roster.json,baseline_receipt.py} \
        "$bundle/runner/"{fx_routes.py,machine_menu_matrix.py,mix_controls.py} \
        "$bench/MANIFEST.sha256" "$bench/PARTS.sha256" \
        "$bench/Dockerfile" "$bench/bench/enter.sh"; do
        [[ -r "$f" && -s "$f" ]] || die "Missing required file: $f"
    done
    [[ -d "$bench/overlay" ]] || die "Missing offline bench overlay: $bench/overlay"
    [[ "$(cat "$release/source/VERSION")" == 0.648-t2 ]] || die "Unexpected staged source version."
    [[ "$(sha256 "$release/$name-UNVALIDATED.syx")" == "$digest" ]] || die "Unvalidated RC7 candidate SHA-256 mismatch."
    echo "RC7 candidate SHA-256 verified: $digest"
    echo "Local RC7 source, runner and offline bench inputs found."
}

show_active() {
    echo "Another RC7 matrix run holds the validator lock." >&2
    if [[ -s "$active" ]]; then printf 'Follow its log with: tail -f %q\n' "$(cat "$active")/host.log" >&2; fi
}

if [[ "$mode" != --supervise ]]; then
    preflight
    [[ "$mode" != --check ]] || exit 0
    command -v docker >/dev/null || die "The OrbStack Docker CLI is unavailable."
    mkdir -p "$results"
    if ! (exec 9>>"$lock"; /usr/bin/lockf -s -t 0 9); then show_active; exit 75; fi
    out="$(mktemp -d "$results/$name-matrix-$(date +%Y%m%d-%H%M%S)-XXXXXX")"
    runtime="$out/launcher"
    mkdir "$runtime"
    cp "$0" "$runtime/host.sh"
    cp -R "$bundle/runner" "$runtime/"
    : > "$out/host.log"
    # Separate stdin, stdout and stderr from the controlling terminal. The worker
    # owns its own machine-sleep assertion for its entire lifetime.
    /usr/bin/nohup /usr/bin/caffeinate -is /bin/bash "$runtime/host.sh" "$release" "$runtime" \
        --supervise "$out" </dev/null >>"$out/host.log" 2>&1 &
    worker=$!
    # A supervisor validates its lock before it announces ownership. Report a
    # startup failure to the calling terminal, including simultaneous launches.
    for ((i=0; i<50; i++)); do
        [[ ! -f "$out/supervisor.pid" ]] || break
        if [[ -f "$out/host-exit.code" ]] || ! kill -0 "$worker" 2>/dev/null; then
            cat "$out/host.log"; wait "$worker"; exit $?
        fi
        sleep 0.1
    done
    echo "Results: $out"
    printf 'Follow the run: tail -f %q\n' "$out/host.log"
    if [[ "$mode" == --foreground ]]; then
        tail -n +1 -f "$out/host.log" &
        follower=$!
        trap 'kill "$follower" 2>/dev/null || true' EXIT
        trap 'exit 130' INT TERM
        wait "$worker" || { rc=$?; tail -n 3 "$out/host.log"; exit "$rc"; }
        tail -n 3 "$out/host.log"
    fi
    exit 0
fi

out="$2"
run="${out##*/}"
cidfile="$out/container.id"
cancelled() {
    trap '' INT TERM
    echo "Supervisor received a termination request."
    if [[ -s "$cidfile" ]]; then docker stop -t 15 "$(cat "$cidfile")" || true; fi
    exit 130
}
verify_export() (
    local stage="$out/verified-export" file
    local -a members
    members=("$name.syx" "$name.syx.gate.json" coverage.json waverider_code.json matrix-roster.json
        matrix-evidence/matrix-fx-routing.json matrix-evidence/matrix-machines-menus.json
        matrix-evidence/matrix-mix-controls.json)
    if [[ -e "$out/CLEARED" || -L "$out/CLEARED" ]]; then
        echo "Results already contain a published directory."
        return 1
    fi
    cd "$stage" || return 1
    for file in "${members[@]}" SHA256SUMS; do
        [[ -f "$file" && -s "$file" && ! -L "$file" ]] || { echo "Missing staged export file: $file"; return 1; }
    done
    [[ "$(/usr/bin/awk 'END {print NR}' SHA256SUMS)" == "${#members[@]}" ]] || { echo "Unexpected export manifest size."; return 1; }
    for file in "${members[@]}"; do
        /usr/bin/awk -v f="$file" 'substr($0,67)==f || substr($0,67)=="./"f {n++} END {exit(n!=1)}' SHA256SUMS ||
            { echo "Missing or repeated manifest entry: $file"; return 1; }
    done
    /usr/bin/shasum -a 256 -c SHA256SUMS || return 1
    [[ "$(sha256 "$name.syx")" == "$digest" ]] || { echo "Published image differs from the pinned RC7 build."; return 1; }
    mv "$stage" "$out/CLEARED"
)
finish() {
    local rc=$? cleared="$out/CLEARED"
    trap - EXIT
    set +e
    if [[ $rc -eq 0 ]]; then
        if ! verify_export > "$out/host-export-check.log" 2>&1; then
            tail -n 6 "$out/host-export-check.log"
            echo "Host export verification failed."
            rc=2
        fi
    fi
    if [[ $rc -ne 0 ]]; then
        if [[ -s "$cidfile" && ! -s "$out/container-state.json" ]]; then
            if docker inspect --format '{{json .State}}' "$(cat "$cidfile")" > "$out/container-state.tmp"; then
                mv "$out/container-state.tmp" "$out/container-state.json"
                docker logs "$(cat "$cidfile")" > "$out/container.log" 2>&1
            fi
        fi
        if [[ -d "$cleared" ]]; then mv "$cleared" "$out/withheld-export"; fi
        if [[ -f "$out/SUMMARY.txt" ]]; then mv "$out/SUMMARY.txt" "$out/container-final-summary.txt"; fi
        if [[ -f "$out/summary.json" ]]; then mv "$out/summary.json" "$out/container-final-summary.json"; fi
        printf 'NOT CLEARED. Host exit %s. See host.log and container-state.json if available.\n' "$rc" > "$out/SUMMARY.txt"
        printf '{"cleared":false,"host_exit":%s}\n' "$rc" > "$out/summary.json"
    fi
    echo "$rc" > "$out/host-exit.code"
    if [[ -f "$out/SUMMARY.txt" ]]; then head -1 "$out/SUMMARY.txt"; fi
    if [[ $rc -eq 0 ]]; then echo "Verified RC7 firmware and receipts: $cleared"; fi
    if (cd "$results" && /usr/bin/zip -q -r "$run.zip" "$run" -x '*.syx' "$run/launcher/*"); then
        echo "Results ZIP: $out.zip"
    else
        echo "Diagnostics ZIP could not be created. The individual reports are in $out."
    fi
    exit "$rc"
}
trap finish EXIT
trap '' HUP
trap cancelled INT TERM
exec 9>>"$lock"
if ! /usr/bin/lockf -s -t 0 9; then show_active; exit 75; fi
echo "$out" > "$active.$$"
mv "$active.$$" "$active"
echo "$$" > "$out/supervisor.pid"
preflight
orbstack_ready() {
    [[ "$(/usr/bin/curl --silent --fail --max-time 2 --unix-socket "$HOME/.orbstack/run/docker.sock" http://localhost/_ping)" == OK ]]
}
if ! orbstack_ready; then
    echo "Starting OrbStack."
    /usr/bin/open -g -a OrbStack || die "Unable to open OrbStack."
    deadline=$((SECONDS + 90))
    until orbstack_ready; do
        (( SECONDS < deadline )) || die "OrbStack's Docker engine was unavailable for 90 seconds."
        sleep 2
    done
fi
key="$(cat "$bench/PARTS.sha256" "$bench/Dockerfile" | /usr/bin/shasum -a 256 | cut -c1-12)"
image="${DN2_BENCH_IMAGE:-dn2bench:base-$key}"
docker image inspect "$image" >/dev/null || die "Offline Docker image unavailable: $image"
if docker container inspect "$container" >/dev/null 2>&1; then
    prior_state="$(docker inspect --format '{{.State.Status}}' "$container")"
    prior_hash="$(docker inspect --format '{{index .Config.Labels "dn2.rc7-candidate"}}' "$container")"
    if [[ "$prior_state" == exited && "$prior_hash" == "$digest" ]]; then
        # A supervisor that lost contact may leave a stopped test container.
        # Keep its logs and filesystem while releasing the name for this run.
        prior_id="$(docker inspect --format '{{.Id}}' "$container")"
        retained="dn2mod-rc7-retained-${prior_id:0:12}"
        docker rename "$prior_id" "$retained"
        echo "Previous stopped RC7 container retained as $retained."
    else
        echo "An existing validator container holds the run name."
        docker inspect --format '{{.State.Status}} {{index .Config.Labels "dn2.results"}}' "$container"
        die "See its result folder before launching another run."
    fi
fi
cpus="$(/usr/sbin/sysctl -n hw.ncpu)"
[[ "$cpus" =~ ^[1-9][0-9]*$ ]] || die "Cannot determine the Mac CPU count."
echo "Testing RC7 with $cpus logical CPUs using $image."
docker create --name "$container" --label "dn2.results=$out" --label "dn2.rc7-candidate=$digest" --pull never --network none --platform linux/amd64 \
    --cidfile "$cidfile" --cpus="$cpus" --shm-size=4g \
    -e RUN_ID="$run" -e DN2_NCPU="$cpus" \
    -v "$release/source:/round-source:ro" -v "$release/runner:/release-runner:ro" \
    -v "$bundle/runner:/candidate-runner:ro" -v "$out:/results/$run" -v "$bench/overlay:/overlay:ro" \
    -v "$bench/MANIFEST.sha256:/manifest.sha256:ro" -v "$bench/bench/enter.sh:/enter.sh:ro" \
    --entrypoint /bin/bash "$image" /candidate-runner/inside.sh
cid="$(cat "$cidfile")"
docker start "$cid" > /dev/null
docker logs --follow "$cid" &
logs_pid=$!
# The CLI wait return code only describes the Docker request. Check the
# container's reported exit code separately and keep its OOM/error details.
for ((attempt=1; attempt<=6; attempt++)); do
    if docker wait "$cid" > "$out/container-exit.tmp" && \
            docker inspect --format '{{json .State}}' "$cid" > "$out/container-state.tmp"; then
        mv "$out/container-exit.tmp" "$out/container-exit.code"
        mv "$out/container-state.tmp" "$out/container-state.json"
        break
    fi
    echo "Docker wait/inspect interrupted (attempt $attempt). Container ID remains in $cidfile."
    if [[ $attempt -lt 6 ]]; then sleep 10; fi
done
if [[ ! -s "$out/container-state.json" ]]; then
    kill "$logs_pid" 2>/dev/null || true
    die "Docker did not return final state. Container retained: $cid"
fi
wait "$logs_pid" || echo "Live log stream ended early. See container.log."
docker logs "$cid" > "$out/container.log" 2>&1 || echo "The complete Docker log was unavailable."
rc="$(cat "$out/container-exit.code")"
[[ "$rc" =~ ^[0-9]+$ && "$rc" -le 255 ]] || die "Invalid container exit code: $rc. Container retained: $cid"
echo "Container exited $rc. State: $(cat "$out/container-state.json")"
docker rm "$cid" > /dev/null || echo "Container metadata retained: $cid"
exit "$rc"
