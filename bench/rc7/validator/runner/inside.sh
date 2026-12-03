#!/bin/bash
# Build and run only in the user's disposable M4 container.
set -eu
set -o pipefail
r="/results/${RUN_ID:?}"
d=/home/claude/dn2
export DN2_PY="$d/gate-venv/bin/python"
repo="$d/repo648t2"
runner=/candidate-runner
build=/bench/build/DN2mod-v0648t2-rc7.syx
mkdir -p "$r/setup" "$repo" /bench/build
DN2_CHECK_ONLY=1 bash /enter.sh > "$r/setup/bench-check.log" 2>&1
(cd /bench && git apply "$runner/sched.patch") > "$r/setup/scheduler.log" 2>&1
"$DN2_PY" "$runner/scheduler_patch.py" /bench/sched.py >> "$r/setup/scheduler.log" 2>&1
cp "$runner/costs.json" /bench/costs.json
# Only source inputs belong in this isolated run. Local emulation may have
# left cached passes, generated traces or host symlinks in out/.
tar -C /round-source --exclude=./out --exclude=./.git -cf - . | tar -C "$repo" -xf -
cd "$repo"
if [[ -e "$d/repo/00_Resources" && ! -e 00_Resources ]]; then cp -a "$d/repo/00_Resources" .; fi
export DN2_REPO="$repo"
export DNFW_UI_PYTHON="$DN2_PY" DNFW_UI_EMU_PACKAGES="$d/digikit/.venv/lib/python3.12/site-packages"
export PATH="/opt/node22/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
export DT2_SECTIONS=../sec111 DT2_MAIN_IMG="$d/sec111/section_3_MAIN_OS.bin" DT2_SECTION7="$d/dt2s117/section_7_BLOB.bin"
export DT2_SYX="$d/Digitone_II_OS1.11.syx" MNM_OS="$d/mnm132/mnm_os1.32b.syx" MNM_GOLDEN="$d/mnm132/research/golden"
export MD_OS_BIN="$d/md163/md_uw_os1.63.bin" MD_GOLDEN="$d/md163/research/emu56k/golden"
export DNFW_DIGIKIT="$d/digikit" DNFW_DIGIKIT_SHARC="$d/digikit-wt-sharcemu"
export SELAS=/root/selache-target/release/selas SELMAP=/root/selmap-target/release/selmap
unset DN2_DRYRUN DN2_QUICK DN2_STEPS
"$DN2_PY" "$runner/install_gate.py" "$repo/scripts/ship_gate.py"
# Exercise the coupled DTIM check's Python environment before compiling or scheduling.
PYTHONPATH="$repo/src:$repo/scripts:$DNFW_DIGIKIT:$DNFW_DIGIKIT/tools:$DNFW_UI_EMU_PACKAGES${PYTHONPATH:+:$PYTHONPATH}" \
    "$DNFW_UI_PYTHON" - 2>&1 <<'NUMPY_CHECK' | tee "$r/setup/numpy.log"
import sys
import numpy as np
import verify_dtim_control_audio as dtim

samples = np.arange(1200, dtype=np.float64)
signal = np.sin(2 * np.pi * dtim.wet.INPUT_HZ * samples / dtim.wet.RATE)
hz = dtim.wet.measured_frequency(signal)
if hz is None or not np.isclose(hz, dtim.wet.INPUT_HZ):
    raise SystemExit(f"DTIM NumPy preflight failed: measured {hz} Hz, expected {dtim.wet.INPUT_HZ} Hz")
print(f"DTIM NumPy {np.__version__} ready in {sys.executable} ({np.__file__}); {hz:.2f} Hz measured")
NUMPY_CHECK
echo "Compiling RC7 from staged source."
"$DN2_PY" scripts/gen_mfx2_asm.py > "$r/setup/sharc-assembly.log" 2>&1
"$DN2_PY" scripts/gen_waverider_sharc.py --mfx2 >> "$r/setup/sharc-assembly.log" 2>&1
for saved in csrc/waverider/sharc/{mfx2,mfx2z}.{asm,json} src/dnfw/waverider/sharc_code.json; do
    cmp "/round-source/$saved" "$saved"
done
"$DN2_PY" scripts/gen_waverider_code.py > "$r/setup/gen.log" 2>&1
PYTHONPATH=src "$DN2_PY" -c 'from dnfw.cli.main import main; main()' mods apply "$DT2_SYX" --mod waverider -o "$build" > "$r/setup/build.log" 2>&1
sha256sum "$build" | tee "$r/setup/build.sha256"
expected=f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9
if [[ "$(cut -d' ' -f1 "$r/setup/build.sha256")" != "$expected" ]]; then
    echo "Rebuilt image differs from RC7. See setup/build.sha256." >&2
    exit 1
fi
# The partial workers share verified section bytes. The full gate decodes both images itself.
unset DNFW_GATE_SECTIONS
if section_dir="$(mktemp -d)" && DNFW_GATE_SECTIONS="$(PYTHONPATH=src "$DN2_PY" \
        scripts/gate_sections.py "$DT2_SYX" "$build" "$section_dir")"; then
    export DNFW_GATE_SECTIONS
else
    unset DNFW_GATE_SECTIONS
    echo "Using independent section decoding in each worker."
fi
# The bench script writes SUMMARY.txt but can return success after a failing step.
# Check the scheduler's complete record, SHARC identity and final gate before exporting anything.
rc=0
bash /bench/inside.sh "${build##*/}" || rc=$?
if [[ "$rc" -ne 0 ]]; then
    echo "Bench exited $rc" > "$r/verification.log"
elif PYTHONPATH="$repo/src" "$DN2_PY" "$runner/verify.py" "$r" "$build"; then
    # Rename a complete directory so a copy or disk failure cannot publish a partial build.
    stage="$(mktemp -d "$r/.export-XXXXXX")"
    trap 'rm -rf "$stage"' EXIT
    cp "$build" "$build.gate.json" src/dnfw/mods/waverider_code.json "$stage/"
    cp "$r/coverage.json" "$runner/matrix-roster.json" "$stage/"
    mkdir "$stage/matrix-evidence"
    for suite in matrix-fx-routing matrix-machines-menus matrix-mix-controls; do
        cp "$r/matrix-evidence/$suite.json" "$stage/matrix-evidence/"
    done
    (cd "$stage" && sha256sum ./*.syx ./*.json matrix-evidence/*.json > SHA256SUMS && sha256sum -c SHA256SUMS >/dev/null)
    [[ ! -e "$r/verified-export" ]]
    mv -T "$stage" "$r/verified-export"
    exit 0
fi
# Keep the original diagnostic summary for comparison if its clearance
# disagrees with the firmware receipt, or if the collector itself errored.
if [[ -s "$r/summary.json" ]]; then
    "$DN2_PY" - "$r" <<'PYTHON'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
summary_file = root / "summary.json"
summary = json.loads(summary_file.read_text())
if summary.get("cleared"):
    summary_file.rename(root / "bench-summary.json")
    summary.update(cleared=False, verdict=(root / "verification.log").read_text().strip())
    summary_file.write_text(json.dumps(summary, indent=2) + "\n")
PYTHON
fi
if [[ -s "$r/SUMMARY.txt" ]] && ! head -1 "$r/SUMMARY.txt" | grep -q 'NOT CLEARED'; then
    mv "$r/SUMMARY.txt" "$r/bench-summary.txt"
    { echo "NOT CLEARED. See verification.log and bench-summary.txt."; cat "$r/bench-summary.txt"; } > "$r/SUMMARY.txt"
fi
exit 1
