"""Every safety gate, on the exact .syx you will flash. Nothing is cleared without it.

    DT2_SECTIONS=/path/to/stock-1.11-sections \\
    python scripts/ship_gate.py Digitone_II_OS1.11.syx build.syx \\
        [--venv ../digikit/.venv/bin/python] [--digikit-sharc ../digikit-wt-sharcemu] \\
        [--only STEP[,STEP...]] [--list]

**The owner's rule (2026-10-11): every check, on every build, every time. No
exceptions, no "it's only a small change".** This script is that rule as code, so it
does not depend on anyone remembering it. It runs, in order, and stops at the first
failure:

1. **preflight** (`dnfw.safety`): stock input is OS 1.11 byte for byte; bootstrap,
   updater, metadata and Outbox untouched; signature valid; DSP program within the
   uploader's real limit.
2. **DSP identity**: if section 7 changed, it must be *exactly*
   `dnfw.waverider.dsp.section7(stock)` -- the image the SHARC gate runs. Otherwise the
   SHARC gate would be testing a different program from the one being flashed.
3. **SHARC runner** (`sharc_waverider_m5.py`, if section 7 changed): PERC and every
   filter and machine of ours bit-exact to its model, and types 0-4 bit-identical to stock.
4. **ColdFire instruction set** (`check_coldfire.py`): every `CODE` chunk the loader
   runs has no scale-8 addressing; and every hit in MAIN OS against stock lies past
   stock's end *and* outside every `CODE` chunk (i.e. in data that never executes).
5. **boot from reset** (`emu_boot_check.py`): boots and draws its UI, no fault (v0.37: and the
   start-up animation's first frame is s!Rwa²'s).
5c. **repacked sections** (v0.636, upstream v0.65's `emu_depack_check.py`, docs/packer.md): the
   instrument's own aPLib depacker (the bootstrap's, run in the emulator) gives back exactly our
   bytes for every compressed section the build changed; one flipped byte does not.
5b. **start-up animation** (v0.37, `emu_aniz_check.py`): from the snapshot before the intro,
   with the build's hook and appended area installed, every frame (v0.39: 38, his own), each his, in
   order, to the intro's last frame.
6. **engine + LOAD/SAVE** (`emu_boot_engine.py`): the evaluator runs clean under the
   real loader; CODE chunks intact; machine types survive a SAVE/LOAD round trip.
6b. **sample link** (v0.16, `emu_waverider_menu.py`'s `link16`): on the ColdFire, the
   +Drive's pool image loads into a Python DSP over the fast link (one packet lost and
   resent), commands included; with nothing getting through, the loader stops; a
   recording comes back over TDM and is written to a Python +Drive. Every byte checked,
   and every period the frame's routing words (0xa5a..) are stock's (v0.20). v0.38 (`live`):
   22 samples added live and 3 recordings, one after another, each into the first empty
   slot past the power-on count; each must play by the DSP's own rule (`slot_plays`: the
   magic, the count, the entry), its frames the image's; a recording while it records.
6p. **per-project pools** (v0.38, `emu_waverider_menu.py`'s `link16` `pools`, scripts/emu_pools.py):
   the OS's LOAD, NEW and SAVE AS through the build's detours; each project its own slots, the
   legacy pool for old ones; power cuts after every sector; the DSP never another project's sample.
6e. **ERASE MOD DATA** (v0.39, `emu_erase.py`, docs/erase-mod-data.md): through the real keys
   (+DRIVE, RIGHT, two questions; NO at either erases nothing) and link command 28, on a Python
   +Drive logging every command: TRIM only in the mod's four regions, covering them exactly,
   headers first; stock areas and gaps byte-identical; everything reads erased; no write
   after the first TRIM; a bad card and a TRIM error fail at their sector; a power-on after
   cuts at seven points boots with an empty pool, and after the whole erase as a fresh install.
6d2. **stock NAME screen** (v0.54, `emu_waverider_menu.py`, docs/name-screen.md): after TRIM's YES the
   DN2's own NameView is up, opened once and drawn; its NO goes on to ASSIGN without a name. The negative
   control clears the main view pointer: our own naming screen stands in (the fallback). The recorder
   flow (6d) spells a name with the stock screen's own keys and its YES names the recording.
6s. **DIRECT JUMP** (`emu_jump.py`, docs/jump.md): the sequencer ticked through stock's own ISR;
   off is stock's state every tick; on, every track goes on from its own step (Elektron's rule); a cue
   that is not the PTN view's stays stock's; the setting persists in its sector.
6q. **UI fuzz** (v0.33, `emu_fuzz_ui.py`): the sample pages driven at random, two seeds.
   v0.34 (docs/timing-model.md): with the audio interrupt firing on its own at its real
   cadence through the real vectors, preempting the mod's UI code; a CPU exception, the
   interrupt no longer delivered, or audio frames overrunning their budget fail a seed.
6s. **parameter slides** (`emu_slides.py`, the build and stock 1.11): a slide's ramp exact per
   frame and landing on the locks; SLIDE off and every lock table identical to stock's.
   ep/va: the VA synth's continuous controls slide onto the lock (one on FM Tone's slot 58), a choice steps.
6f. **the VA synth** (ep/va, `emu_waverider_menu.py`, dnfw.va.machines): MACHINE SEL's commit to it
   writes its defaults, and TRK + CLEAR brings them back; its five pages drawn (labels, knobs,
   choice boxes); a p-locked control lit as stock lights one (a WaveTone and an FM Tone record); SYN
   held shows its values; each of its 40 records named for the LFO list.
7. **unit tests** (`pytest -m "not slow"` on the safety, mod, PERC and filter tests; v0.38: on
   both cores, pytest-xdist `-n 2 --dist load`, the same tests and the same pass line).

The SHARC runner's parts (v0.34): decode/map/voice/guard, stress (K = 3 and the memory-cost
clock), garbage, **wipe** (the output guard really resets a poisoned voice and records it),
smp, link/rec/pvmix/tdm, stock (ping until v0.44), mnm/frame.

Only if all pass does it write `BUILD.gate.json` beside the build (the build's
sha256, each gate's result, the date) and print `CLEARED TO FLASH`. Anything else
prints `DO NOT FLASH` and exits non-zero. A build changed after its gate needs a new
gate: the record names the sha256 it cleared.

0.648-t13 (owner, 2026-12-08): a failed step no longer stops the run. It is recorded, every later step still
runs, and the run ends with `GATE FAILED` listing every failed step (exit 1, no record beside the build), with every
step's result in `logs/gate-results.json`. A step that raises fails alone (its traceback in `logs/crash-*.log`).
`DNFW_GATE_STOP_AT_FIRST=1` restores the old stop at the first failure.

It takes about an hour, mostly the two ColdFire emulator runs. Run it unattended.

**v0.25 (the owner's go-ahead, 2026-10-25): the SHARC runner runs beside the ColdFire
steps, and a long step's pass is reused only when nothing it read has changed**
(`scripts/gate_cache.py`): every file its processes opened, the directories they listed,
the native libraries and programs they ran, and this script's own inputs, each hashed
(sha256) when it passed. One differing byte, or a file gone, and the step runs again. The
record says which steps were reused and from which pass.

**v0.38 (owner, 2026-11-01): faster, with nothing less checked.** The numbers above name the
steps; they run in this order (`--list`; 0.648-t13: route-click, the routed-track click fix's tests,
before preflight, not stopping the run on a failure): preflight, ColdFire code current, the build is this
tree's, DSP identity, DSP hardware rules, the C symbols in the layout, the ColdFire instruction
set, then the unit tests (both cores), then the SHARC runner starts beside the ColdFire emulator
steps, which run quickest first and the hour-long dead link last. The SHARC runner's parts run
quickest first too, and a part that fails stops the gate when the ColdFire step under way ends,
not an hour later. Every check is the same one, on the same inputs: the order is all that moved.

`--only STEP[,STEP...]` runs just those steps on the build (a SHARC runner step's name, e.g.
`chords`, names its part). Each step's pass goes into the same reuse cache, traced exactly as in
a full run (the setup, which makes every step's commands, runs whole either way, so a step's
commands and this script's own inputs are the same). It never prints the clearance and never
writes the build's `.gate.json`: only a full run clears a build.

The workflow: when a change touches a step's inputs, run that step alone with `--only` first,
until it passes. Then run the full gate, and make no edit to a test or a script while it runs:
the full run reuses the standalone passes only while nothing they read has changed.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from dnfw import safety                                    # noqa: E402
from dnfw.cli.files import read_image                      # noqa: E402
from dnfw.firmware.load import load                        # noqa: E402
from dnfw.mods import platform                             # noqa: E402
from dnfw.patch import area                                # noqa: E402
from dnfw.waverider import dsp                             # noqa: E402

sys.path.insert(0, str(HERE))
import gate_cache                                          # noqa: E402
import gate_parallel                                       # noqa: E402
import gate_sections                                       # noqa: E402
# Validators are setup inputs for every run, including --only cache keys.
import mnm_regression                                      # noqa: E402
import emu_t8_fx_frame                                     # noqa: E402,F401
import t8_dcut_validation                                  # noqa: E402,F401
import t8_stress_validation                                # noqa: E402,F401
import t8_native_clip                                      # noqa: E402,F401
import t8_amp_validation                                   # noqa: E402,F401
import emu_t24_fx_return                                  # noqa: E402,F401

MAIN_BASE = 0x40000400
# CODE chunks that hold only data, reached through a pointer and never jumped to.
# Each is listed by name, on purpose: a chunk is assumed to execute unless it is here.
DATA_ONLY: dict[int, str] = {       # (Waverider's wave-display bytes were one, until v0.11)
    # the Monomachine build: the tables csrc/sampler/link.c sends the DSP at power-on (read
    # as bytes from TABLE_LOAD, never called; dnfw.mods.waverider._tables)
    0x47000000: "the DSP's tables, sent at power-on by the sample link (data, never called)",
}


def code_ranges() -> dict[int, list[tuple[int, int]]]:
    """CODE chunks whose code and data the build itself has recorded: {load: [(start,
    end)]}, the ranges that execute. Waverider's page chunk is assembly (is_wr up to its
    label table) and then C (C_LOAD up to __text_end); between and after them are its
    descriptors, strings, rodata and data, which a scan would misread as instructions
    (W2: a descriptor's two pointers read as `and.l %d0,%a4@(70,%d4:w:8)`). Any other
    CODE chunk is checked whole."""
    lay = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
    out = {lay["is_wr"]: [(lay["is_wr"], lay["labels"])],
           lay["c_load"]: [(lay["c_load"], lay["c_text_end"])]}      # v0.13: a chunk of its own
    if "mchunk_code_end" in lay:  # the machines chunk: the shims, then strings and tables
        out[lay["slot_shim"]] = [(lay["slot_shim"], lay["name_long_5"])]
    if "mfx_slot" in lay:         # v0.632, the effects' chunk: its shims, then its list, names and table
        out[lay["mfx_slot"]] = [(lay["mfx_slot"], lay["mfx_code_end"])]
    elif "dspup_free" in lay:     # quasmod 1.0: that chunk is the DSP uploader's shim alone
        out[lay["dspup_free"]] = [(lay["dspup_free"], lay["mfx_code_end"])]
    return out
# v0.40 (owner, 2026-11-05): the one build the missing Monomachine golden runs may be excepted
# for -- its DSP image (section 7) and the MnM code and test as they were at v0.39 (dbbe804).
# Any change to these ends the exception: the golden runs must exist again.
MNM_EXC_SEC7 = "1864d691b2f91bc8006580ab4a07701b1b7644be67fb1f5663429aabc7496ed0"
MNM_EXC_TREES = {"src/dnfw/mnm": "c27c4179af8142a94794fcafac097b5b99edd267",
                 "test/test_mnm.py": "cbe70e82073139d8f21ba0bb58972a927ef74016"}
# without the golden runs test_mnm collects only its 8 tests that need none (they skip as a
# module); its 366 golden cases are not collected at all (measured on v0.39's tree, 2026-11-05)
MNM_EXC_REST = 8
TESTS = ["test/test_safety.py", "test/test_mods_list.py", "test/test_mods_platform.py",
         "test/test_waverider_mod.py", "test/test_waverider_dsp.py",
         "test/test_waverider_pages.py",                    # v0.45: test_ping_coldfire/_live dropped with PING
         "test/test_mfx.py", "test/test_mfx_coldfire.py",   # v0.632: the Monomachine effects in the filter slot
         "test/test_shft_live.py", "test/test_mnm.py",
         "test/test_gran_live.py", "test/test_perc_live.py", "test/test_sampler.py",
         # ep/stretch: SMEAR (De-Pattern's RIFT machine) and its model
         "test/test_smear_ddr.py", "test/test_smear_fft.py", "test/test_smear_grn.py", "test/test_smear_live.py",
         "test/test_smear_program.py", "test/test_smear_voice.py", "test/test_smear_stage.py",
         "test/test_tstretch.py",                           # ep/stretch: TSTRETCH (heavylight's keyframe stretch)
         "test/test_sources.py", "test/test_md_ui.py", "test/test_patcher.py",
         "test/test_sampler_relatch.py", "test/test_pools.py",
         "test/test_gate_cache_foreign.py",                 # v0.48: the cache's cross-worktree guard and its control
         "test/test_slides.py",
         "test/test_libtree.py", "test/test_web_tool.py",   # v0.40: nested folders (the model, the page's levels)
         "test/test_mfx2.py",                               # v0.637: the effects ported from the MnM's DSP
         "test/test_lfo_stress.py",                         # v0.637: an LFO at full depth on every new machine
         "test/test_ddrw_dispatch.py",
         "test/test_mnmchain.py",
         "test/test_mfx2_tracks.py",                        # v0.640: one effect a track, ROUTE AUDIO TO, FX machine
         "test/test_route_layout.py",
         "test/test_va_coldfire.py"]                       # v0.640: the routing screen's layout (native build)                           # v0.637: MNM FILT and MNM DLY (dnfw.mfx2.mnmchain)                      # v0.637: DDRW's own host (TIME, BR)
# v0.647: item regressions remain part of the future exact-file gate.
TESTS += [
    "test/test_bug03_lock_delta.py",
    "test/test_bug03_sound_lock_travel.py",
    "test/test_bug04_overload_diagnostic.py",
    "test/test_bug06_oneshot_dsp.py",
    "test/test_bug07_undo_routes.py",
    "test/test_bug09_transpose_preview.py",
    "test/test_bug10_dens_dsp.py",
    "test/test_fr05_upstream_optimizations.py",
    "test/test_panel_uart_irq.py",
    "test/test_md.py",
    "test/test_v0647_attack_defaults.py",
    "test/test_v0647_bug01_zoom.py",
    "test/test_v0647_bug02_lock_keys.py",
    "test/test_v0647_bug05_dtim.py",
    "test/test_v0647_bug08_delay.py",
    "test/test_v0647_fr01_auto_preview.py",
    "test/test_v0647_fr02_stereo.py",
    "test/test_v0647_fr03_dtim_snap.py",
    "test/test_v0649_dsp_speedups.py",                 # v0.649: the DSP speed-ups' contracts (docs/dsp-speedups-v0649.md)
    "test/test_t8_dcut.py",                           # signed cutoff and exact saved-delay audio
    "test/test_t9_dtim_feedback.py",                    # T6 feedback words; T8 is a failing negative control
    "test/test_t8_dcut_sweeps.py",                    # signed sweeps preserve every DTIM state word
    "test/test_t8_dcut_reads.py",                     # unsigned cutoff readers, other controls unchanged
    "test/test_t8_dcut_modulation.py",           # unsigned HP range through scoped native modulation
    "test/test_t8_dcut_locks.py",                # HP eligibility through native lock recount/copy
    "test/test_t8_guard_membership.py",              # exact admission accounting, cheaper classification
    "test/test_t8_perc_dispatch.py",                 # identical voice dispatch for all native type words
    "test/test_t8_link_packet.py",                   # every sample-link word, checksum and write order
    "test/test_t8_voice_order.py",                   # exact voice priority, less ordered-slot bookkeeping
    "test/test_t8_sid_identity.py",                  # exact T6 SID audio, lower instruction cost
    "test/test_t8_reverb_identity.py",               # exact reverb audio/state with less bookkeeping
    "test/test_t8_fx_frame.py",                      # native global FX fixture and source identities
    "test/test_t8_amp_validation.py",                # both routed reverb recipients and real trigger evidence
    "test/test_t8_recorder_staging.py",              # exact recorder audio/PCM/report staging with less bookkeeping
    "test/test_t8_stress_audio.py",                  # distinguish a varying stereo master from DC or silence
    "test/test_t8_native_fixture_validation.py",     # reject incomplete native ISA/init/input evidence
    "test/test_t8_gate_validation.py",               # execute gate validator and reject incomplete/tampered reports
    "test/test_t8_stereo_hot_state.py",              # address-only saves in verified boot-zeroed L1
    "test/test_t8_stereo_lookup.py",                 # exact empty/populated stereo lookup contracts
    "test/test_t8_route_bookkeeping.py",             # exact routing fan-in, fewer DDR accesses
    "test/test_t8_route_validation.py",              # exact ordered routes, carrier checks and fan-out cap
    "test/test_t8_fx_signatures.py",                 # FX zero signatures equal ordinary scans, even with unequal pointers
    "test/test_t10_inject_identity.py",              # 0.648-t10: ping's one-pass inject, word for word T10a's
    "test/test_t11_route_cpu.py",                    # 0.648-t11: the routing screen's CPU limit = the DSP's estimates
    "test/test_t11_guard_floors.py",                 # 0.648-t11: the Monomachine machines' own guard floors
    "test/test_t11_speedups_identity.py",            # 0.648-t11: the speedups word for word t11's; delay untouched; 3P/32
    "test/test_t12_samp_live_lock.py",               # 0.648-t12: SAMP's knob records LIVE locks; nothing else changed
    "test/test_t13_keep_going.py",                   # 0.648-t13: a failed step is recorded and the gate goes on
    "test/test_mnm_regression.py",                   # T25: port baselines and report validation
    "test/test_t15_overload_cap.py",                 # 0.648-t15: the effects' frame cap, its assembly against the formula
    "test/test_t16_dynamix.py",                      # 0.648-t16: MnM Dynamix against the Monomachine's; 48k, bounds, tables
    "test/test_t17_gnd.py",                          # 0.648-t17: GND-SIN/NOIS registered; every other machine T16's; ghost logo
    "test/test_t17_swave.py",                        # 0.648-t17: SWAVE SAW/PULS/ENS: pitch, voice path, bounds, memory, logo
    "test/test_t17_settle.py",                       # T17 round 2: the guard's settled-voice estimate (run mode)
    "test/test_slice_keys.py",                       # T17 round 3: the slice keyboard (slice_keys.h) and the DSP's slice
    "test/test_t18_mdly_eqsrr.py",                   # 0.648-t18: MnM Delay's EQ and SRR; the delay reads every register as before
    "test/test_t18_gnd_logo.py",                     # 0.648-t18: MACHINE SEL's Monomachine logo for GND-SIN and GND-NOIS
    "test/test_t19_browser.py",                      # T19: bounded folder scans, nested edits and bank A
    "test/test_t20_retrigger.py",                    # T20: reader phases, L1 bounds, routing, silent tails
    "test/test_t21_fx_level.py",                     # T21: FX SRC and native level
    "test/test_t22_browser.py",                      # T22: full index, cold lookups, marks, WOFS
    "test/test_t23_panel.py",                        # T23: sample D reversals and scheduler failures
    "test/test_t24_fx_sum.py",                       # T24: completed FX feeds, signal shape and invalid data
    "test/test_t24_route_load.py",                   # T24: check delivery and playback cost together
    "test/test_t24_native_return.py",                # T24: native last-return and provenance failures
    "test/test_t27_slicemode.py",                    # 0.648-t27: SLICES's judge, its gate step, symbols and patch sites
    "test/test_t29_sampler.py",
    "test/test_t29_gate.py",
]
# 0.648-t13 (owner, 2026-12-07: "You'll add it as part of the final gate in the very beginning of the run"):
# the routed-track click fix's tests, the gate's first step (route-click), before preflight
ROUTE_CLICK_TESTS = [
    "test/test_t13_route_click.py",                  # the click, against T12's _gather (test/data/t13, verbatim)
    "test/test_mfx2_tracks.py",                      # the tracks, routes and FX machine around _gather
    "test/test_t8_route_bookkeeping.py",             # exact routing, whole frames with flags and moved voices
    "test/test_t10_inject_identity.py",              # ping's inject, word for word
    "test/test_t11_speedups_identity.py",            # T11's speedups word for word; the delay machine's sources pinned
]
ROUTE_CLICK_NAME = "T13 routed-track click: the carrier's fade before the sum, against T12 (unit tests, first)"
HIT =re.compile(r"^\s+([0-9a-f]{8}):", re.M)

# v0.38 (owner, 2026-11-01): the steps by name, for --only and --list, in the order a full run
# takes them. The quick ones, and those new code most often fails, first, so a failure shows
# in minutes; the SHARC runner (gate_sharc.parts(), names "sharc:...") starts after the unit
# tests, on its own core beside the ColdFire emulator steps, and a part that fails stops the
# gate at the next step's end. What each step checks is unchanged, and the steps that are
# never reused (preflight to the ColdFire instruction set) stay so.
FIRST = (("route-click", ROUTE_CLICK_NAME + " (never reused)"),     # 0.648-t13: the very first step
         ("preflight", "preflight (never reused)"),
         ("code-fresh", "ColdFire code current (never reused)"),
         ("rebuild", "the build is this tree's (never reused)"),
         ("dsp-identity", "DSP identity (never reused)"),
         ("hwrules", "DSP hardware rules (never reused)"),
         ("symbols", "every C-keyed check has its symbol in the layout (never reused)"),
         ("coldfire", "ColdFire instruction set, each code chunk and MAIN OS (never reused)"),
         ("overbridge", "Overbridge's code untouched (never reused)"),
         ("unit", "unit tests, both cores (pytest-xdist)"))
# the ColdFire emulator steps: (id, the gate's name), quickest first (v0.37's timings), the
# hour-long dead link last
EMU = (("meter", "DSP load meter (ColdFire)"),
       # v0.645 (owner, 2026-11-27: the FX chains' artifact, load and overruns; routing switched mid-note):
       # scripts/emu_fx_load.py --check on the DSP (the SHARC emulator, the unit's frame timing modelled)
       ("fxload-route", "routing switched mid-note; MnM Filter exact; an FX track's notes on new voices (SHARC)"),
       ("fxload-chain", "routed FX chains: the guard and the effects' deadline, no overrun (SHARC)"),
       ("fxload-sampler", "the Digitakt's sample machines into MnM Reverb, routed and in their own slot (SHARC)"),
       ("fxload-load", "routed FX chains in a fuller project: no frame overrun (SHARC)"),
       ("fxload-longchain", "T11 long FX chains (5 and 8 x MnM F+D, 6 x Reverb): none left dry, no overrun (SHARC)"),
       # 0.648-t15 (owner, 2026-12-09: "Main goal: No overruns"): projects past any the gate held (emu_fx_load OVERLOAD)
       ("fxload-xreverb", "T15 overload: 6 x Reverb chained with 6 FM Tone, 6 WERP or 3 + 3 tracks: no overrun, "
                          "every block at most 0.97 of the frame (SHARC)"),
       ("fxload-xmix", "T15 overload: 7 x MnM F+D with 5 FM Tone; 8 WERP into Filter -> Reverb: no overrun, "
                       "every block at most 0.97 of the frame (SHARC)"),
       # 0.648-t16 (owner, 2026-12-09: FX-DYNAMIX, "Most Important one")
       ("dynamix-ref", "T16 MnM Dynamix against the Monomachine: the model its code word for word, the DSP code on all "
                       "180 cases at each floor"),
       ("fxload-dynamix", "T16 MnM Dynamix chained 2, 6 and 8 (none left dry, its estimate held to its cost); Filter -> "
                          "Dynamix -> Reverb (SHARC)"),
       ("fxload-xdynamix", "T16 overload: 8 x MnM Dynamix with 4 FM Tone: no overrun, every block at most 0.97 of the "
                           "frame (SHARC)"),
       # 0.648-t17 (owner, 2026-12-09: GND-SIN, GND-NOIS; "MUST MATCH MONOMACHINE DSP", "no overruns")
       ("gnd-ref", "T25 GND regression against T18 port: 160 deterministic cases, controls and costs"),
       ("gnd-overload", "T17 GND voices: 4 (none left out); 15 at once; 6 x Reverb with 6 GND tracks: no overrun, "
                        "every block at most 0.97 of the frame (SHARC)"),
       # 0.648-t17 (owner, 2026-12-09: SWAVE-SAW, SWAVE-PUL, SWAVE-ENS with chorus)
       ("swave-ref", "T25 SWAVE regression against T18 port: 416 deterministic cases including chorus, controls and costs"),
       # 0.648-t18 (owner, 2026-12-11: "add EQF, EQG, and SRR for the delay parameters"; option 2)
       ("mdly-eqsrr-ref", "T25 delay EQ and SRR regression against T18 port: 448 deterministic cases, controls and costs"),
       ("fxload-mdly", "T18 MnM Delay with EQ and SRR chained 2, 6 and 8 (none left dry, its estimate held to its cost); "
                       "Filter -> Delay -> Reverb (SHARC)"),
       ("fxload-xmdly", "T18 overload: 8 x MnM Delay with EQ and SRR, with 4 FM Tone: no overrun, every block at most "
                        "0.97 of the frame (SHARC)"),
       ("swave-exact", "T17 SWAVE's DSP code word for word its model in the SHARC runner: defaults, every knob up "
                       "and down, heaviest knobs on the top note retriggered with knobs turning, the kernel copied at "
                       "power-on and lost (SHARC)"),
       ("swave-overload", "T17 SWAVE voices: 4 (none left out); 15 at once, heaviest on the top note; 6 x Reverb with "
                          "6 SWAVE tracks: no overrun, every block at most 0.97 of the frame (SHARC)"),
       ("dsp-upload", "T16 DSP program upload through the 2 MiB buffer: every byte pushed is section 7's, the heap and "
                      "the freed block as before (ColdFire)"),
       ("voicecost-mnmA", "T11 Monomachine floors: SID, WAVE, DDRW, DENS worst block within floor / 1.25 (SHARC)"),
       ("voicecost-mnmB", "T11 Monomachine floors: VO-6 and FM+ worst block within floor / 1.25 (SHARC)"),
       ("voicecost-mnmC", "T17 Monomachine floors: GND-SIN and GND-NOIS worst block within floor / 1.25 (SHARC)"),
       ("voicecost-mnmD", "T17 Monomachine floors: SWAVE-SAW, SWAVE-PULS, SWAVE-ENS (defaults) worst block within "
                          "floor / 1.25 (SHARC)"),
       ("voicecost-mnmDX", "T17 Monomachine floors: SWAVE-SAW, SWAVE-PULS, SWAVE-ENS, heaviest knobs on the top note, "
                           "worst block within floor / 1.25 (SHARC)"),
       ("voicecost-smpA", "T11 sample voices: WERP, STRETCH, REPITCH: single-note blocks within FLOOR_SMP, retriggers x 1.25 (SHARC)"),
       ("voicecost-smpB", "T11 sample voices: GRID, SLICE: single-note blocks within FLOOR_SMP, retriggers x 1.25 (SHARC)"),
       # T17 round 2 (owner, 2026-12-10: "tries to reduce dropouts and like audio mutes ... more accurate")
       ("settle-mnmA", "T17 round 2 guard estimate: SID, WAVE, DDRW, DENS never cost more than the guard expected where it expected less than T17 (settled: 1.5 x their last two blocks, at most T17's); each settles; no more left out than T17 (SHARC)"),
       ("settle-mnmB", "T17 round 2 guard estimate: VO-6 and FM+ never cost more than the guard expected where it expected less than T17 (settled: 1.5 x their last two blocks, at most T17's); each settles; no more left out than T17 (SHARC)"),
       ("settle-mnmC", "T17 round 2 guard estimate: GND-SIN and GND-NOIS never cost more than the guard expected where it expected less than T17 (settled: 1.5 x their last two blocks, at most T17's); each settles; no more left out than T17 (SHARC)"),
       ("settle-mnmD", "T17 round 2 guard estimate: SWAVE-SAW, SWAVE-PULS, SWAVE-ENS (defaults) never cost more than the guard expected where it expected less than T17 (settled: 1.5 x their last two blocks, at most T17's); each settles; no more left out than T17 (SHARC)"),
       ("settle-mnmDX", "T17 round 2 guard estimate: SWAVE-SAW, SWAVE-PULS, SWAVE-ENS (heaviest, top note) never cost more than the guard expected where it expected less than T17; each settles; no more left out than T17 (SHARC)"),
       ("settle-sweepA", "T17 round 2 guard estimate, knobs and note swung with no note between: SID, WAVE, DDRW, DENS never cost more than the guard expected where it expected less than T17; no more left out than T17 (SHARC)"),
       ("settle-sweepB", "T17 round 2 guard estimate, knobs and note swung with no note between: VO-6 and FM+ never cost more than the guard expected where it expected less than T17; no more left out than T17 (SHARC)"),
       ("settle-sweepC", "T17 round 2 guard estimate, knobs and note swung with no note between: GND-SIN and GND-NOIS never cost more than the guard expected where it expected less than T17; no more left out than T17 (SHARC)"),
       ("settle-sweepD", "T17 round 2 guard estimate, knobs and note swung with no note between: SWAVE-SAW, SWAVE-PULS, SWAVE-ENS (defaults) never cost more than the guard expected where it expected less than T17; no more left out than T17 (SHARC)"),
       ("held-LN", "T17 round 2: GND-NOIS held on tracks 8-15 while tracks 1-7 start notes: at least as many voice-blocks sound as T17 (held and all); no overrun (SHARC)"),
       ("held-LS", "T17 round 2: SWAVE-SAW held on tracks 8-12 while GND-NOIS on 1-7 start notes: at least as many voice-blocks sound as T17 (held and all); no overrun (SHARC)"),
       ("held-LM", "T17 round 2: GND-SIN held on tracks 5-15 while SWAVE-PULS on 1-4 start notes: at least as many voice-blocks sound as T17 (held and all); no overrun (SHARC)"),
       ("t8-reverb-amp", "T8 reverb FX trigger envelopes on assembled DSP (SHARC)"),
       ("t8-fx-stress", "T8 audible stock-FM and routed FX stress without dropped voices (SHARC)"),
       ("t8-encoders", "T8 PLAY locks and native encoder packets (ColdFire)"),
       ("t8-dcut", "T8 signed D CUT turns and saved locks (ColdFire)"),
       ("t8-dcut-frame", "T8 signed D CUT reaches the outbound DSP frame (ColdFire)"),
       ("keepsamp", "SAMP kept across sample machines (ColdFire)"),
       ("dtimplay", "BUG-05 microtimed DTIM lock playback (ColdFire)"),
       ("live-record", "live recording of notes and parameter locks across machines (ColdFire)"),
       ("samp-live-lock", "T12 SAMP turned in LIVE RECORDING: a lock per step on every sample machine, played back (ColdFire)"),
       ("delayctrl", "BUG-05 / FR-03 DTIM fine input and note divisions (ColdFire)"),
       ("dtim-wet", "Monomachine DTIM wet pitch, sample counts and instruction budget (SHARC)"),
       ("dtim-native", "DTIM playback against the original Monomachine DSP"),
       ("dtim-github", "Monomachine delay DSP sample-identical to GitHub v0.648 (SHARC)"),
       ("dtim-control-audio", "DTIM from physical encoder through sequencer and rendered audio"),
       # 0.648-t18 (owner, 2026-12-11: "Ensure encoder detent accuracy when parameter locking as well")
       ("plock-detents", "T23 parameter locks and encoder travel on MnM Delay, GND, stock FM and Multi-Mode, "
                         "WOFS endpoints on FILT and F+D, and continuous sample D on six DT2 engines (ColdFire)"),
       ("fx-level", "T21 FX SRC LEVEL/DATA reaches the active voice frame in both directions, A..H idle (ColdFire)"),
       ("functurn", "FUNC + turn (ColdFire)"),
       ("aniz", "start-up animation, every frame"),
       ("depack", "the instrument's own depacker on every repacked section"),
       ("recorder", "recorder screen (ColdFire)"),
       ("mnmpages", "Monomachine pages and detents (ColdFire)"),
       ("playdet", "PLAY choice quantization after panel input scaling (ColdFire)"),
       ("stfmt", "stereo format 2 (ColdFire)"),
       ("question", "stock questions and held keys (ColdFire)"),
       ("mnmdefaults", "Monomachine start values (ColdFire)"),
       ("va", "the VA synth: MACHINE SEL, 6 pages, p-locks, LFO names, TRK + CLEAR (ColdFire)"),
       ("alloc", "GRID allocate slice locks (ColdFire)"),
       ("multisel", "multi-select delete (ColdFire)"),
       ("unused", "SELECT UNUSED (ColdFire)"),
       ("hooks", "overlays let go (ColdFire)"),
       ("recflow", "recorder flow (ColdFire)"),
       ("stockname", "stock NAME screen: NO, and its fallback (ColdFire)"),
       ("slice", "SLICE menus and SLICES keys (ColdFire)"),
       ("slicekeys", "SLICE and GRID keyboard at SLCE NOTE: the first key plays slice 1 (ColdFire)"),   # 0.648-t17
       ("samplist", "sample list, browser, playhead (ColdFire)"),
       ("smear", "SMEAR: MACHINE SEL, its start, its two pages, LFO names (ColdFire)"),   # ep/stretch
       ("tstretch", "TSTRETCH: MACHINE SEL, its start, its two pages, LFO names (ColdFire)"),   # ep/stretch
       ("grid-gestures", "PAGE looping and trig parameter locks through the panel (ColdFire)"),
       ("grid-dsp", "GRID slice selection, playback boundaries and sample output (SHARC)"),
       ("slice-length-dsp", "SLICE length and note wrapping through rendered sample output (SHARC)"),
       ("slice-length-panel", "slice count on manual and sequenced note-on frames (ColdFire)"),
       # 0.648-t27 (owner, 2026-12-13: the Digitakt II's SLICES trig mode)
       ("slicemode", "T28 TRIG MODE SLICES: menu, keys, PAGE, lights, live-recorded locks, same-frame overlap (ColdFire)"),
       ("digitakt-src-turns", "Digitakt SRC encoder response and REPITCH parameters (ColdFire)"),
       # stereo lane (Eugene, 2026-12-19: per track STEREO / MONO, FUNC + D pushed, only on a sample machine's SRC page)
       ("sttoggle", "FUNC + D: a sample track's STEREO / MONO, only on its SRC page (ColdFire)"),
       ("samplerdisplay", "Digitakt machine SRC pages and stereo slice editor (ColdFire)"),
       ("sample-ui", "sample transpose badge and file preview actions (ColdFire)"),
       ("sample-picker", "bank A sample picker, held trigs and multi-select manager through the panel (ColdFire)"),
       ("trigsamp", "trig held + D: the sample list (ColdFire)"),
       ("colsw", "MACHINE SEL columns, SYN held (ColdFire)"),
       ("machines", "every machine through MACHINE SEL's own list; a power-on with ours on the tracks (ColdFire)"),
       ("drive", "+DRIVE browser (ColdFire)"),
       ("lpq", "LOAD TO PROJECT takes a whole selection (ColdFire)"),
       ("drivenav", "+DRIVE keys and long names (ColdFire)"),
       ("jump", "DIRECT JUMP (ColdFire)"),
       ("slides", "parameter slides (ColdFire)"),
       ("flexgone", "FLEX out: an older project's FLEX track and recorder trigs (ColdFire)"),   # v0.635: whole
       ("rectext", "RECORDER text inside its places, every state and R.LEN value (ColdFire)"),
       ("kbrec", "KEYBOARD kept through grid recording (ColdFire)"),
       ("tune", "microtuning: KB SETUP's TUNE, the TUNING page, the frame's retune (ColdFire)"),
       ("tunerec", "microtuning: each project's tuning record (ColdFire)"),
       ("slicefine", "SLICE editor: live edits, zero-crossing snap, deep zoom, a played slice picked (ColdFire)"),
       ("thres", "THRES on both processors (coupled)"),
       ("stload", "FR-02 stereo load, analysis and editor frames (ColdFire)"),
       ("stroute", "FR-02 stereo L/R identity through both processors (coupled)"),
       ("fineswap", "STRT/LEN/LOOP fine records swapped in and out (ColdFire)"),
       ("fineknob", "STRT's knob against stock's fine FREQ (ColdFire)"),
       ("link16", "sample link (ColdFire)"),
       ("l2save", "a take saved over the second link (both chips)"),   # the drive lane's L2 (csrc/sampler/l2save.c)
       ("pools", "per-project pools (ColdFire)"),
       ("erase", "ERASE MOD DATA (ColdFire)"),
       ("engine", "engine + LOAD/SAVE"),
       ("boot", "boot from reset"),
       ("fuzz", "UI fuzz, two seeds, the audio interrupt at its real rate (ColdFire)"),
       ("seqload", "the sequencer under load with an FX route: pattern mode, a song's cue, the arp, pages (ColdFire)"),
       ("link16-dead", "sample link, dead link (ColdFire)"))
EMU_ID = {n: i for i, n in EMU}
# 0.648-t18 (owner, 2026-12-11: "Optimize the gate run"): EMU's SHARC emulator steps. Each reads only the build, the
# stock image and the SHARC digikit, and writes its own report and log (nothing another step writes or reads), so with
# DNFW_SHARC_STEP_JOBS above 1 they run that many at once beside the ColdFire steps, which stay one after another in
# EMU's order. Every step still runs, judged by its own body exactly as before; their verdicts are recorded in EMU's
# order once the ColdFire steps are done. DNFW_SHARC_STEP_JOBS unset or 1: every step one after another, as before.
# So that no step has less memory or fewer cores than it had before: none starts until the SHARC runner's parts are
# done (they size themselves by the memory free); none starts with less than SIDE_MEM_GB free (a SHARC part's
# budget); none runs while a ColdFire step that starts its own processes (SIDE_ALONE) runs (the side lane drains
# first). dtim-github starts its own workers and takes the whole side lane.
SIDE_STEPS = frozenset({
    "fxload-route", "fxload-chain", "fxload-sampler", "fxload-load", "fxload-longchain", "fxload-xreverb", "fxload-xmix",
    "fxload-dynamix", "fxload-xdynamix", "fxload-mdly", "fxload-xmdly", "gnd-overload", "swave-exact", "swave-overload",
    "voicecost-mnmA", "voicecost-mnmB", "voicecost-mnmC", "voicecost-mnmD", "voicecost-mnmDX", "voicecost-smpA",
    "voicecost-smpB", "settle-mnmA", "settle-mnmB", "settle-mnmC", "settle-mnmD", "settle-mnmDX", "settle-sweepA",
    "settle-sweepB", "settle-sweepC", "settle-sweepD", "held-LN", "held-LS", "held-LM", "t8-reverb-amp", "t8-fx-stress",
    "dtim-wet", "dtim-github", "grid-dsp", "slice-length-dsp"})
SIDE_ALONE = frozenset({"swave-ref", "dtimplay", "live-record", "samp-live-lock", "machines", "plock-detents"})
SIDE_WIDE = frozenset({"dtim-github"})
SIDE_MEM_GB = 2.5
assert SIDE_STEPS <= set(EMU_ID.values()) and all("SHARC" in n for i, n in EMU if i in SIDE_STEPS)
assert SIDE_ALONE <= set(EMU_ID.values()) and not SIDE_ALONE & SIDE_STEPS and SIDE_WIDE <= SIDE_STEPS

# T22. These controllers run in separate emulator processes with distinct
# outputs, cache names and traces. Boot is the sole writer of its stock control.
# Keep every consumer of the shared dtim-emac calibration directory serial.
# Both processor families share the existing side-worker and memory limits.
INDEPENDENT_CF = ("boot", "sample-picker", "drive", "depack", "samplist", "dsp-upload")
assert set(INDEPENDENT_CF) <= set(EMU_ID.values())
assert not (SIDE_STEPS | SIDE_ALONE).intersection(INDEPENDENT_CF)


def parallel_steps(todo, slots, controller_jobs):
    """Keep result order stable. Start the longer independent controller checks first."""
    if slots < 2:
        return [], []
    independent = INDEPENDENT_CF if controller_jobs else ()
    report = [sid for sid in todo if sid in SIDE_STEPS or sid in independent]
    queue = [sid for sid in report if sid in SIDE_STEPS]
    cf = [sid for sid in independent if sid in report]
    if cf:
        # A full-width task drains all preceding workers. Avoid a second
        # tail of long panel jobs behind it. Keep the fixed reporting order.
        queue = cf[:3] + [s for s in queue if s not in SIDE_WIDE] + cf[3:] + [
            s for s in queue if s in SIDE_WIDE]
    return report, queue


def drive_runs(first, nested):
    """Two isolated ColdFire processes. Keep the caller's trap accounting."""
    import concurrent.futures as futures

    def other():
        ident = threading.get_ident()
        try:
            return nested()
        finally:
            trap = LOWTRAP.pop(ident, None)
            if trap:
                LOWTRAP.setdefault(parent, []).extend(trap)

    parent = threading.get_ident()
    with futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(other)
        primary = first()
        return primary, future.result()


def step_slots(sid, slots, pair):
    if sid in SIDE_WIDE:
        return slots
    return 2 if pair and sid == "drive" else 1


def stereo_runs(run_one):
    """Three separate emulations. Join all outputs before running the comparison.
    Using drive_runs twice propagates LOWTRAP from both auxiliary threads."""
    stereo, pair = drive_runs(lambda: run_one(0),
                              lambda: drive_runs(lambda: run_one(1), lambda: run_one(2)))
    return stereo, *pair


def side_jobs() -> int:
    """Limit independent SHARC checks by the CPU allowance and available RAM.

    Leave a core for ColdFire and 3 GB for its working set and the host.
    A worker may be assigned before any allocations are visible in meminfo.
    Budget the entire initial wave, then retain the per-job runtime check.
    Default to serial on an unset or malformed request.
    """
    try:
        n = int(os.environ.get("DNFW_SHARC_STEP_JOBS", "1"))
    except ValueError:
        n = 1
    if n <= 1:
        return 1
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = os.cpu_count() or 1
    slots = int((mem_available_gb() - 3.0) // SIDE_MEM_GB)
    return max(1, min(8, n, cpus - 1, slots))


def mem_available_gb() -> float:
    """0.648-t18: the memory available now (/proc/meminfo), in GB"""
    try:
        for ln in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemAvailable:"):
                return int(ln.split()[1]) / 1e6
    except OSError:
        pass
    return 8.0


def sharc_ids() -> dict[str, list[str]]:
    """{'sharc:a+b': [a, b]} for each part of the SHARC runner (gate_sharc.parts())"""
    import gate_sharc                           # noqa: PLC0415
    return {"sharc:" + "+".join(p): p for p in gate_sharc.parts()}


def all_ids() -> list[tuple[str, str]]:
    return ([*FIRST] + [(i, n) for i, n in EMU]
            + [(i, "SHARC runner: " + ",".join(p)) for i, p in sharc_ids().items()])


def resolve_only(spec: str) -> set[str]:
    """--only's list -> step ids. A SHARC runner step's own name (e.g. chords) names its part;
    'sharc' every part. Unknown names are an error."""
    ids = {i for i, _ in all_ids()}
    parts = sharc_ids()
    out = set()
    for x in (s.strip() for s in spec.split(",")):
        if not x:
            continue
        if x in ids:
            out.add(x)
        elif x == "sharc":
            out |= set(parts)
        elif any(x in p for p in parts.values()):
            out |= {i for i, p in parts.items() if x in p}
        elif "sharc:" + x in parts:
            out.add("sharc:" + x)
        else:
            raise SystemExit(f"--only: no step {x!r} (python scripts/ship_gate.py --list)")
    return out


def _frozen(fn):
    """FN with its free variables bound to their values now. A deferred ColdFire step's body
    runs after the rest of the setup, which reuses names (js, g, kit, ...); frozen, it reads
    exactly what it read when it ran in place (v0.37 and before)."""
    if not getattr(fn, "__closure__", None):
        return fn
    import types                                # noqa: PLC0415
    cells = []
    for c in fn.__closure__:
        try:
            cells.append(types.CellType(c.cell_contents))
        except ValueError:                      # not bound yet: left as it is
            cells.append(c)
    new = types.FunctionType(fn.__code__, fn.__globals__, fn.__name__, fn.__defaults__, tuple(cells))
    new.__kwdefaults__ = fn.__kwdefaults__
    return new


def repo_modules() -> set[str]:
    return {str(pathlib.Path(m.__file__).resolve()) for m in list(sys.modules.values())
            if getattr(m, "__file__", None) and pathlib.Path(m.__file__).resolve().is_relative_to(ROOT)}


class Stop(Exception):
    pass


# 0.648-t13 (owner, 2026-12-08: "Make sure that the gate keeps the run going even after a fail is detected, as you
# would need to evaluate the fails yourself"): a failed step is recorded and every later step still runs, so one run
# shows every failure. The verdict is unchanged: any failure ends the run with GATE FAILED and DO NOT FLASH, exit 1,
# and no record beside the build. DNFW_GATE_STOP_AT_FIRST=1 restores the old stop at the first failure
KEEP_GOING = os.environ.get("DNFW_GATE_STOP_AT_FIRST") != "1"


LOWTRAP: dict[int, list[str]] = {}         # v0.46: wild reads seen, per thread (emulib/lowtrap.py)
LIVE: list[subprocess.Popen] = []            # steps running (the SHARC runner beside the rest)


def sharc_jobs_auto() -> int:
    """v0.637: SHARC runner parts at once: a core each, keeping one for the ColdFire steps, and
    2.5 GB of available memory each (a part under PyPy peaks near 1.8 GB); at most 8"""
    cores = os.cpu_count() or 1
    mem_gb = 0.0
    try:
        for ln in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemAvailable:"):
                mem_gb = int(ln.split()[1]) / 1e6
    except OSError:
        mem_gb = 8.0
    return max(1, min(8, cores - 1, int(mem_gb // 2.5)))


def run(name, cmd, log_dir, env=None, cwd=ROOT, trace=None):
    """Run CMD, log its output to LOG_DIR/NAME.log, -> (rc, output). TRACE: a directory for
    the step's trace (gate_cache: what it read)."""
    print(f"  $ {' '.join(str(c) for c in cmd)}", flush=True)
    t = time.time()
    env = {**os.environ, **(env or {})}
    if trace is not None:
        trace.mkdir(parents=True, exist_ok=True)
        env["DNFW_GATE_TRACE"] = str(trace)
        env["PYTHONPATH"] = os.pathsep.join([str(HERE / "gate_trace")]
                                            + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    proc = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    LIVE.append(proc)
    out, _ = proc.communicate()
    LIVE.remove(proc)
    (log_dir / f"{name}.log").write_text(out)
    trap = [ln for ln in out.splitlines() if ln.startswith("LOWTRAP FAIL")]
    if trap:                                    # v0.46: a wild read fails the step it ran in
        LOWTRAP.setdefault(threading.get_ident(), []).append(f"{name}: {trap[0][:600]}")
    print(f"    rc {proc.returncode}, {round(time.time() - t)} s, log {log_dir / (name + '.log')}",
          flush=True)
    return proc.returncode, out


def own_inputs(own=None) -> dict[str, str]:
    """What this script's verdicts read: itself, the cache and tracer, and every module of
    the repository it has imported (the build's layout among them). OWN (v0.28): a step
    whose verdict reads only those files (and its own traced run): the cache, the tracer
    and OWN."""
    files = {HERE / "gate_cache.py", HERE / "gate_trace" / "sitecustomize.py"}
    if own is not None:
        files |= {pathlib.Path(f).resolve() for f in own}
    else:
        files |= {HERE / "ship_gate.py", ROOT / "src/dnfw/mods/waverider_code.json",
                  ROOT / "src/dnfw/waverider/sharc_code.json"}
        for m in list(sys.modules.values()):
            f = getattr(m, "__file__", None)
            if f and pathlib.Path(f).resolve().is_relative_to(ROOT):
                files.add(pathlib.Path(f).resolve())
    out = {}
    for f in sorted(files):
        if f.is_file():
            out[str(f)] = "f:" + hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stock", type=pathlib.Path, nargs="?", help="Elektron's Digitone_II_OS1.11.syx")
    p.add_argument("build", type=pathlib.Path, nargs="?", help="the exact .syx that will be flashed")
    p.add_argument("--venv", default=str(ROOT.parent / "digikit/.venv/bin/python"),
                   help="python with digikit's emulator deps (unicorn)")
    # 2026-11-12 (owner: "Yes, with a cross-check"; docs/gate-speed.md D, C): the pure-Python SHARC
    # emulator's steps (the SHARC runner, the coupled THRES and FLEX) run under PyPy, 3-4x faster,
    # same checks. Its venv holds the same patched libunicorn. scripts/gate_crosscheck.py reruns
    # them under CPython and compares every report. "" (or no such file) runs them under CPython.
    p.add_argument("--sharc-jobs", type=int, default=0,
                   help="v0.637: SHARC runner parts at once (0: by the machine, cores - 1 and 2.5 GB "
                        "of free memory a part, at most 8; 1: one after another as before)")
    p.add_argument("--pypy", default=str(ROOT.parent / "pypy-venv/bin/python"),
                   help="PyPy with numpy and the patched unicorn, for the SHARC emulator's steps")
    p.add_argument("--digikit-sharc", default=os.environ.get(
        "DNFW_DIGIKIT_SHARC", str(ROOT.parent / "digikit-wt-sharcemu")))
    p.add_argument("--only", metavar="STEP[,STEP...]",
                   help="run just these steps (--list), each recorded in the reuse cache as a full run "
                        "would; never a gate pass, never the build's .gate.json")
    p.add_argument("--list", action="store_true", help="print the steps' names, in the full run's order")
    a = p.parse_args()
    a.sharc_py = a.pypy if a.pypy and os.path.isfile(a.pypy) else sys.executable
    a.coupled_py = a.pypy if a.pypy and os.path.isfile(a.pypy) else a.venv

    if a.list:
        for i, n in all_ids():
            print(f"  {i:16s} {n}")
        print("\n  (a SHARC runner step's own name, e.g. chords, names its part; 'sharc' names them all)")
        return 0
    if a.stock is None or a.build is None:
        p.error("the stock .syx and the build are required")
    only = resolve_only(a.only) if a.only is not None else None
    if only is not None and not only:
        p.error("--only names no step")

    def wanted(sid):
        return only is None or sid in only

    if "DT2_SECTIONS" not in os.environ:
        print("DT2_SECTIONS must point at stock 1.11's extracted sections.\n\nDO NOT FLASH.")
        return 2

    build_bytes = read_image(a.build)
    sha = hashlib.sha256(a.build.read_bytes() if a.build.suffix.lower() == ".zip" else build_bytes).hexdigest()
    work = pathlib.Path(tempfile.mkdtemp(prefix="ship_gate_", dir=ROOT / "out"
                                         if (ROOT / "out").is_dir() else None))
    logs = work / "logs"
    logs.mkdir()
    print(f"ship gate: {a.build.name}\n  sha256 {sha}\n  work {work}\n"
          + (f"  ONLY: {', '.join(sorted(only))} (a partial run: never a gate pass)\n" if only is not None else ""),
          flush=True)
    results: dict[str, str] = {}
    failed: list[str] = []                      # 0.648-t13: every failed step, in order (KEEP_GOING)

    def gate(name, ok, detail):
        results[name] = ("PASS: " if ok else "FAIL: ") + detail
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}\n", flush=True)
        if not ok:
            if name not in failed:
                failed.append(name)
            if not KEEP_GOING:
                raise Stop(name)
            print("  (the run goes on: every step runs, so one run shows every failure; this build cannot "
                  "clear)\n", flush=True)

    def write_results(verdict):
        """0.648-t13: every step's result in one file in the logs (the launcher's ZIP carries the logs), whatever the
        verdict: for reading the failures afterwards. Not a gate record: that is only ever written beside a build
        that cleared"""
        try:
            (logs / "gate-results.json").write_text(json.dumps(
                {"build": a.build.name, "sha256": sha, "verdict": verdict, "keep_going": KEEP_GOING,
                 "failed": failed, "early_failed": early_failed, "results": results,
                 "reused": reused, "date": datetime.datetime.now().isoformat(timespec="seconds")}, indent=2))
        except Exception as e:                  # noqa: BLE001
            print(f"  (gate-results.json not written: {e})", flush=True)

    early_failed: list[str] = []

    def early(name, ok, detail):
        """0.648-t13 (owner, 2026-12-08: "you will add the checks as part of the bash script at the very
        beginning. Ensure that the run doesn't stop if a fail is detected"): an early check records its
        result and the run goes on, so one run shows every failure. Any failure still ends the run with
        GATE FAILED and DO NOT FLASH, and no record is written beside the build"""
        if not ok and not KEEP_GOING:
            # The explicit stop policy covers the opening routing checks too.
            early_failed.append(name)
            gate(name, False, detail)
        results[name] = ("PASS: " if ok else "FAIL: ") + detail
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}\n"
              + ("" if ok else "  (an early check: the run goes on, but this build cannot clear)\n"), flush=True)
        if not ok:
            early_failed.append(name)

    reused: dict[str, str] = {}
    setup_mods: set[str] = set()                # the repository's modules once the setup is done

    def cached(name, cmds, body, own=None):
        """A long step: reused if a pass with these commands read nothing that has changed
        since (gate_cache); else BODY(trace) -> (ok, detail), and a pass is kept. OWN: the
        files the step's verdict reads (v0.28, the SHARC runner's: gate_sharc.py), else
        all of this script's own inputs."""
        key = [gate_cache.norm_cmd(c, work) for c in cmds]
        rec = None if os.environ.get("DNFW_FRESH_GATE") == "1" else gate_cache.lookup(ROOT, name, key, work)
        if rec:
            reused[name] = rec["date"]
            print(f"  (reused: the pass of {rec['date']}, build {rec['build'][:12]}; its "
                  f"{len(rec['inputs'])} inputs are byte-identical now)", flush=True)
            return True, rec["detail"] + " [reused: no input changed]"
        tdir = work / "traces" / "".join(c if c.isalnum() else "_" for c in name)
        LOWTRAP.pop(threading.get_ident(), None)
        if KEEP_GOING:                          # 0.648-t13: a step that raises fails alone; the run goes on
            try:
                ok, detail = body(tdir)
            except Stop:
                raise
            except Exception as e:              # noqa: BLE001
                import traceback                # noqa: PLC0415
                tb = traceback.format_exc()
                (logs / f"crash-{''.join(c if c.isalnum() else '_' for c in name)[:200]}.log").write_text(tb)
                ok, detail = False, f"the step raised {type(e).__name__}: {e} | {tb.strip().splitlines()[-3:]}"
        else:
            ok, detail = body(tdir)
        wild = LOWTRAP.pop(threading.get_ident(), None)
        if wild:                                # v0.46: whatever the step found, a wild read fails it
            ok, detail = False, "a read below 0x40000000 by our code (the v0.44 freeze's kind): " + "; ".join(wild)
        if ok:
            # v0.38: this script's own inputs are the same in a full run and an --only run: the
            # whole setup runs in both, and nothing after it may import a module of ours
            late = repo_modules() - setup_mods
            if own is None and late:
                return False, (f"ship_gate imported {sorted(late)} after its setup: its own inputs would "
                               "differ between a full and an --only run; import it in the setup")
            ins = gate_cache.inputs(tdir, work, logs)
            ins.update(own_inputs(own))
            if own is None:
                # The full gate independently depacks both real images before it
                # may reuse any verdict that saw a worker's prepared sections.
                ins["@WORK/gate-image-inputs"] = image_dependency
            gate_cache.store(ROOT, name, key, ins, detail, sha)
        return ok, detail

    plan: dict[str, tuple] = {}                 # the ColdFire emulator steps, run in EMU's order

    def later(sid, gname, cname, cmds, body):
        assert EMU_ID.get(gname) == sid, (sid, gname)
        # 0.648-t18: CNAME is the step's file name in the reuse cache (gate_cache.py: 255 bytes at most, ".json"
        # among them). T17's SWAVE guard step (heaviest) had 256 and failed with no verdict after eight hours:
        # checked here, in the setup, before any step runs
        assert len(cname.encode()) <= 250, f"{sid}: its name is too long for its cache file ({len(cname.encode())})"
        plan[sid] = (gname, cname, cmds, _frozen(body))

    sharc = None
    sharc_box: list = []                        # (ok, detail) of each SHARC part as it ends
    side_stop = threading.Event()               # 0.648-t18: the SHARC emulator steps beside: start no more
    sharc_want: list = []

    def sharc_failed():
        """a SHARC part has failed: stop now, not after the ColdFire steps (0.648-t13, KEEP_GOING: nothing here;
        every part runs and the SHARC runner's verdict, every part's, is taken at the end)"""
        if KEEP_GOING:
            return
        bad = [d for ok, d in list(sharc_box) if not ok]
        if bad:
            gate("SHARC runner", False, bad[0])

    try:
        # setup: everything below runs in a full run and in an --only run alike (the build
        # read, its sections written, every step's commands made), so a step's commands and
        # this script's own inputs are the same in both
        stock_bytes = read_image(a.stock)
        prepared = os.environ.get("DNFW_GATE_SECTIONS")
        sections = None
        if only is not None and not wanted("preflight") and prepared:
            sections = gate_sections.read_prepared(prepared, stock_bytes, build_bytes)
        if sections is None:
            stock = load(stock_bytes)
            sections = (*gate_sections.unpack(stock), *gate_sections.unpack(load(build_bytes)))
        stock3, stock7, sec3, sec7 = sections
        image_key = gate_sections.fingerprint(stock_bytes, build_bytes, sections).encode("ascii")
        (work / "gate-image-inputs").write_bytes(image_key)
        image_dependency = "f:" + hashlib.sha256(image_key).hexdigest()
        bdir = work / "build"
        bdir.mkdir()
        (bdir / "section_3_MAIN_OS.bin").write_bytes(sec3)
        (work / "stock_section_3_MAIN_OS.bin").write_bytes(stock3)
        dsp_changed = sec7 != stock7
        want7 = dsp.section7(stock7) if dsp_changed else None
        import gate_sharc                       # noqa: PLC0415
        from dnfw.mods import waverider as W    # noqa: PLC0415
        lay = W.SPEC.get("layout", {})

        # 0. 0.648-t13 (owner, 2026-12-07: "You'll add it as part of the final gate in the very beginning of
        # the run"): the routed-track click fix's tests before anything else, so a failure shows in minutes.
        # Never reused. A subprocess, as the unit step's: nothing of ours is imported here. The unit step
        # later runs its own list (TESTS) unchanged
        route_ok = False
        if wanted("route-click"):
            import importlib.util               # noqa: PLC0415
            missing_r = [t for t in ROUTE_CLICK_TESTS if not (ROOT / t).is_file()]
            if missing_r:
                early(ROUTE_CLICK_NAME, False, f"missing {missing_r}: unchecked is not passing")
            else:
                jobs_r = (["-n", os.environ.get("DNFW_UNIT_JOBS", "2"), "--dist", "load"]
                          if importlib.util.find_spec("xdist") is not None else [])
                rc_r, out_r = run("route-click", [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                                  "-m", "not slow", *([] if KEEP_GOING else ["-x"]), *jobs_r, *ROUTE_CLICK_TESTS],
                                  logs, env={"PYTHONPATH": "src"})
                last_r = out_r.strip().splitlines()[-1] if out_r.strip() else ""
                ok_r = (rc_r == 0 and re.search(r"\b\d+ passed\b", last_r) is not None
                        and re.search(r"\b(failed|error|errors|skipped|deselected)\b", last_r) is None)
                early(ROUTE_CLICK_NAME, ok_r, last_r if ok_r else (out_r.strip()[-1200:] or f"rc {rc_r}"))
                route_ok = ok_r

        # 1. preflight
        if wanted("preflight"):
            ok, text = safety.report(safety.preflight(stock, build_bytes))
            (logs / "preflight.log").write_text(text)
            gate("preflight", ok, "bootstrap/updater/meta/Outbox untouched, signature, DSP size"
                 if ok else text[-600:])
        # v0.33: the ColdFire code the build carries is what csrc/ compiles to now (v0.33's
        # first builds carried a waverider_code.json older than three C fixes, and the gate's
        # emulator steps tested the old code; scripts/gen_waverider_code.py --check)
        if wanted("code-fresh"):
            rc_c, out_c = run("code fresh", [sys.executable, "scripts/gen_waverider_code.py", "--check"], logs,
                              env={"PYTHONPATH": str(ROOT / "src")})
            gate("ColdFire code current", rc_c == 0, out_c.strip()[-400:])
        # and the file under test is what this tree builds, byte for byte (so every step below
        # tests these sources, not an older build of them)
        if wanted("rebuild"):
            rb = work / "rebuilt.syx"
            rc_b, out_b = run("rebuild", [sys.executable, "-c", "from dnfw.cli.main import main; main()", "mods", "apply",
                                          a.stock, "--mod", "waverider", "-o", rb], logs, env={"PYTHONPATH": str(ROOT / "src")})
            same_b = rc_b == 0 and rb.exists() and read_image(rb) == build_bytes
            gate("the build is this tree's", same_b, "dnfw mods apply here gives the same file, byte for byte"
                 if same_b else ("it differs: rebuild it from this tree" if rc_b == 0 else out_b[-400:]))

        # 2 + 3. the DSP program
        if dsp_changed:
            if wanted("dsp-identity"):
                same = sec7 == want7
                gate("DSP identity", same, "section 7 is exactly dsp.section7(stock), the image "
                     "the SHARC gate runs" if same else "section 7 is not what the SHARC gate "
                     "tests; its result would not apply to this file")
            # v0.32: the hardware rules no emulator sees (complex-ping's hwrules.py, from a
            # checkout of his digitone-2-modding-skill beside this repository): our code and
            # round each patch, against the stock image's own
            if wanted("hwrules"):
                skill = ROOT.parent / "digitone-2-modding-skill"
                rc, out = run("hwrules", [sys.executable, "scripts/gate_hwrules.py", a.stock, a.build, skill], logs,
                              env={"PYTHONPATH": "src"})
                gate("DSP hardware rules", rc == 0 and "PASS:" in out, out.strip().splitlines()[-1] if out.strip() else
                     "gate_hwrules.py printed nothing")
            # v0.25: beside the ColdFire steps (its own core); v0.38: started after the unit
            # tests, its verdict looked at after each ColdFire step and taken at the end
            # v0.28: the step is scripts/gate_sharc.py's; its reuse record holds what the
            # runner read and that file, not this script or the ColdFire's artefacts
            sharc_want[:] = [p for sid, p in sharc_ids().items() if wanted(sid)]

            def sharc_thread():
                # v0.28: in parts (gate_sharc.parts: together the runner's default steps), each
                # cached on its own; the verdict is every part's. v0.637 (the owner: "multiple sharc
                # tests to run simultaneously"): up to --sharc-jobs parts at once, each its own
                # process (a part's checks do not depend on the order); after a failure no part
                # not yet started starts (0.648-t13, KEEP_GOING: every part runs)
                import concurrent.futures as _cf  # noqa: PLC0415
                jobs = a.sharc_jobs or sharc_jobs_auto()
                print(f"  (SHARC runner: {len(sharc_want)} part(s), {jobs} at once)", flush=True)
                part_failed = threading.Event()

                def one(steps):
                    if part_failed.is_set() and not KEEP_GOING:
                        return
                    cmd = gate_sharc.command(a.stock, a.digikit_sharc, steps, "part_" + "_".join(steps),
                                             python=a.sharc_py)

                    def body(tdir, cmd=cmd, steps=steps):
                        rc, out = run(f"sharc_m5_{'_'.join(steps)}", cmd, logs, trace=tdir)
                        return gate_sharc.verdict(rc, out)
                    try:
                        ok, detail = cached(f"SHARC runner: {','.join(steps)}", [cmd], body, own=gate_sharc.OWN)
                    except Exception as e:      # noqa: BLE001
                        ok, detail = False, f"the runner did not run: {e}"
                    sharc_box.append((ok, f"{','.join(steps)}: {detail}"))
                    print(f"  (SHARC runner, {','.join(steps)}: {'PASS' if ok else 'FAIL'})", flush=True)
                    if not ok:
                        part_failed.set()
                try:
                    with _cf.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
                        list(pool.map(one, sharc_want))
                except Exception as e:          # noqa: BLE001
                    sharc_box.append((False, f"the runner did not run: {e}"))
        else:
            results["DSP identity"] = results["SHARC runner"] = "n/a: section 7 is stock"
            if only is not None and any(s.startswith("sharc:") or s in ("dsp-identity", "hwrules") for s in only):
                print("  (section 7 is stock: the DSP steps do not apply)", flush=True)

        # v0.30: a check keyed on a C symbol must not be skipped because the symbol never
        # reached the layout (6k was, once: smp_machine_commit was linked but not listed)
        # (v0.38: before the emulator steps; it reads only the C and the layout)
        if wanted("symbols"):
            csrc_text = "".join(f.read_text() for f in (ROOT / "csrc").rglob("*.c"))
            sym_bad = False
            for sym, what in (("smp_question_up", "stock questions and held keys (ColdFire)"),
                              ("smp_machine_commit", "SAMP kept across sample machines (ColdFire)"),
                              ("smp_knob_at", "FUNC + turn (ColdFire)"),
                              ("smp_pl_on", "per-project pools (ColdFire)"),
                              ("jmp_on", "DIRECT JUMP (ColdFire)"),
                              ("tn_retune", "microtuning: KB SETUP's TUNE, the TUNING page, the frame's retune (ColdFire)"),
                              ("tn_poll", "microtuning: each project's tuning record (ColdFire)"),
                              ("slc_live_sends", "SLICE editor: live edits, zero-crossing snap, deep zoom, a played slice picked (ColdFire)")):
                if re.search(rf"\b{sym}\b", csrc_text) and sym not in lay:
                    gate(what, False, f"{sym} is in the C but not in the layout: the check cannot run")
                    sym_bad = True
            if not sym_bad:                     # 0.648-t13 (KEEP_GOING): no PASS line after a failed symbol
                results["symbols"] = "PASS: every C-keyed check has its symbol in the layout"
                print("[PASS] symbols: every C-keyed check has its symbol in the layout\n", flush=True)

        # 4. ColdFire instruction set
        # (va, offset of its image in sec3, length) for every CODE chunk, from the
        # area's own directory -- the same table the loader reads.
        code_chunks = []
        if len(sec3) > platform.STOCK_LENGTH:
            blob = sec3[platform.STOCK_LENGTH:]
            total, count = struct.unpack_from(">II", blob, 4)
            for i in range(count):
                cid = blob[12 + 12 * i:16 + 12 * i]
                off, n = struct.unpack_from(">II", blob, 16 + 12 * i)
                if cid != area.CODE:
                    continue
                chunk = area.CodeChunk.unpack(blob[off:off + n])
                code_chunks.append((chunk.load, platform.STOCK_LENGTH + off + 16,
                                    len(chunk.image), chunk.image))
        for va, at, n, image in (code_chunks if wanted("coldfire") else []):
            if va in DATA_ONLY:
                results[f"ColdFire: chunk {va:#x}"] = f"n/a: {DATA_ONLY[va]}"
                print(f"[n/a ] ColdFire: chunk {va:#x}: {DATA_ONLY[va]}\n", flush=True)
                continue
            spans = code_ranges().get(va, [(va, va + len(image))])
            for lo, hi in spans:
                if not (va <= lo < hi <= va + len(image)):
                    gate(f"ColdFire: chunk {va:#x}", False,
                         f"recorded code range {lo:#x}..{hi:#x} is outside the chunk")
                f = work / f"code_{lo:08x}.bin"
                f.write_bytes(image[lo - va:hi - va])
                rc, out = run(f"coldfire_{lo:08x}", [sys.executable, "scripts/check_coldfire.py",
                                                     f, "--base", hex(lo)], logs)
                gate(f"ColdFire: code {lo:#x}..{hi:#x}", rc == 0, "no scale-8 addressing"
                     if rc == 0 else out[-800:])
        # each executed range, at its place in MAIN OS's appended area (where the chunk's
        # image sits before the loader copies it): file offset + (start - load)
        if wanted("coldfire"):
            executed = [(at + lo - va, hi - lo) for va, at, n, image in code_chunks if va not in DATA_ONLY
                        for lo, hi in code_ranges().get(va, [(va, va + n)])]
            rc, out = run("coldfire_main", [sys.executable, "scripts/check_coldfire.py",
                                            bdir / "section_3_MAIN_OS.bin", "--base", hex(MAIN_BASE),
                                            "--against", work / "stock_section_3_MAIN_OS.bin"], logs)
            if rc == 2:
                gate("ColdFire: MAIN OS", False, "no objdump: unchecked is not passing")
            else:                               # 0.648-t13 (KEEP_GOING): not a second verdict under that name
                hits = [int(h, 16) for h in HIT.findall(out)] if rc else []
                stock_end = MAIN_BASE + len(stock3)
                bad = [h for h in hits if h < stock_end or any(
                    MAIN_BASE + at <= h < MAIN_BASE + at + n for at, n in executed)]
                gate("ColdFire: MAIN OS", not bad,
                     f"{len(hits)} hit(s), all in appended data that never executes" if not bad
                     else f"{len(bad)} in executed code, first at {bad[0]:#x}")

        # 4b. v0.41 (docs/ROADMAP.md 1b, docs/overbridge.md): no byte the build changes lies in an
        # instruction Overbridge's audio path can run (scripts/gate_overbridge.py: from the mode-6
        # packet builder, the USB input to TX, the USB writer, the mode getter, and the audio
        # interrupt up to the link's hook, followed through every branch and call); and the
        # detector's negative control, rooted at a site the build patches, must find it
        if wanted("overbridge"):
            ob_args = [sys.executable, "scripts/gate_overbridge.py", work / "stock_section_3_MAIN_OS.bin",
                       bdir / "section_3_MAIN_OS.bin"]
            rc_o, out_o = run("overbridge", [*ob_args, "--json", work / "overbridge.json"], logs)
            rc_c, out_c = run("overbridge_control", [*ob_args, "--control", "0x400DB092"], logs)
            last = out_o.strip().splitlines()[-1] if out_o.strip() else ""
            good = rc_o == 0 and rc_c == 0 and last.startswith("PASS")
            gate("Overbridge's code untouched", good,
                 last[6:] + " (its negative control found the patched applier)" if good
                 else (out_o[-500:] + " | control: " + out_c[-200:]))

        # 5. boot from reset
        boot_cmd = [a.venv, "-u", "scripts/emu_boot_check.py", bdir / "section_3_MAIN_OS.bin"]
        # v0.37: the build plays the start-up animation (dnfw.bootanim): every frame the stamp
        # shows during the boot, checked bit for bit against his (s!Rwa²'s), all of them shown
        from dnfw.mods import waverider as Wb   # noqa: PLC0415
        anim = hasattr(Wb, "_boot")
        if anim:
            boot_cmd.append("--aniz")

        def boot_body(tdir):
            rc, out = run("boot_check", boot_cmd, logs, trace=tdir)
            good = rc == 0 and "booted and drew its UI" in out
            if anim:
                good = good and ", 0 not his" in out
            return good, ("booted and drew its UI, no fault" + ("; the start-up animation's first frame, "
                          "his" if anim else "") if good else out[-800:])
        later("boot", "boot from reset", "boot from reset", [boot_cmd], boot_body)

        # 5b. v0.37: the start-up animation, every frame. From reset the intro stops after its
        # first frame under the emulator (stock too), so from the snapshot taken just before
        # it, with this build's intro hook and appended area installed as its loader would:
        # every frame (v0.39: s!Rwa²'s own 38), each bit for bit his, in order, to the intro's last frame
        if anim:
            from dnfw import bootanim as BA      # noqa: PLC0415
            n_anim = len(BA.images())               # v0.635: the animation's own frame count
            aniz_cmd = [a.venv, "-u", "scripts/emu_aniz_check.py", a.build]

            def aniz_body(tdir):
                rc, out = run("aniz_check", aniz_cmd, logs, trace=tdir)
                if BA.looping():                    # v0.635: the owner's Elektron logo, looping, no label
                    good = (rc == 0 and "as the table orders them: PASS" in out
                            and f"{n_anim} of {n_anim} distinct, 0 not his" in out and ", 0 off it" in out
                            and ", 0 wrong; the label (none) over frame(s) []" in out
                            and "the [TRIG] keys' lights follow every frame, off at the intro's end: PASS" in out
                            and "and every other key's light (37) pulses at their mean level: PASS" in out)
                    return good, (f"all {n_anim} frames bit for bit, each intro frame the table's (frame f mod "
                                  f"{n_anim}), to the intro's end; the panel showed each, no label; the 16 "
                                  f"[TRIG] keys' lights at each frame's columns and (v0.636) every other key's "
                                  f"at their mean level, the palette's whites sent once, every message on the "
                                  f"UART8 ring as expected, all off at the intro's end"
                                  if good else out[-800:])
                good = (rc == 0 and "in order: PASS" in out and f"{n_anim} of {n_anim} distinct, 0 not his" in out
                        and ", 0 wrong; the label" in out and f"over frame(s) [{n_anim - 1}]" in out)
                return good, (f"all {n_anim} frames, each his, in order, to the intro's end; the panel showed "
                              f"each, the version label over the last only" if good else out[-800:])
            later("aniz", "start-up animation, every frame", "start-up animation", [aniz_cmd], aniz_body)

        # 5c. v0.636 (upstream v0.65, docs/packer.md): the sections the build changes are packed by
        # the optimal parse (codec.aplibopt); the instrument's own aPLib depacker (the bootstrap's
        # 0x80000432, from stock's untouched section 2, run in digikit's Unicorn machine) must give
        # back exactly what ours does for each, and a stream with one byte flipped must not
        depack_cmd = [a.venv, "-u", "scripts/emu_depack_check.py", a.stock, a.build]

        def depack_body(tdir):
            rc, out = run("depack_check", depack_cmd, logs, trace=tdir)
            good = rc == 0 and out.strip().endswith("DEPACK PASS") and "does not give its content back" in out
            secs = [ln.split(":")[0] for ln in out.splitlines() if "identical to ours" in ln]
            return good, (f"{', '.join(secs)}: the instrument's depacker gives exactly our bytes; a flipped "
                          "byte does not" if good else out[-800:])
        later("depack", "the instrument's own depacker on every repacked section", "repacked sections",
              [depack_cmd], depack_body)

        # 5d. 0.648-t16 (dnfw.dspupload): the uploader's 2 MiB program buffer, watched once from reset
        up_cmd = [a.venv, "-u", "scripts/emu_dsp_upload.py", a.build]

        def up_body(tdir):
            rc, out = run("dsp_upload", up_cmd, logs, trace=tdir)
            good = rc == 0 and out.strip().endswith("DSP UPLOAD PASS")
            return good, ("returns 0; every byte pushed is the header and section 7; the buffer at 0x4484abf0; the "
                          "shim once; the heap's free lists and the block's upper 1 MiB as before" if good else
                          " | ".join(ln.strip() for ln in out.splitlines() if ln.strip().startswith("FAIL"))[:900]
                          or out[-800:])
        later("dsp-upload", dict(EMU)["dsp-upload"], "DSP upload", [up_cmd], up_body)

        # 5e. 0.648-t16: MnM Dynamix against the Monomachine (scripts/t16_dynamix_ref.py): the model word for word
        # against the records of the Monomachine's own code (kept in this machine, never in the repository), then the
        # DSP code's DSL on all 180 cases
        dx_records = ROOT.parent / "mnm-dynamix" / "run1.res"
        dx_js = work / "dynamix-ref.json"
        dx_cmd = [sys.executable, "-u", "scripts/t16_dynamix_ref.py", "--records", dx_records, "--json", dx_js]

        def dx_body(tdir):
            if not dx_records.exists():
                return False, f"the Monomachine's records are not here ({dx_records})"
            rc, out = run("dynamix_ref", dx_cmd, logs, trace=tdir)
            good = rc == 0 and "T16 DYNAMIX reference: PASS" in out
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
            return good, " | ".join(lines)[:900] if lines else out[-800:]
        later("dynamix-ref", dict(EMU)["dynamix-ref"], "MnM Dynamix reference", [dx_cmd], dx_body)

        # 5f-h. The owner's T25 gate uses deterministic T18 port regressions.
        # The original chip-capture tools remain standalone, outside the gate.
        def regression(sid, group):
            report = work / (sid + ".json")
            cmd = [sys.executable, "-u", "scripts/mnm_regression.py", group, "--json", report]

            def body(tdir):
                rc, out = run(sid, cmd, logs, trace=tdir)
                if rc or not report.is_file():
                    return False, out[-1200:] or "Missing regression report"
                try:
                    record = json.loads(report.read_text())
                    mnm_regression.verify(group, record["results"])
                    ok = (record["passed"] is True and record["group"] == group
                          and record["baseline"] == mnm_regression.BASE
                          and record["original_chip_capture"] is False and f"T18 {group} regression: PASS" in out)
                except (KeyError, TypeError, ValueError) as e:
                    return False, f"Invalid {group} regression report: {e}"
                return ok, " | ".join(line for line in out.splitlines() if line.startswith("ok "))[:900] or out[-800:]

            later(sid, dict(EMU)[sid], "T18 port " + group + " regression", [cmd], body)

        for sid, group in (("gnd-ref", "ground"), ("swave-ref", "wave"), ("mdly-eqsrr-ref", "delay")):
            regression(sid, group)

        # 6. engine + LOAD/SAVE
        # PERC (5), the Monomachine's (6, 7, v0.26: 14..) and the sample machines (8..13,
        # v0.13; 13 SLICE, v0.19) are kept by LOAD; the first type past ours still loads as
        # FM Tone
        from dnfw.waverider import coldfire as _cf
        last = _cf.TYPES_LAST
        mtypes = sorted({5, 6, 7, 8, 12, 13, *range(14, last + 1), last + 1})
        # v0.635: FLEX's old type 17 loads as a ONESHOT (csrc/sampler/hooks.S smp_load_type)
        from dnfw.sampler import machines as _sm   # noqa: PLC0415
        types = ["--machine-type", "3"] + ([x for t in mtypes for x in ("--machine-type", str(t))]
                                           + ["--machine-max", str(last),
                                              *[x for t in _sm.RETIRED_TYPES for x in ("--machine-as", f"{t}:{_sm.RETIRED_AS}")]]   # quasmod 1.0: MD, MnM, FX too
                                           if dsp_changed else [])
        # v0.27: SHFT (7) and GRAN (8) removed: 7 and 8 load as Multi-Mode now; v0.45: PING (6)
        # removed too, so the LOAD bound is stock again and every type above 5 loads as Multi-Mode
        # v0.632: the Monomachine effects are filter types 6..10 (dnfw.mfx.coldfire), kept by LOAD;
        # 11 and above load as Multi-Mode
        from dnfw.mfx import coldfire as _mfc   # noqa: PLC0415
        fmax = _mfc.NEW_FILTERS[-1] if "mfx_slot" in W.SPEC.get("layout", {}) else 5
        types += ["--filter-type", "2"] + ([x for t in (6, 7, 8, 9, 10, 11, 15) for x in ("--filter-type", str(t))]
                                           + ["--filter-max", str(fmax)] if dsp_changed else [])
        eng_cmd = [a.venv, "-u", "scripts/emu_boot_engine.py", "--build", bdir, "--frames", "8", *types]

        def eng_body(tdir):
            rc, out = run("boot_engine", eng_cmd, logs, trace=tdir)
            clean = rc == 0 and "ran clean" in out and "FAIL" not in out and "corrupt" not in out
            return clean, ("evaluator clean, CODE intact, machine and filter types round-trip"
                           if clean else out[-800:])
        later("engine", "engine + LOAD/SAVE", "engine + LOAD/SAVE", [eng_cmd], eng_body)

        # 6b. the sample link on the ColdFire (v0.16): the +Drive's image loaded over the
        # fast link with a packet lost (resent), the loader stopping when nothing gets
        # through (v0.20: the frame's words are never written), and a recording read back
        # and saved -- each against a Python DSP and +Drive
        # (scripts/emu_waverider_menu.py's link16 step)
        from dnfw.mods import waverider as W        # noqa: PLC0415
        lay = W.SPEC.get("layout", {})
        # ep/va: DNFW_GATE_UI_SNAP names another UI snapshot (worktrees side by side share ../digikit's links)
        snap = pathlib.Path(os.environ.get("DNFW_GATE_UI_SNAP") or ROOT.parent / "digikit/out/snapshots/dn2-1.11/ui800M-v014.snap")
        EMU_ENV = {"DT2_MAIN_IMG": str(pathlib.Path(os.environ["DT2_SECTIONS"]) / "section_3_MAIN_OS.bin"),
                   "DNFW_EMU_FLAGS": '{"weakptr": false}',
                   "DNFW_LOWTRAP": "1"}   # v0.46: every emulator step traps wild reads (emulib/lowtrap.py)
        # The image-comparison probes use Pillow and the bench's patched
        # Unicorn/Capstone bindings together. Preserve this environment in
        # their nested emulator children and in the gate cache keys.
        ui_python = os.environ.get("DNFW_UI_PYTHON", a.venv)
        ui_digikit = pathlib.Path(os.environ.get("DNFW_DIGIKIT", ROOT.parent / "digikit"))
        ui_paths = [str(ROOT / "src"), str(HERE), str(ui_digikit), str(ui_digikit / "tools"),
                    os.environ.get("DNFW_UI_EMU_PACKAGES"), os.environ.get("PYTHONPATH")]
        ui_env = {**EMU_ENV, "PYTHONPATH": os.pathsep.join(path for path in ui_paths if path)}
        if "smp_tdm_sent" in lay:
            syms = work / "link16_syms.json"
            syms.write_text(json.dumps({k: v for k, v in lay.items() if k.startswith("smp_")}))
            scen = ("save", "fast", "dead", "high", "lowram") if "smp_ram" in lay else ("save", "fast", "dead")
            if "smp_slices_set" in lay:
                scen += ("slices",)             # v0.23: the slice editor's reading and saving
            if "smp_lib_state" in lay:
                scen += ("lib",)                # v0.31: the +Drive's library, bounded to its region
            if "smp_heads" in lay:
                scen += ("live",)               # v0.38: 22 live adds and 3 recordings, each must play
            if "smp_lib_fpar" in lay:
                scen += ("nest",)               # v0.40: folders inside folders over the link, power cuts
            if "smp_rs_done" in lay:
                scen += ("recstore",)           # v0.46: a recording into +DRIVE > RECORDED: exact, power cuts, no room
            if "smp_stream_recording" in lay:
                scen += ("stream",)            # Eugene 2026-12-18: a take copied while it records
            if "smp_saved" in lay:
                scen += ("norm",)              # v0.41: takes normalised to full scale (last: it leaves takes in the pool)
            # v0.31: "dead" (every packet lost: the RAM check's four seconds, then seven tries
            # three seconds apart before the loader stops) takes about an hour in the emulator
            # on its own, so it is a step of its own, cached on its own: the gate's run fits
            # the two-hour limit, and a run cut off there keeps whichever step passed
            dead = [sc for sc in scen if sc == "dead"]
            scen = tuple(sc for sc in scen if sc != "dead")
            steps = ",".join(f"link16:{syms}:{sc}" for sc in scen)
            l16_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                       "--build", bdir, "--snapshot", snap, "--steps", steps,
                       "--png-dir", work / "link16"]
            if dead:
                ld_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                          "--build", bdir, "--snapshot", snap, "--steps", f"link16:{syms}:dead",
                          "--png-dir", work / "link16dead"]

                def ld_body(tdir):
                    rc, out = run("link16 dead", ld_cmd, logs, env=EMU_ENV, trace=tdir)
                    oks = re.findall(r"link16 dead: .*\"ok\": (true|false)", out)
                    good = rc == 0 and oks == ["true"]
                    return good, ("dead (nothing gets through): the RAM check gives up after four seconds, "
                                  "the loader tries each chunk seven times and stops, nothing reaches the "
                                  "DSP's routing" if good else out[-800:])
                later("link16-dead", "sample link, dead link (ColdFire)", "sample link, dead link (ColdFire)", [ld_cmd, sorted(EMU_ENV.items())], ld_body)

            def l16_body(tdir):
                rc, out = run("link16", l16_cmd, logs, env=EMU_ENV, trace=tdir)
                oks = re.findall(r"link16 (save|fast|dead|high|lowram|slices|lib|live|nest|recstore|stream|norm): .*\"ok\": (true|false)", out)
                good = rc == 0 and len(oks) == len(scen) and all(v == "true" for _, v in oks)
                return good, ("save, fast (a lost packet resent); every byte loaded and saved; the frame's routing words stock's in "
                              "every period; v0.22: the RAM check first, past 128 MB loaded only when it "
                              "passes (high, lowram); v0.31: the kit's samples first; the +Drive's library written, read back, "
                              "a hole reused, every write inside its region, a small device refused (lib); v0.38: 22 samples "
                              "added live and 3 recordings, one after another, each plays on the DSP by its own rule "
                              "(the count covers it), a recording while it records too (live)"
                              + ("; v0.40: folders inside folders: an old flat library read as it was, a path's "
                                 "levels made once, look-alikes apart, six deep at most, DROP refused with a folder "
                                 "inside, one sector a change, a power cut after every sector of making and of a "
                                 "DELETE leaves a sound tree, a v0.39 reads every name (nest)" if "nest" in scen else "")
                              + ("; v0.46: a recording into +DRIVE > RECORDED: its trimmed frames exact, in RECORDED under "
                                 "its name, the slot marked as that sample, a power cut after any pass leaves no entry or "
                                 "all of it, a slot changed mid-copy stops it, no room writes nothing (recstore)"
                                 if "recstore" in scen else "")
                              + ("; a take copied to the +Drive while it records: exact, the same overview as a whole "
                                 "save, under half the wait after its end, a power cut after any write leaves the "
                                 "directory as it was or the whole take (stream)" if "stream" in scen else "")
                              + ("; v0.41: takes at 4,000, 32,000 and 10 (-70 dBFS) normalised to full scale, every frame "
                                 "exact, none clipped; an all-zero take stays zero (norm)" if "norm" in scen else "")
                              if good else out[-800:])
            later("link16", "sample link (ColdFire)", "sample link (ColdFire)", [l16_cmd, sorted(EMU_ENV.items())], l16_body)

            # the drive lane's L2: a take saved over the second link (DSPI1 <- SPI1, the DT2's request 4), the sound
            # chip's request task run by the SHARC emulator (scripts/emu_l1.py), then both chips together
            # (scripts/emu_l2_save.py: the take, copied while recording, a wrong bit, no ready edge, a dead link)
            l2_env = dict(EMU_ENV, DNFW_SELAS=os.environ.get("DNFW_SELAS", ""))
            l1_cmd = [a.venv, "-u", "scripts/emu_l1.py"]
            l2_cmd = [a.venv, "-u", "scripts/emu_l2_save.py", a.build]

            def l2_body(tdir):
                rc1, out1 = run("l2save sound chip", l1_cmd, logs, env=l2_env, trace=tdir)
                rc2, out2 = run("l2save both chips", l2_cmd, logs, env=l2_env, trace=tdir)
                good = (rc1 == 0 and rc2 == 0 and out1.rstrip().endswith("all passed")
                        and out2.rstrip().endswith("all passed") and "FAIL" not in out1 + out2)
                n = out2.count("\nok    ") + out2.startswith("ok    ")
                return good, (f"the sound chip's request task (emu_l1) and both chips (emu_l2_save, {n} checks): every byte "
                              "of a take over the second link, also while it records; a wrong bit, no ready edge or a "
                              "dead link: that window the old way, given up after three" if good
                              else (out1[-400:] + out2[-800:]))
            later("l2save", "a take saved over the second link (both chips)", "a take saved over the second link (both chips)",
                  [l1_cmd, l2_cmd, sorted(l2_env.items())], l2_body)

            # 6p. v0.38: per-project sample pools (csrc/sampler/pools.c, docs/project-pools.md;
            # scripts/emu_pools.py): the OS's own LOAD, NEW and SAVE AS through the build's
            # detours; each project its own slots, the legacy pool for old projects, the lists
            # across a power cycle, corrupted lists and changed frames falling back safely, a
            # power cut after every sector of a change and of a switch, every write inside its
            # region, the image one v0.37 reads; the DSP's directory checked every period:
            # never another project's sample, never one half sent
            if "smp_pl_on" in lay:
                pl_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                          "--build", bdir, "--snapshot", snap, "--steps", f"link16:{syms}:pools",
                          "--png-dir", work / "pools"]

                def pl_body(tdir):
                    rc, out = run("pools", pl_cmd, logs, env=EMU_ENV, trace=tdir)
                    res = work / "pools" / "link16_pools.json"
                    why, good = out[-800:], False
                    if rc == 0 and res.exists():
                        r = json.loads(res.read_text())
                        facts = r.get("facts", {})
                        good = bool(r.get("ok")) and len(facts) >= 16 and all(facts.values())
                        why = json.dumps({k: v for k, v in facts.items() if not v})[:800] or out[-800:]
                    return good, ("per-project pools: LOAD / NEW / SAVE AS through the OS's own code, each project "
                                  "its own slots, old projects today's pool, lists kept across a power cycle, a corrupted "
                                  "list its previous copy, changed frames silent, a power cut after every sector safe, "
                                  "every write in its region, the DSP never another project's sample" if good else why)
                later("pools", "per-project pools (ColdFire)", "per-project pools (ColdFire)",
                      [pl_cmd, sorted(EMU_ENV.items())], pl_body)

            # 6e. v0.39: ERASE MOD DATA (csrc/sampler/erase.c, docs/erase-mod-data.md;
            # scripts/emu_erase.py): the key path (+DRIVE, RIGHT, two questions; NO at either and
            # LEFT erase nothing), link command 28 (a wrong word refused), on a Python +Drive that
            # logs every eMMC command: TRIM only inside the four regions, covering each exactly,
            # headers first, never a write from the first TRIM on; the stock store, the factory
            # buffer and the gaps byte-identical; every region's sector read back erased (0x00
            # and 0xFF cards); a card that keeps a sector and a TRIM error fail at their sector;
            # a power-on after a cut at seven points boots with the pool empty, writing only in
            # its regions, and after the whole erase exactly as on a +Drive never written
            if "smp_er_state" in lay:
                er_js = work / "erase.json"
                er_cmd = [a.venv, "-u", "scripts/emu_erase.py", "--build", bdir, "--snapshot", snap,
                          "--scenario", "all", "--json", er_js, "--png-dir", work / "erase"]

                def er_body(tdir):
                    rc, out = run("erase", er_cmd, logs, env=EMU_ENV, trace=tdir)
                    why, good = out[-800:], False
                    if rc == 0 and er_js.exists():
                        r = json.loads(er_js.read_text())
                        checks = r.get("checks", {})
                        good = bool(r.get("ok")) and len(checks) >= 35 and all(c["ok"] for c in checks.values())
                        why = json.dumps({k: c for k, c in checks.items() if not c["ok"]})[:800] or out[-800:]
                        if good:
                            c = r["commands"]
                            why = (f"ERASE MOD DATA: NO at each question and LEFT erase nothing; three YES: "
                                   f"{c['trims']} TRIM calls (CMD35/36/38), only in the four regions and "
                                   f"covering them exactly, headers first, no write after the first; stock areas "
                                   f"and gaps byte-identical, every region erased and verified ({r['reads']} reads); "
                                   f"link 28 likewise (0xFF card); a kept sector and a TRIM error fail at their "
                                   f"sector; {len(r['boot'])} power-ons after cuts boot empty, the whole erase as a "
                                   f"fresh install; {len(checks)} checks")
                    return good, why
                later("erase", "ERASE MOD DATA (ColdFire)", "ERASE MOD DATA (ColdFire)",
                      [er_cmd, sorted(EMU_ENV.items())], er_body)

        # 6c. the RECORDER screen (v0.22): FUNC+VOICE opens it over any page, its knobs
        # change the recorder and never the track's sound, NO closes it, and the UI keeps
        # drawing throughout (scripts/emu_waverider_menu.py, keys and knob as the panel)
        if "rec_overlay" in lay:
            ov, src = hex(lay["rec_overlay"]), hex(lay["rec_src"])
            # v0.59: then C (MON) on and off, each time the next command's channel word read
            mon, sch = hex(lay["rec_mon"]), hex(lay["rec_sent_chan"])
            # stereo lane: then, opened again, B to STEREO (12 detents: three choices on, CHAN 3, "L R"),
            # C on (a MONITOR command: its channel word's bits 0..1 are 3), C off, B back to L+R
            rch = hex(lay["rec_chan"])
            steps = (f"wait:5,png:p0,mem:{ov}:4,press:17,wait:3,tap:49,wait:3,release:17,"
                     f"wait:30,mem:{ov}:4,png:a1,spin:0:3,wait:5,mem:{src}:4,spin:0:9,wait:5,mem:{src}:4,png:a2,"
                     f"spin:2:3,wait:10,mem:{mon}:4,mem:{sch}:4,png:m1,spin:2:-3,wait:10,mem:{mon}:4,mem:{sch}:4,no,"
                     f"wait:30,mem:{ov}:4,png:a3,wait:5,png:a4,"
                     f"press:17,wait:3,tap:49,wait:3,release:17,wait:30,png:s0,spin:1:12,wait:5,mem:{rch}:4,png:s1,"
                     f"spin:2:3,wait:10,mem:{sch}:4,spin:2:-3,wait:10,spin:1:-12,wait:5,mem:{rch}:4,png:s2,no,wait:30")
            js = work / "recorder.json"
            rec_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                                       "--build", bdir, "--snapshot", snap, "--steps", steps,
                                       "--png-dir", work / "recorder", "--json", js]

            def rec_body(tdir):
                rc, out = run("recorder", rec_cmd, logs, env=EMU_ENV, trace=tdir)
                why = out[-800:]
                good = False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    m = r["memory"]
                    seen = [int(m[k], 16) for k in (ov, f"{ov}@1", f"{ov}@8")]
                    srcs = [int(m[k], 16) for k in (src, f"{src}@3")]     # v0.41: 3 detents, then 9 more
                    mons = [int(m[k], 16) for k in (mon, f"{mon}@6")]      # v0.59: C on, then off
                    chans = [int(m[k], 16) >> 30 & 1 for k in (sch, f"{sch}@7")]   # MON's bit in the next command
                    shots = [pathlib.Path(r["screens"][n]).read_bytes() for n in ("p0", "a2", "a4", "m1")]
                    st = [int(m[k], 16) for k in (rch, f"{rch}@11")]              # stereo lane: B to 3, back to 0
                    st_sent = int(m[f"{sch}@10"], 16) & 3                         # the MONITOR's channel: STEREO
                    sshots = [pathlib.Path(r["screens"][n]).read_bytes() for n in ("s0", "s1", "s2")]
                    good = (seen == [0, 1, 0] and srcs == [0, 3] and mons == [1, 0] and chans == [1, 0]
                            and not r["setter_writes"] and r["screen_frames"] > 0
                            and shots[1] != shots[0] and shots[1] != shots[2] and shots[3] != shots[1]
                            and st == [3, 0] and st_sent == 3 and sshots[1] != sshots[0] and sshots[2] != sshots[1])
                    why = (f"overlay {seen}, src {srcs}, MON {mons}, its bit sent {chans}, setter writes "
                           f"{len(r['setter_writes'])}, frames {r['screen_frames']}; STEREO: CHAN {st}, sent {st_sent}, "
                           f"screens differ {sshots[1] != sshots[0]} {sshots[2] != sshots[1]}")
                return good, ("FUNC+VOICE opens it, knob A moves SRC four detents a choice (3: none, 12: three; v0.41) with no write to the sound, "
                 "C turns MON on and off, the next command carrying it (v0.59), NO closes it, "
                 "B to STEREO (\"L R\") and back, the next command's channel 3 (stereo lane), "
                 "the screen drawn throughout"
                              if good else why)
            later("recorder", "recorder screen (ColdFire)", "recorder screen (ColdFire)", [rec_cmd, sorted(EMU_ENV.items())], rec_body)

        # 6d. after a recording (v0.22; v0.25 as the DT2's): SAVING/NORMALIZING (phase 4) on to
        # TRIM once saved; TRIM's ends move (E, H); FUNC + YES plays the preview while held
        # (a command each way, FUNC's release seen); YES on to FILE NAME (spelt by knob and
        # arrows; FUNC + YES inserts, FUNC + NO deletes), YES on to ASSIGN, a [TRIG] key
        # makes track 3 ONESHOT playing the slot (stock's MACHINE SEL commit and setValue)
        # v0.40: the preview's playhead (the owner: it never moved): held, the frame counter
        # moved on 150 twice (6,400 audio frames, as the audio interrupt would count them), the column drawn moves right each time and the
        # screen with it; let go, none (trim_head_x -1, the screen changed again)
        if "rec_phase" in lay and "rec_pv_on" in lay:
            g = {k: hex(lay.get(k, 0)) for k in ("rec_overlay", "rec_phase", "trim_slot", "trim_n", "trim_s",
                                                  "trim_e", "nm_text", "rec_pv_on", "smp_func_held", "smp_cmds",
                                                  "smp_saved", "trim_head_x", "sn_opens", "sn_results")}
            kit = 0x4210C08C                    # the snapshot's live kit ([0x800052a0])
            snd = hex(kit + 52 + 1163 * 2)      # track 3's sound
            steps = (f"wait:3,mem:0x800052a0:4,mem:{snd}:256,poke:{g['trim_slot']}:00000004,"
                     f"poke:{g['trim_n']}:00017700,poke:{g['trim_s']}:00000000,poke:{g['trim_e']}:00017700,"
                     f"poke:{g['smp_saved']}:00000000,poke:{g['rec_overlay']}:00000001,"
                     f"poke:{g['rec_phase']}:00000004,wait:10,mem:{g['rec_phase']}:4,"
                     f"poke:{g['smp_saved']}:00000001,wait:10,mem:{g['rec_phase']}:4,png:t1,spin:4:5,wait:5,"
                     f"mem:{g['trim_s']}:4,spin:7:-3,wait:5,mem:{g['trim_e']}:4,png:t2,"
                     f"mem:{g['smp_cmds']}:4,"
                     f"press:17,wait:2,press:10,wait:3,mem:{g['rec_pv_on']}:4,mem:{g['smp_cmds']}:4,"
                     f"mem:{g['trim_head_x']}:4,png:p0,addl:0x4058e8d4:150,wait:3,mem:{g['trim_head_x']}:4,png:p1,"
                     f"addl:0x4058e8d4:150,wait:3,mem:{g['trim_head_x']}:4,png:p2,"
                     f"release:10,wait:3,release:17,wait:3,mem:{g['rec_pv_on']}:4,mem:{g['smp_func_held']}:4,"
                     f"mem:{g['smp_cmds']}:4,mem:{g['trim_head_x']}:4,png:pr,"
                     # v0.637: F's zoom last on TRIM (the Digitakt II view: the window narrows round the
                     # marker last moved, so it would move the preview's playhead out of view above);
                     # 80 detents, as the first ~70 (1 % each) narrow a view still clipped to the file
                     f"spin:5:80,wait:5,png:tz,mem:{lay['trim_zoom']:#x}:4,yes,wait:10,mem:{g['rec_phase']}:4,png:n0,"
                     # v0.54: FILE NAME is the DN2's own NAME screen (NameView, docs/name-screen.md),
                     # spelt with its own keys: UP gives A, RIGHT, UP twice gives B
                     f"mem:{g['sn_opens']}:4,up,wait:5,right,wait:5,up,wait:5,up,wait:5,"
                     f"png:n1,yes,wait:10,mem:{g['rec_phase']}:4,mem:{g['sn_results']}:4,mem:{g['nm_text']}:8,png:a1,tap:27,"
                     f"wait:20,mem:{g['rec_phase']}:4,mem:{snd}:256,png:r1,mem:{lay['trim_zoom']:#x}:4")
            js = work / "recflow.json"
            flow_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                                            "--build", bdir, "--snapshot", snap, "--steps", steps,
                                            "--png-dir", work / "recflow", "--json", js]

            # the harness keys a repeated read of an address by its place among all reads
            # (emu_waverider_menu.py's mem:): the n-th read of VA, worked out from the steps
            reads = [st.split(":")[1] for st in steps.split(",") if st.startswith("mem:")]

            def nth(va, n):
                k = [i for i, x in enumerate(reads) if x == va][n]
                return va if not n else f"{va}@{k}"

            def flow_body(tdir):
                rc, out = run("recorder flow", flow_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    m = r["memory"]
                    ph, cm, pv = g["rec_phase"], g["smp_cmds"], g["rec_pv_on"]
                    phases = [int(m[nth(ph, k)], 16) for k in range(5)]
                    cmds = [int(m[nth(cm, k)], 16) for k in range(3)]
                    before, after = bytes.fromhex(m[snd]), bytes.fromhex(m[nth(snd, 1)])
                    s0, e0 = int(m[g["trim_s"]], 16), int(m[g["trim_e"]], 16)
                    name = bytes.fromhex(m[g["nm_text"]])[:4]
                    nshot = {k: pathlib.Path(r["screens"][k]).read_bytes() for k in ("pr", "n0", "n1")}
                    hx = g["trim_head_x"]
                    heads = [struct.unpack(">i", bytes.fromhex(m[nth(hx, k)]))[0] for k in range(4)] \
                        if "trim_head_x" in lay else None
                    shot = {k: pathlib.Path(r["screens"][k]).read_bytes() for k in ("p0", "p1", "p2", "pr")}
                    facts = {"kit": m["0x800052a0"] == f"{kit:08x}",
                             "phases (v0.54: FILE NAME is the stock NAME screen, phase 5)": phases == [4, 1, 5, 3, 0],
                             "trim": 0 < s0 < e0 < 0x17700,
                             "preview": int(m[pv], 16) == 1 and int(m[nth(pv, 1)], 16) == 0
                             and cmds[1] == cmds[0] + 1 and cmds[2] == cmds[1] + 1
                             and int(m[g["smp_func_held"]], 16) == 0,
                             "v0.40: the preview's playhead moves with it (held: drawn, further on each "
                             "time, the screen changing) and is gone once let go":
                             heads is not None and 4 <= heads[0] < heads[1] < heads[2] <= 123 and heads[3] == -1
                             and shot["p0"] != shot["p1"] != shot["p2"] != shot["pr"],
                             "v0.54: YES on TRIM opens the stock NAME screen (once), drawn, and its keys spell "
                             "the name (UP, RIGHT, UP UP: AB); its YES names the recording and goes on to ASSIGN":
                             int(m[g["sn_opens"]], 16) == 1 and int(m[g["sn_results"]], 16) == 1
                             and name == b"AB\0\0" and nshot["n0"] != nshot["pr"] and nshot["n1"] != nshot["n0"],
                             "oneshot": before[0xDE] != 8 and after[0xDE] == 8,
                             "samp": after[0x6A] == 5,
                             "frames": r["screen_frames"] > 0,
                             "v0.33: F zooms TRIM (drawn)": int(m[f"{lay['trim_zoom']:#x}"], 16) >= 1
                             and pathlib.Path(r["screens"]["tz"]).read_bytes() != pathlib.Path(r["screens"]["pr"]).read_bytes()}
                    good = all(facts.values())
                    why = str(facts) + f" phases {phases} cmds {cmds} name {name} heads {heads}"
                return good, ("SAVING on to TRIM; TRIM's ends move; FUNC + YES previews while held, its playhead "
                              f"moving (columns {heads[:3]}), gone at release; YES on to "
                              "FILE NAME, the stock NAME screen (spelt AB with its keys), YES on to ASSIGN, "
                              "a [TRIG] key makes track 3 ONESHOT on the slot" if good else why)
            later("recflow", "recorder flow (ColdFire)", "recorder flow (ColdFire)", [flow_cmd, sorted(EMU_ENV.items())], flow_body)

        # 6d2. v0.54: the stock NAME screen (docs/name-screen.md). After TRIM's YES the DN2's
        # own NameView is up (phase 5, opened once, drawn); its NO closes it without a name:
        # the recording keeps the one it has and goes on to ASSIGN (phase 3, no result). The
        # negative control: the same keys with the main screen's view pointer (SN_MAIN_VIEW)
        # cleared, which leaves our own naming screen in use (phase 2, nothing opened): the
        # fallback, and proof the facts above see the stock screen and not ours.
        if "sn_opens" in lay and "rec_phase" in lay:
            g2 = {k: hex(lay[k]) for k in ("rec_overlay", "rec_phase", "trim_slot", "trim_n", "trim_s",
                                           "trim_e", "smp_saved", "sn_opens", "sn_results")}
            pre = (f"wait:3,poke:{g2['trim_slot']}:00000004,poke:{g2['trim_n']}:00017700,"
                   f"poke:{g2['trim_s']}:00000000,poke:{g2['trim_e']}:00017700,poke:{g2['smp_saved']}:00000000,"
                   f"poke:{g2['rec_overlay']}:00000001,poke:{g2['rec_phase']}:00000004,wait:10,"
                   f"poke:{g2['smp_saved']}:00000001,wait:10,png:t0,")
            tail = (f"yes,wait:10,mem:{g2['rec_phase']}:4,mem:{g2['sn_opens']}:4,png:s0,no,wait:10,"
                    f"mem:{g2['rec_phase']}:4,mem:{g2['sn_results']}:4,png:s1")
            sn_runs = {}
            for kind, extra in (("stock", ""), ("control", "poke:0x44647980:00000000,")):
                js_ = work / f"stockname_{kind}.json"
                sn_runs[kind] = (js_, [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                                       "--build", bdir, "--snapshot", snap, "--steps", pre + extra + tail,
                                       "--png-dir", work / f"stockname_{kind}", "--json", js_])

            def sn_body(tdir):
                seen = {}
                for kind, (js_, cmd) in sn_runs.items():
                    rc, out = run(f"stock name {kind}", cmd, logs, env=EMU_ENV, trace=tdir)
                    if rc != 0 or not js_.exists():
                        return False, f"{kind}: " + out[-600:]
                    r = json.loads(js_.read_text())
                    m = r["memory"]
                    ph = g2["rec_phase"]
                    seen[kind] = {"phase_up": int(m[ph], 16), "opens": int(m[g2["sn_opens"]], 16),
                                  "phase_after": int(m[f"{ph}@2"], 16), "results": int(m[g2["sn_results"]], 16),
                                  "drawn": pathlib.Path(r["screens"]["s0"]).read_bytes()
                                  != pathlib.Path(r["screens"]["t0"]).read_bytes(),
                                  "faults": [f for f in r.get("fault_reports", [])]}
                st, ct = seen["stock"], seen["control"]
                facts = {"YES on TRIM: the stock NAME screen up (phase 5), opened once, drawn":
                         st["phase_up"] == 5 and st["opens"] == 1 and st["drawn"],
                         "its NO: closed without a name, on to ASSIGN (phase 3), no result":
                         st["phase_after"] == 3 and st["results"] == 0,
                         "no fault report": not st["faults"] and not ct["faults"],
                         "negative control (no main screen view): our own naming screen (phase 2), "
                         "nothing opened; its NO on to ASSIGN too":
                         ct["phase_up"] == 2 and ct["opens"] == 0 and ct["phase_after"] == 3}
                good = all(facts.values())
                return good, ("the stock NAME screen opens on TRIM's YES and its NO leaves the name, "
                              "on to ASSIGN; with no main view our own screen stands in (control)"
                              if good else f"{facts} {json.dumps({k: {x: y for x, y in v.items() if x != 'faults'} for k, v in seen.items()})}")
            later("stockname", "stock NAME screen: NO, and its fallback (ColdFire)",
                  "stock NAME screen: NO, and its fallback (ColdFire)",
                  [c for _j, c in sn_runs.values()] + [sorted(EMU_ENV.items())], sn_body)

        # 6e. v0.23, SLICE: its menus drawn over the page (the menu, the grid dialog, the
        # editor with a slice table), the editor's keys and knobs moving the picked slice;
        # and in KEYBOARD mode on a SLICE track (SLCE NOTE) each key plays its own note's slice,
        # as the DT2 (v0.48; v0.26..v0.47 ranked the keys' notes): trig 9 C, 10 D, 2 C#
        if "slc_state" in lay:
            import struct as _st                # noqa: PLC0415
            g = {k: hex(lay[k]) for k in ("slc_state", "slc_nfr", "slc_ns", "slc_cur", "slc_sl")}
            from dnfw.sampler import machines as SMx    # noqa: PLC0415
            hires = hex(SMx.MIRROR + 0x78000)
            pat = bytes((k * 37) % 200 for k in range(1024)).hex()
            tb = _st.pack(">9I", 0, 30000, 0, 36000, 70000, 40000, 70000, 140000, 70000).hex()
            kit = 0x4210C08C
            pk = ",".join(f"poke:{kit + 52 + 1163 * t + 0xDE:#x}:0d,poke:{kit + 52 + 1163 * t + 108:#x}:0000"
                          for t in range(16))
            # v0.42: the menus poked over the SLICE track's page itself (slice.c closes a menu whose
            # page the screen does not draw: NiKo's GRID report), not over the snapshot's page
            steps = (f"wait:2,{pk},tap:2,wait:10,png:p0,poke:{g['slc_state']}:00000001,wait:6,png:m,"
                     f"poke:{g['slc_state']}:00000002,wait:6,png:g,"
                     f"poke:{hires}:{pat},poke:{g['slc_nfr']}:00023280,poke:{g['slc_ns']}:00000003,"
                     f"poke:{g['slc_cur']}:00000000,poke:{g['slc_sl']}:{tb},poke:{g['slc_state']}:00000004,"
                     f"wait:6,png:e1,right,wait:5,spin:4:6,wait:5,png:e2,mem:{g['slc_cur']}:4,"
                     f"mem:{g['slc_sl']}:36,"
                     # FUNC + RIGHT selects the newly split right half; FUNC + LEFT deletes it and selects left.
                     f"press:17,wait:2,right,wait:3,release:17,wait:3,mem:{g['slc_ns']}:4,mem:{g['slc_sl']}:48,"
                     f"press:17,wait:2,left,wait:3,release:17,wait:3,mem:{g['slc_ns']}:4,"
                     # v0.27: FUNC held, E moves the start at its normal step (FUNC + YES's preview between moves)
                     f"mem:{g['slc_cur']}:4,mem:{g['slc_sl']}:36,press:17,wait:2,spin:4:3,wait:5,release:17,wait:3,"
                     f"mem:{g['slc_sl']}:36,"
                     f"press:17,wait:2,left,wait:3,release:17,wait:3,mem:{g['slc_ns']}:4,mem:{g['slc_sl']}:36,"
                     f"no,wait:6,mem:{g['slc_state']}:4,"
                     # v0.33: YES on the SLICE track's page answers (the menu, or NO SAMPLE ON
                     # SAMP) after MACHINE SEL (FUNC + SRC, NO: its keys' releases never reach the
                     # mod, so SRC stayed "held" and every YES went to stock: the owner's dead
                     # SLICE/GRID menus, reproduced) and a FUNC combo on the page (FUNC + LEFT)
                     f"{pk},tap:2,wait:10,func-src,wait:20,no,wait:10,png:y0,press:17,wait:2,left,wait:3,release:17,wait:6,yes,wait:8,png:y1,"
                     f"no,wait:6,tap:18,wait:6,press:33,wait:6,release:33,wait:6,press:34,wait:6,release:34,wait:6,"
                     f"press:26,wait:6,release:26,wait:6")
            js = work / "slice.json"
            slc_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                                          "--build", bdir, "--snapshot", snap, "--steps", steps,
                                          "--regs-at", "0x400576ca",
                                          "--png-dir", work / "slice", "--json", js]

            # v0.40 (a user: "sometimes EDIT SLICE POINTS or CREATE SLICE GRID returns CANNOT
            # READ IT"): the menus opened again and again, TR.DET OFF and ON, after CLEAR SLICE
            # GRID and not, while other link work is in flight (the loader, TRIM's read of another
            # slot, LOAD TO PROJECT, a preview, refused chunk reads, a take saving and
            # normalising into the slot, a project switch): each must reach the editor with the
            # slot's waveform and its grid kept; and the editor's LINKED points (the DT2's, knob
            # A): START moves the previous END, END the next START, bounded; UNLINKED as before
            # (emu_waverider_menu.py's link16 scenario slicebusy, the +Drive and DSP played)
            busy_cmd = None
            if "slc_linked" in lay:
                bsyms = work / "slicebusy_syms.json"
                bsyms.write_text(json.dumps({k: v for k, v in lay.items() if k.startswith(("smp_", "slc_")) or k == "wr_draws"}))
                busy_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                            "--build", bdir, "--snapshot", snap, "--steps", f"link16:{bsyms}:slicebusy",
                            "--png-dir", work / "slicebusy"]

            # v0.631 (the owner: "I have to tap Right for each slice"; "It cannot be snappy. It needs to
            # zoom in with ease"), through the real panel, key task, UI queue and UI loop (slicefine drives
            # slc_pop and slc_poll directly): RIGHT held in the editor (six slices) picks the next slice at
            # once, again after 0.4 s and every 0.08 s (the firmware's clock stepped by hand: it stands
            # still in this emulator), and stops when the key is let go; then a ZOOM detent: the view
            # drawn tracks the shorter 144-tick transition, with 16-tick redraws, and the screen it rests
            # on matches the same view reached in one poll after the transition interval.
            held_cmd = None
            if "slc_repeats" in lay:
                sheld_g = {k: hex(lay[k]) for k in ("slc_repeats", "slc_visn", "slc_vis0", "smp_held_lo")}
                tb6 = b"".join(_st.pack(">3I", 24000 * k, 24000 * (k + 1), 24000 * k) for k in range(6)).hex()
                NOWA, T0, T1 = "0x4058e8d4", 0x10000, 0x20000

                def clk(t, *more):
                    return ",".join([f"poke:{NOWA}:{t:08x}", "wait:4", *more])
                sheld_steps = (f"wait:2,{pk},tap:2,wait:10,poke:{hires}:{pat},poke:{g['slc_nfr']}:00023280,"
                          f"poke:{g['slc_ns']}:00000006,poke:{g['slc_cur']}:00000000,poke:{g['slc_sl']}:{tb6},"
                          f"poke:{sheld_g['slc_vis0']}:00000000,poke:{lay['slc_view0']:#x}:00000000,"
                          f"poke:{sheld_g['slc_visn']}:00023280,poke:{g['slc_state']}:00000004,wait:6,"
                          + clk(T0) + f",press:15,wait:4,mem:{g['slc_cur']}:4,mem:{sheld_g['smp_held_lo']}:4,"
                          + ",".join(clk(T0 + d, f"mem:{g['slc_cur']}:4") for d in (560, 620, 700, 760, 850, 900, 1000, 1100))
                          + ",release:15,wait:4," + clk(T0 + 3000, f"mem:{g['slc_cur']}:4")
                          + f",mem:{sheld_g['slc_repeats']}:4,mem:{sheld_g['smp_held_lo']}:4,"
                          + clk(T1) + f",png:r0,spin:5:16,mem:{sheld_g['slc_visn']}:4,"
                          + ",".join(clk(T1 + 16 * k, f"mem:{sheld_g['slc_visn']}:4", f"png:g{k}") for k in range(1, 13))
                          # Both settled frames retain the same transient minimap. The second zoom
                          # receives its whole transition in one clock advance.
                          + ",png:r1,spin:5:-16," + clk(T1 + 4000) + ",spin:5:16," + clk(T1 + 4256, "png:s1")
                          + f",mem:{sheld_g['slc_visn']}:4,mem:{sheld_g['slc_vis0']}:4")
                sheld_js = work / "sliceheld.json"
                held_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT,
                            "--build", bdir, "--snapshot", snap, "--steps", sheld_steps,
                            "--png-dir", work / "sliceheld", "--json", sheld_js]

            def held_facts():
                r = json.loads(sheld_js.read_text())
                m = r["memory"]

                def seq(addr):                  # every read of ADDR, in the steps' order
                    return [int(v, 16) for k, v in m.items() if k == addr or k.startswith(addr + "@")]
                cur, held = seq(g["slc_cur"]), seq(sheld_g["smp_held_lo"])
                vn = seq(sheld_g["slc_visn"])
                glide, rest = vn[:13], vn[13]
                shot = {n: pathlib.Path(q).read_bytes() for n, q in r["screens"].items()}
                mid = [shot[f"g{k}"] for k in range(1, 13)]
                return {"held RIGHT: one slice at once, again after 0.4 s, then every 0.08 s, to the last":
                        cur[:9] == [1, 1, 2, 2, 3, 3, 4, 4, 5],
                        "let go: no more": cur[9] == 5 and seq(sheld_g["slc_repeats"]) == [4]
                        and held[0] >> 15 & 1 == 1 and held[1] >> 15 & 1 == 0,
                        "BUG-01 ZOOM: the view drawn is the view set from the next UI pass on (no glide)":
                        glide[0] in (144000, 72000) and glide[1:] == [72000] * 12,
                        "BUG-01 the zoomed screen at once, the same on every pass after": len(set(mid)) == 1 and shot["r0"] not in mid,
                        "at rest the screen is the one the same view gives with no glide":
                        shot["r1"] == shot["s1"] == mid[-1] and rest == 72000 and seq(sheld_g["slc_vis0"]) == [120000 - (72000 * (120000 * 1024 // 144000) // 1024)]}

            def slc_body(tdir):
                rc, out = run("slice menus", slc_cmd, logs, env=EMU_ENV, trace=tdir)
                busy_ok, busy_why = True, ""
                if held_cmd:
                    hrc, hout = run("slice held", held_cmd, logs, env=EMU_ENV, trace=tdir)
                    hf = held_facts() if hrc == 0 and sheld_js.exists() else {"ran": False}
                    if not all(hf.values()):
                        return False, "sliceheld: " + str(hf) + hout[-600:]
                if busy_cmd:
                    brc, bout = run("slice busy", busy_cmd, logs, env=EMU_ENV, trace=tdir)
                    busy_ok = brc == 0 and re.findall(r"link16 slicebusy: .*\"ok\": (true|false)", bout) == ["true"]
                    busy_why = "" if busy_ok else " slicebusy: " + bout[-1500:]
                why, good = out[-800:] + busy_why, False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    m = r["memory"]
                    shots = {n: pathlib.Path(r["screens"][n]).read_bytes() for n in ("p0", "m", "g", "e1", "e2", "y0", "y1")}
                    table = list(_st.unpack(">9I", bytes.fromhex(m[g["slc_sl"]])))
                    notes = [int(x["D4"], 16) for x in r["regs_at"].get("0x400576ca", [])]
                    split = list(_st.unpack(">12I", bytes.fromhex(m[f"{g['slc_sl']}@3"])))
                    facts = {"drawn": len({shots[n] for n in ("p0", "m", "g", "e1", "e2")}) >= 4,
                             "v0.33: YES after FUNC + LEFT answers on a SLICE page": shots["y0"] != shots["y1"],
                             "picked": int(m[g["slc_cur"]], 16) == 1,
                             "start moved": table[3] > 36000 and table[:3] == [0, 30000, 0],
                             # slice 2 (start s, end 70000) split at its middle: s..mid, mid..70000
                             "split": int(m[g["slc_ns"]], 16) == 4 and split[3] == table[3]
                             and split[6] == split[3] + (70000 - split[3]) // 2 == split[4]
                             and split[7] == 70000
                             and split[9:12] == [70000, 140000, 70000],   # slice 3, as it was
                             "LEFT removes the new right half and returns the selection to the left half":
                             int(m[f"{g['slc_ns']}@4"], 16) == 3 and int(m[f"{g['slc_cur']}@5"], 16) == 1
                             and list(_st.unpack(">9I", bytes.fromhex(m[f"{g['slc_sl']}@6"]))) == split[:6] + split[9:],
                             "second LEFT removes the selected interval and preserves the outer slices":
                             int(m[f"{g['slc_ns']}@8"], 16) == 2
                             and list(_st.unpack(">9I", bytes.fromhex(m[f"{g['slc_sl']}@9"])))[:6] == split[:3] + split[9:],
                             "FUNC + E: the normal step": (lambda c, a, b: b[3 * c] - a[3 * c] >= 3 * (0x23280 // 128))(
                                 int(m[f"{g['slc_cur']}@5"], 16),
                                 _st.unpack(">9I", bytes.fromhex(m[f"{g['slc_sl']}@6"])),
                                 _st.unpack(">9I", bytes.fromhex(m[f"{g['slc_sl']}@7"]))),
                             "closed": int(m[g["slc_state"]], 16) == 0,
                             # v0.48 (the owner: the DT2's stock behaviour): each key its own
                             # note, the DSP the slice (note - C1) wrapped. The notes are
                             # stock's: the same snapshot, keys (trig 9, 10, 2) and call site
                             # on stock OS 1.11 give 60, 63, 75 (its project's KEYBOARD is a
                             # scale, not chromatic; measured 2026-11-10). 0.648-t17: here no slot's
                             # slices are known (the emulator loads no +Drive image), so the keys
                             # still send stock's notes; the mapped notes: the slicekeys step
                             "slice notes": notes == [60, 63, 75]}
                    good = all(facts.values()) and busy_ok
                    why = str(facts) + f" notes {notes}" + busy_why
                return good, ("menu, grid dialog and editor drawn; RIGHT picks slice 2, E moves its start, NO "
                 "closes; FUNC + RIGHT selects the new right half, repeated FUNC + LEFT deletes each selection and moves left; FUNC + E moves at the normal step; KEYBOARD on a SLICE track with no slices known: each key its own note, stock's (trig 9, 10, 2: 60, 63, 75, as stock OS 1.11 gives)"
                              + ("; v0.40: EDIT SLICE POINTS and CREATE SLICE GRID (TR.DET OFF, ON, after CLEAR) reach the "
                                 "editor every time while the loader, TRIM's read, LOAD TO PROJECT, a preview, refused reads, "
                                 "a take saving and normalising, a project switch are in flight; LINKED START/END move the "
                                 "neighbour, bounded; UNLINKED as before" if busy_cmd else "")
                              if good else why)
            later("slice", "SLICE menus and SLICES keys (ColdFire)", "SLICE menus and SLICES keys (ColdFire)", [slc_cmd, busy_cmd, held_cmd, sorted(EMU_ENV.items())], slc_body)

        # 6e-k. 0.648-t17 (the owner, 2026-12-11, "fix 1", for a user's report: "If i have 4 slices, they map
        # chrmatically starting C, C#, D, D2. when I add the 5th slice, it takes over C, and slice 1 is now C#"):
        # KEYBOARD on a SLICE or GRID track at SLCE NOTE: the first key ([TRIG 9]) plays slice 1 and each semitone up
        # the next, whatever the count; up to 13 slices at every octave, with more each octave up moves on 12. One run
        # (scripts/slice_keys_gate.py): the 16 keys under 20 setups (GRID 4..64, SLICE 5, 13, 14, three octaves; SLCE a
        # fixed slice, SAMP OFF, no slices, the snapshot's own machines: stock's notes), every note-on against the
        # rule written out there, every note-off its note-on's, a key held across a count change
        if "smp_dir_ok" in lay and (ROOT / "csrc/sampler/slice_keys.h").exists():
            import slice_keys_gate as SKG       # noqa: PLC0415
            from dnfw.sampler import machines as SMx    # noqa: PLC0415
            sk_slot = {"SLCE": SMx.RECORDS[SMx.SLICE_REC][0], "GRID": SMx.RECORDS[SMx.GRID_REC][0],
                       "SAMP": SMx.RECORDS[SMx.SAMP_REC][0]}
            sk_js = work / "slicekeys.json"
            sk_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", SKG.steps(lay, sk_slot), "--regs-at", SKG.ON_VA,
                      "--regs-at", SKG.OFF_VA, "--regs-last", "400", "--count", SKG.SITE_VA, "--args-at", SKG.OCT_VA, "--json", sk_js]

            def sk_body(tdir):
                rc, out = run("slice keys", sk_cmd, logs, env=EMU_ENV, trace=tdir)
                if rc != 0 or not sk_js.exists():
                    return False, out[-1200:]
                f = SKG.facts(json.loads(sk_js.read_text()))
                good = len(f) > 3 and all(f.values())
                return good, ("KEYBOARD on SLICE and GRID at SLCE NOTE: [TRIG 9] plays slice 1 and each semitone the "
                              "next (GRID 4..64, SLICE 5, 13, 14; an octave up and down: 12 slices on or back), each key the nearest "
                              "note of its slice; SLCE a fixed slice, SAMP OFF, no slices, other machines: stock's "
                              "notes; every note-off its note-on's, a key held across a count change too"
                              if good else str({k: v for k, v in f.items() if not v}))
            later("slicekeys", "SLICE and GRID keyboard at SLCE NOTE: the first key plays slice 1 (ColdFire)",
                  "SLICE and GRID keyboard at SLCE NOTE: the first key plays slice 1 (ColdFire)",
                  [sk_cmd, sorted(EMU_ENV.items())], sk_body)

        # 6g. v0.25, GRID's ALLOCATE SLICE (YES on a GRID track's page): trigs placed on steps
        # 1, 3, 5 in GRID RECORDING; CREATE LINEAR LOCKS locks slices 1, 2, 3 on them (the
        # stock's own lock calls, read back through its GET); RANDOM twice, then NO exits with
        # RANDOM's locks kept (v0.60, impbox: as the DT2; NO used to put the linear ones back)
        if "slc_alloc_n" in lay:
            from dnfw.sampler import machines as SMx    # noqa: PLC0415
            sid = SMx.SLICE_REC
            kit = 0x4210C08C
            get = ",".join(f"call:0x40037c52:0:{sid}:{k},wait:2" for k in (0, 2, 4))
            grid_cell = kit + 52 + 20 + 2 * SMx.RECORDS[SMx.GRID_REC][0]
            steps = (f"wait:3,poke:{kit + 52 + 0xDE:#x}:0c,poke:{grid_cell:#x}:6000,wait:4,tap:2,wait:6,tap:19,wait:6,tap:25,wait:4,"
                     f"tap:27,wait:4,tap:29,wait:4,tap:19,wait:6,yes,wait:6,png:m,yes,wait:6,"
                     f"mem:{lay['slc_alloc_n']:#x}:4,{get},yes,wait:6,down,wait:3,yes,wait:6,yes,wait:6,{get},"
                     f"no,wait:6,mem:{lay['slc_state']:#x}:4,{get}")
            # v0.42 (NiKo, v0.40): CREATE RANDOM LOCKS stays open after its YES; another track
            # (TRACK + [TRIG 2]) must close it, YES there must not open it again, and back on the
            # GRID track YES opens it, a page key (tap 5) closes it, YES there not again
            letgo = "slc_letgo" in lay
            if letgo:
                st_, lg_ = f"{lay['slc_state']:#x}", f"{lay['slc_letgo']:#x}"
                steps += (f",yes,wait:6,down,wait:3,yes,wait:6,mem:{st_}:4,"
                          f"press:16,wait:2,press:26,wait:3,release:26,wait:2,release:16,wait:10,"
                          f"mem:0x42431a6c:1,mem:{st_}:4,mem:{lg_}:4,png:t2,yes,wait:8,mem:{st_}:4,png:t2y,no,wait:6,yes,wait:8,mem:{st_}:4,no,wait:6,"
                          f"press:16,wait:2,press:25,wait:3,release:25,wait:2,release:16,wait:10,"
                          f"yes,wait:6,mem:{st_}:4,tap:5,wait:10,mem:{st_}:4,yes,wait:8,mem:{st_}:4,png:p5y,"
                          f"no,wait:4,tap:2,wait:8")
            js = work / "alloc.json"
            al_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", steps, "--png-dir", work / "alloc", "--json", js]

            alloc64_report = work / "alloc64.json"
            alloc64_cmd = [ui_python, "-u", "scripts/emu_v0647_locks.py", "--id", "GRID-64",
                           "--main", bdir / "section_3_MAIN_OS.bin", "--stock", work / "stock_section_3_MAIN_OS.bin",
                           "--snapshot", snap, "--layout", ROOT / "src/dnfw/mods/waverider_code.json",
                           "--json", alloc64_report, "--png-dir", work / "alloc64"]

            def al_body(tdir):
                rc, out = run("grid allocate", al_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    m = r["memory"]
                    d0 = [c["d0"] for c in r["direct_calls"]]
                    sts = [int(v, 16) for k, v in m.items() if k.split("@")[0] == hex(lay["slc_state"])]
                    facts = {"three trigs locked": int(m[hex(lay["slc_alloc_n"])], 16) == 3,
                             "linear: slices 1, 2, 3": d0[:3] == [512, 1024, 1536],
                             "closed": sts[:1] == [0],
                             # v0.60 (impbox): NO exits and keeps RANDOM's locks, as the DT2 does
                             "RANDOM changed the locks": d0[3:6] != [512, 1024, 1536],
                             "RANDOM picks valid fixed slices on the 64-slice grid":
                             all(v == 0x7f00 or (v % 512 == 0 and 512 <= v <= 63 * 512) for v in d0[3:6]),
                             "NO keeps RANDOM's locks": len(d0) >= 9 and d0[6:9] == d0[3:6]}
                    if letgo:
                        trk = [int(v, 16) for k, v in m.items() if k.split("@")[0] == "0x42431a6c"]
                        lgv = [int(v, 16) for k, v in m.items() if k.split("@")[0] == hex(lay["slc_letgo"])]
                        facts.update({"RANDOM stays open after YES": sts[1:2] == [5],
                                      "on track 2": trk == [1],
                                      "another track closes it": sts[2:3] == [0] and lgv[:1] >= [1],
                                      "YES on track 2 opens nothing": sts[3:4] == [0],
                                      "YES again on track 2 opens nothing": sts[4:5] == [0],
                                      "back: YES opens it": sts[5:6] == [5],
                                      "a page key closes it": sts[6:7] == [0],
                                      "YES off the page opens nothing": sts[7:8] == [0]})
                    good = all(facts.values())
                    why = str(facts) + f" {d0} states {sts}"
                if not good:
                    return False, why
                rc, out = run("GRID 64 allocation", alloc64_cmd, logs, env=ui_env, trace=tdir)
                if rc or not alloc64_report.is_file():
                    return False, out[-1200:]
                report = json.loads(alloc64_report.read_text())
                endpoint = [n << 9 for n in range(1, 64)] + [0x7f00]
                linear, random = report.get("linear", []), report.get("random", [])
                main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
                good = (report.get("id") == "GRID-64" and report.get("passed") is True
                        and report.get("section3_sha256") == main_hash and linear == endpoint + endpoint[:1]
                        and len(random) == 65 and 0x7f00 in random and set(random) <= set(endpoint))
                return good, ("GRID's ALLOCATE SLICE keeps its locks on exit, closes on a track/page change, "
                              "wraps 65 notes through slices 1..64,1, and RANDOM reaches slice 64" if good else str(report)[-1600:])
            later("alloc", "GRID allocate slice locks (ColdFire)", "GRID allocate slice locks (ColdFire)",
                  [al_cmd, alloc64_cmd, [sha], sorted(EMU_ENV.items()), sorted(ui_env.items())], al_body)

        # 6f. v0.25: the sample pages' playhead (the DSP's positions, poked as the link would
        # leave them), the DT2-style sample list (it opens on SAMP's change; DOWN moves SAMP,
        # NO puts it back and closes it), the folder browser (FUNC + YES: a folder entered, a
        # sample picked sets SAMP and closes both), and modulation on SAMP moved through the
        # loaded slots (smp_mod_apply, called on the parameter mirror)
        if "smp_mod_apply" in lay:
            from dnfw.sampler import machines as SMx    # noqa: PLC0415
            M = SMx.MIRROR
            kit = 0x4210C08C
            snd0 = kit + 52
            samp0 = snd0 + 0x6A

            def samp_all(v):
                return [f"poke:{kit + 52 + 1163 * t + 0x6A:#x}:{v:02x}00" for t in range(16)]
            d = bytearray(0x1000)
            struct.pack_into("<II", d, 0, 0x31504D53, 4)
            for k, (fr, nm) in enumerate([(48000, "KICK"), (96000, "SHS_HAU"), (0, ""), (24000, "SNARE")]):
                if fr:
                    struct.pack_into("<IIfI", d, 8 + 16 * k, 0x84001000 + 0x40000 * k, fr, 1.0, 1)
                d[0x808 + 8 * k:0x808 + 8 * k + len(nm)] = nm.encode()
            ov = bytes((40 + (j * 7) % 150) for j in range(100))
            fb, sb = SMx.META_FOLDER_BYTES, SMx.META_SLOT_BYTES
            mt = bytearray(SMx.META_BYTES)
            struct.pack_into("<III", mt, 0, SMx.META_MAGIC, 1, 2)
            mt[12:22] = b"drum_loops"
            mt[12 + fb:12 + fb + 5] = b"loops"
            for k in range(128):
                mt[12 + SMx.META_FOLDERS * fb + sb * k] = 0xFF
            for k, f, nm in ((0, 0, "kick"), (1, 1, "shs_haunt_tape_56_drum_lo"), (3, 0xFF, "snare")):
                r0 = 12 + SMx.META_FOLDERS * fb + sb * k
                mt[r0] = f
                mt[r0 + 4:r0 + 4 + len(nm)] = nm.encode()
            cell = 0x800068E4 + 34 + 86
            mem = lambda va, n=4: f"mem:{va:#x}:{n}"          # noqa: E731
            st = ["wait:2"] + [f"poke:{kit + 52 + 1163 * t + 0xDE:#x}:08" for t in range(16)] + samp_all(2)
            st += [f"poke:{M:#x}:{d[:0xC10].hex()}"] + [f"poke:{M + 0x1000 + 100 * k:#x}:{ov.hex()}" for k in (0, 1, 3)]
            st += [f"poke:{M + 0x80000:#x}:{mt.hex()}", f"poke:{lay['smp_dir_ok']:#x}:00000001",
                   f"poke:{lay['smp_meta_ok']:#x}:00000001"]
            base = list(st)                     # (the pool as loaded: 6i starts from it too)
            st += ["wait:6", "tap:2", "wait:6", "png:p2", f"poke:{lay['smp_periods']:#x}:00000000",
                   f"poke:{lay['smp_pos_at']:#x}:00000000", f"poke:{lay['smp_pos']:#x}:" + "8000" * 16,
                   "wait:12", "png:ph1", f"poke:{lay['smp_pos']:#x}:" + "C000" * 16, "wait:36", "png:ph2"]
            # v0.40 (owner: "the slice machine's on-screen indicators are a little slow to catch
            # up"): the DSP's packets through smp_pos_in, two voices on the page's track (the
            # snapshot's table gives every voice to track 1, the active one): a note at 0x2000,
            # then a second at 0xA000 while the first still sounds -- the playhead is the NEWER
            # note's (v0.30..v0.39: the lower position's, the older note's until it ended);
            # then the first voice retriggered at 0xE000: that one. Each moved column is drawn by the
            # next UI pass after 40 frames (the emulator's frame counter moves only by addl);
            # a playhead that stays in its column asks for no redraw
            ph_new = "smp_pos_in" in lay
            ph_cmd, phjs = None, work / "playhead.json"
            if ph_new:                          # (a run of its own: the list's steps below are timed)
                F_ = "0x4058e8d4"
                pkt = 0x46A23000                 # (above the harness's call stack: SENTINEL + 0x2C00)
                per = f"{lay['smp_periods']:#x}"
                wd = f"{lay['wr_draws']:#x}"

                def packet(n, v0, v1):
                    return [f"poke:{per}:{n:08x}", f"poke:{pkt:#x}:{v0:04x}{v1:04x}" + "ffff" * 14,
                            f"call:{lay['smp_pos_in']:#x}:{pkt:#x}", f"addl:{F_}:40", "wait:3"]
                ps = base + ["wait:6", "tap:2", "wait:6", "png:v0", "mem:0x42431a6c:1"]
                for n, v0, v1, nm in ((100, 0x2000, 0xFFFF, "v1"), (101, 0x2100, 0xA000, "v2"),
                                      (102, 0x2108, 0xA008, "v3"), (103, 0xE000, 0xA010, "v4")):
                    ps += packet(n, v0, v1) + [f"call:{lay['smp_playhead']:#x}:0", f"png:{nm}", mem(lay["wr_draws"])]
                ph_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", ",".join(ps), "--png-dir", work / "playhead", "--json", phjs]
            st += ["tap:2", "wait:6"]
            # FUNC + YES enters the store chooser directly from the picker.
            # The old folder fixtures deliberately exercise folder operations. A
            # normal YES now opens the flat bank, RIGHT opens RAM folder management.
            enter_ram_folders = "right" if "smp_fb_bank_view" in lay else "yes"
            # v0.27: SAMP set without a turn (TRACK + PLAY's clear, a load) leaves the list
            # closed; a turn of SAMP (encoder D) opens it
            # (the emulator's encoders do not move a stock page's value, so a turn is the stock
            # setter's own call of smp_quant on SAMP's slot, then the value it writes)
            def turn(v):                        # (and a redraw asked for, as the turn's own would)
                return [f"call:{lay['smp_quant']:#x}:sound0:{SMx.RECORDS[SMx.SAMP_REC][0]}:{v << 8:#x}:{SMx.SAMP_REC}",
                        f"poke:{samp0:#x}:{v:02x}00", f"poke:{lay['smp_overlay_dirty']:#x}:00000001"]
            st += samp_all(3) + [f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10", "png:l0",
                                 mem(lay["smp_lst_open"])]      # (redrawn: the change is seen, and opens nothing)
            st += samp_all(2) + ["wait:10"] + turn(4) + ["wait:10", "png:l1", mem(lay["smp_lst_open"]), "down",
                                 "wait:8", "png:l2", mem(samp0, 2), "no", "wait:8", "png:l3", mem(samp0, 2),
                                 mem(lay["smp_lst_open"])]
            st += samp_all(2) + ["wait:10"] + turn(3) + ["wait:10", "png:l4", "press:17", "wait:2", "yes", "wait:2", "release:17",
                                 "wait:8", enter_ram_folders, "wait:6", "png:b1", mem(lay["smp_fb_open"]), "yes", "wait:8", "png:b2",
                                 mem(lay["smp_fb_folder"]), "down", "wait:2", "yes", "wait:8", "png:b3t",
                                 mem(samp0, 2), mem(lay["smp_fb_open"]),
                                 "right", "wait:6", "yes", "wait:8", "png:b3",
                                 mem(samp0, 2), mem(lay["smp_fb_open"]), mem(lay["smp_lst_open"])]
            # (v0.33: YES on a sample in PROJECT RAM ticks it, as the DT2's; RIGHT, LOAD TRK assigns)
            # The standalone manager remembers PROJECT RAM; enter its folder view.
            # the SAMPLE ACTION menu: into "loops", RIGHT on its sample, DELETE, asked, YES
            st += samp_all(3) + ["wait:10"] + turn(2) + ["wait:10", "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:8",
                                 enter_ram_folders, "wait:6", "down", "wait:4", "yes", "wait:6", "right", "wait:6", "png:m1", "down", "wait:3",
                                 "down", "wait:3", "yes", "wait:6", "png:m2", "yes", "wait:8", "png:m3",
                                 mem(M + 8 + 16 + 4, 4)]
            # (v0.30: the reach scaled by depth over the loaded samples, held at the ends. The
            # DELETE above emptied slot 1, so two are loaded: slots 0 and 3. SAMP 1 (slot 0):
            # +43 one sample on (SAMP 4), +125 to the last and no further (SAMP 4), +1 none
            # (SAMP 1). v0.29's first form set SAMP 2, the slot just deleted, and counted three)
            # (v0.40: the reference is the voice's target cell, the sound's value or the trig's
            # lock: SAMP 1 there as the sound's, as stock's sync puts it)
            st += [f"poke:0x800052a8:{snd0:08x}", f"poke:{samp0:#x}:0100", f"poke:{cell - 0x800068E4 + 0x80003AF0:#x}:0100",
                   f"onpc:0x400db22c:{cell:#x}:2c00",
                   f"call:{lay['smp_mod_apply']:#x}:0x800068e4", mem(cell, 2),
                   f"onpc:0x400db22c:{cell:#x}:7e00", f"call:{lay['smp_mod_apply']:#x}:0x800068e4", mem(cell, 2),
                   f"onpc:0x400db22c:{cell:#x}:0200", f"call:{lay['smp_mod_apply']:#x}:0x800068e4", mem(cell, 2)]
            # (v0.45: smp_mod_apply sets SAMP to the target first -- a slot never glides -- and
            # then runs the stock apply, which adds the modulation: the modulated value goes in
            # where that apply adds it, on its entry, not before the call)
            js = work / "samplist.json"
            sl_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", ",".join(st), "--png-dir", work / "samplist", "--json", js]

            def sl_body(tdir):
                rc, out = run("sample list", sl_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    m = r["memory"]
                    shots = {n: pathlib.Path(r["screens"][n]).read_bytes() for n in ("p2", "ph1", "ph2", "l1", "b1", "b2")}
                    lo, fo, ff = (hex(lay[k]) for k in ("smp_lst_open", "smp_fb_open", "smp_fb_folder"))
                    sp, ce = hex(samp0), hex(cell)
                    o = 0
                    facts = {"playhead drawn and moving": len({shots["p2"], shots["ph1"], shots["ph2"]}) == 3,
                             "v0.27: SAMP set without a turn leaves the list closed": int(m[lo], 16) == 0,
                             "list opens on a turn": int(m[f"{lo}@{1 + o}"], 16) == 1,
                             "DOWN moves SAMP": m[sp] == "0500",
                             "NO puts it back and closes": m[f"{sp}@{3 + o}"] == "0200" and int(m[f"{lo}@{4 + o}"], 16) == 0,
                             "browser opens, a folder entered": int(m[fo], 16) == 1 and int(m[ff], 16) == 0
                             and shots["b1"] != shots["b2"],
                             "v0.33: YES on a sample ticks it: SAMP kept, the browser up":
                             m[f"{sp}@{7 + o}"] == "0200" and int(m[f"{fo}@{8 + o}"], 16) == 1,
                             "RIGHT, LOAD TRK: SAMP, both closed": m[f"{sp}@{9 + o}"] == "0100" and int(m[f"{fo}@{10 + o}"], 16) == 0
                             and int(m[f"{lo}@{11 + o}"], 16) == 0,
                             "DELETE in the SAMPLE ACTION menu empties the slot": m[hex(M + 28)] == "00000000"
                             and len({pathlib.Path(r["screens"][n]).read_bytes() for n in ("m1", "m2", "m3")}) == 3,
                             "modulated SAMP through the loaded slots, by depth, held at the last":
                             [m[ce], m[f"{ce}@{14 + o}"], m[f"{ce}@{15 + o}"]] == ["0400", "0400", "0100"]}
                    if ph_new:
                        prc, pout = run("playhead", ph_cmd, logs, env=EMU_ENV, trace=tdir)
                        pr = json.loads(phjs.read_text()) if prc == 0 and phjs.exists() else {"memory": {}, "screens": {}}
                        pm = pr["memory"]
                        heads = [c["d0"] for c in pr.get("direct_calls", []) if int(c["fn"], 16) == lay["smp_playhead"]]
                        sh = {n: pathlib.Path(pr["screens"][n]).read_bytes() if n in pr["screens"] else b""
                              for n in ("v0", "v1", "v2", "v3", "v4")}
                        dr = [int(pm[k], 16) for k in (wd, f"{wd}@2", f"{wd}@3", f"{wd}@4") if k in pm]
                        facts["v0.40: the newest note's playhead (0x2000, then 0xA000 over 0x2100, 0xA008, the first voice again at 0xE000)"] = (
                            pm.get("0x42431a6c") == "00" and heads == [0x2000, 0xA000, 0xA008, 0xE000])
                        facts["v0.40: a moved playhead drawn at the next pass, a still one not redrawn"] = (
                            len(dr) == 4 and sh["v1"] != sh["v0"] and sh["v2"] != sh["v1"] and dr[1] > dr[0]
                            and dr[2] == dr[1] and sh["v3"] == sh["v2"] and sh["v4"] != sh["v3"] and dr[3] > dr[2])
                        why_ph = f" playheads {heads} draws {dr}"
                    else:
                        why_ph = ""
                    good = all(facts.values())
                    why = str(facts) + why_ph
                return good, ("the playhead drawn where the DSP says"
                              + ("; v0.40: the newest note's, drawn at the next pass when its column moves, no redraw when it does not"
                                 if ph_new else "") + "; SAMP set without a turn opens nothing, a turn opens the list, DOWN moves it, NO "
                              "puts it back; FUNC + YES's browser enters a folder, YES ticks a sample and RIGHT, LOAD TRK assigns it; "
                              "its SAMPLE ACTION menu deletes; modulation on SAMP steps through the loaded slots" if good else why)
            later("samplist", "sample list, browser, playhead (ColdFire)", "sample list, browser, playhead (ColdFire)", [sl_cmd, ph_cmd, sorted(EMU_ENV.items())], sl_body)

        # ep/stretch (De-Pattern's RIFT v0.16 step, SMEAR at type 14 here): MACHINE SEL's commit gives SMEAR its
        # own start (rec.c smr_default: SPD +1, the loop the whole sample...), its page 1 and its own page 2 are
        # drawn (each its own), its records named for SMEAR and offered to the LFOs
        if "smp_machine_commit" in lay and "wr_lfo_mask" in lay:
            from dnfw.sampler import machines as SMs    # noqa: PLC0415
            from dnfw.waverider import pages as PGs     # noqa: PLC0415
            kit = 0x4210C08C
            snd0 = kit + 52
            ty_ = snd0 + 0xDE
            recs = 0x401F7F94
            cm = lay["smp_machine_commit"]
            smr = SMs.TYPE_OF["SMEAR"]
            rows = [ln for ln in PGs.smr_defaults_header().splitlines() if "smr_" in ln]
            rids = [int(x) for x in rows[0].split("{")[1].split("}")[0].split(",")]
            dws = [int(x) for x in rows[1].split("{")[1].split("}")[0].split(",")]
            ss = ["wait:300", f"wait:3,poke:{ty_:#x}:08",   # (wait:300: quasmod 1.0's start, FACTORY PROJECT >> +DRIVE, ends first) f"poke:{snd0 + 20 + 2 * 43:#x}:0500", "wait:4", "tap:2", "wait:6",
                  "func-src", "wait:20", "down", "wait:4", "yes", "wait:20",
                  f"call:{cm:#x}:arg1@{cm:#x}:0:{smr}:arg4@{cm:#x}:arg5@{cm:#x}", "wait:10", "types"]
            ss += [f"mem:{snd0 + 20 + 2 * SMs.RECORDS[r][0]:#x}:2" for r in rids]
            ss += ["no", "wait:10", "png:p0", "tap:2:0.3", "wait:20", "png:p1"]
            named = [r for r, _s, _l in SMs.PAGES["SMEAR"] + SMs.PAGES2["SMEAR"] if r]
            ss += [f"mem:{recs + 60 * r + 0x30:#x}:4" for r in named]
            ss += [f"call:{lay['wr_lfo_mask']:#x}:{r}" for r in named]
            sjs, ssf = work / "smear.json", work / "smear.steps"
            ssf.write_text(",".join(ss))
            sm_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--args-at", hex(cm), "--steps", f"@{ssf}", "--png-dir", work / "smear",
                      "--json", sjs]

            def sm_body(tdir):
                rc, out = run("smear", sm_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and sjs.exists():
                    r = json.loads(sjs.read_text())
                    m = r["memory"]
                    keys = [k for k in m if not k.startswith("types")]
                    words = [int(m[k], 16) for k in keys[:len(rids)]]
                    ptrs = [int(m[k], 16) for k in keys[len(rids):]]
                    blobs = list(platform.runtime(sec3))

                    def cstr(ptr):
                        for va, blob in blobs:
                            if va <= ptr < va + len(blob):
                                end = blob.index(b"\0", ptr - va)
                                return blob[ptr - va:end].decode("ascii", "replace")
                        return f"<{ptr:#x}>"
                    shorts = [cstr(x) for x in ptrs]
                    want_s = [sh for r_, sh, _l in SMs.PAGES["SMEAR"] + SMs.PAGES2["SMEAR"] if r_]
                    masks = [c["d0"] for c in r["direct_calls"] if int(str(c["fn"]), 0) == lay["wr_lfo_mask"]]
                    shots = {k: pathlib.Path(v).read_bytes() for k, v in r["screens"].items()}
                    types = m.get("types@0") or [None]
                    facts = {f"MACHINE SEL's commit: track 1 is SMEAR (type {smr})": types[0] == smr,
                             "its controls at SMEAR's own start (smr_default)": words == dws,
                             "page 1 and page 2 drawn, each its own": shots.get("p0") != shots.get("p1"),
                             "its records named for SMEAR": shorts == want_s,
                             "every one an LFO destination": len(masks) == len(named) and all(x != 0 for x in masks),
                             "no fault reported, no stack freed": not r.get("fault_reports") and not r.get("stack_frees")}
                    good = all(facts.values())
                    why = (json.dumps({k: v for k, v in facts.items() if not v}) + f" words={[hex(w) for w in words]} "
                           f"want={[hex(w) for w in dws]} shorts={shorts} masks={masks} types={types[:2]}")[:1500]
                return good, ("SMEAR: MACHINE SEL gives it its own start; its two pages drawn; its records "
                              "named and offered to the LFOs" if good else why)
            later("smear", "SMEAR: MACHINE SEL, its start, its two pages, LFO names (ColdFire)",
                  "SMEAR: MACHINE SEL, its start, its two pages, LFO names (ColdFire)", [sm_cmd, sorted(EMU_ENV.items())], sm_body)
            # ep/stretch: TSTRETCH (type 15), as SMEAR's step: MACHINE SEL, SIZE/HITS at their start, both pages
            kit = 0x4210C08C
            snd0 = kit + 52
            ty_ = snd0 + 0xDE
            recs = 0x401F7F94
            cm = lay["smp_machine_commit"]
            smr = SMs.TYPE_OF["TSTRETCH"]
            rows = [ln for ln in PGs.tst_defaults_header().splitlines() if "tst_" in ln]
            rids = [int(x) for x in rows[0].split("{")[1].split("}")[0].split(",")]
            dws = [int(x) for x in rows[1].split("{")[1].split("}")[0].split(",")]
            ss = ["wait:300", f"wait:3,poke:{ty_:#x}:08",   # (wait:300: quasmod 1.0's start, FACTORY PROJECT >> +DRIVE, ends first) f"poke:{snd0 + 20 + 2 * 43:#x}:0500", "wait:4", "tap:2", "wait:6",
                  "func-src", "wait:20", "down", "wait:4", "yes", "wait:20",
                  f"call:{cm:#x}:arg1@{cm:#x}:0:{smr}:arg4@{cm:#x}:arg5@{cm:#x}", "wait:10", "types"]
            ss += [f"mem:{snd0 + 20 + 2 * SMs.RECORDS[r][0]:#x}:2" for r in rids]
            ss += ["no", "wait:10", "png:p0", "tap:2:0.3", "wait:20", "png:p1"]
            named = [r for r, _s, _l in SMs.PAGES["TSTRETCH"] + SMs.PAGES2["TSTRETCH"] if r]
            ss += [f"mem:{recs + 60 * r + 0x30:#x}:4" for r in named]
            ss += [f"call:{lay['wr_lfo_mask']:#x}:{r}" for r in named]
            tjs, tsf = work / "tstretch.json", work / "tstretch.steps"
            tsf.write_text(",".join(ss))
            ts_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--args-at", hex(cm), "--steps", f"@{tsf}", "--png-dir", work / "tstretch",
                      "--json", tjs]

            def ts_body(tdir):
                rc, out = run("tstretch", ts_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and tjs.exists():
                    r = json.loads(tjs.read_text())
                    m = r["memory"]
                    keys = [k for k in m if not k.startswith("types")]
                    words = [int(m[k], 16) for k in keys[:len(rids)]]
                    ptrs = [int(m[k], 16) for k in keys[len(rids):]]
                    blobs = list(platform.runtime(sec3))

                    def cstr(ptr):
                        for va, blob in blobs:
                            if va <= ptr < va + len(blob):
                                end = blob.index(b"\0", ptr - va)
                                return blob[ptr - va:end].decode("ascii", "replace")
                        return f"<{ptr:#x}>"
                    shorts = [cstr(x) for x in ptrs]
                    want_s = [sh for r_, sh, _l in SMs.PAGES["TSTRETCH"] + SMs.PAGES2["TSTRETCH"] if r_]
                    masks = [c["d0"] for c in r["direct_calls"] if int(str(c["fn"]), 0) == lay["wr_lfo_mask"]]
                    shots = {k: pathlib.Path(v).read_bytes() for k, v in r["screens"].items()}
                    types = m.get("types@0") or [None]
                    facts = {f"MACHINE SEL's commit: track 1 is TSTRETCH (type {smr})": types[0] == smr,
                             "SIZE and HITS at TSTRETCH's own start (tst_default)": words == dws,
                             "page 1 and page 2 drawn, each its own": shots.get("p0") != shots.get("p1"),
                             "its records named for TSTRETCH": shorts == want_s,
                             "every one an LFO destination": len(masks) == len(named) and all(x != 0 for x in masks),
                             "no fault reported, no stack freed": not r.get("fault_reports") and not r.get("stack_frees")}
                    good = all(facts.values())
                    why = (json.dumps({k: v for k, v in facts.items() if not v}) + f" words={[hex(w) for w in words]} "
                           f"want={[hex(w) for w in dws]} shorts={shorts} masks={masks} types={types[:2]}")[:1500]
                return good, ("TSTRETCH: MACHINE SEL gives it its own start; its two pages drawn; its records "
                              "named and offered to the LFOs" if good else why)
            later("tstretch", "TSTRETCH: MACHINE SEL, its start, its two pages, LFO names (ColdFire)",
                  "TSTRETCH: MACHINE SEL, its start, its two pages, LFO names (ColdFire)", [ts_cmd, sorted(EMU_ENV.items())], ts_body)

            # 6i1b. v0.637 (the owner's v0.636 ask: holding a trig in the DIGIPRO menu and assigning a
            # sample to it, "my rotating encoder D is supposed to show a submenu similar to the sample
            # selection"): on a sample track, [TRIG 1] held and D (SAMP) turned opens the sample list
            # as a lock's (smp_lst_lock); the trig let go, the list goes. Control: the same change of
            # SAMP with no trig held and no turn opens nothing. (The emulator's encoders do not move a
            # stock value and its frame count stands still: the turn is the encoder hook's record, D at
            # this frame, and the lock's value, as the stock setter writes them)
            if "smp_lst_lock" in lay and "smp_knob_code" in lay:
                F0 = "0x4058e8d4"
                ts = base + ["wait:6", "tap:2", "wait:6", f"poke:{F0}:00200000", "wait:2"]
                ts += samp_all(5) + [f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10",
                                     mem(lay["smp_lst_open"]), "png:t0"]                     # control
                ts += ["press:25", "wait:4", f"poke:{lay['smp_knob_at']:#x}:00200000",
                       f"poke:{lay['smp_knob_code']:#x}:00000004"] + samp_all(6) + [
                    f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10", "png:t1",
                    mem(lay["smp_lst_open"]), mem(lay["smp_lst_lock"]),
                    "release:25", "wait:10", "png:t2", mem(lay["smp_lst_open"]), mem(lay["smp_lst_lock"])]
                # BUG-02: reopen, then leave SRC while the trig remains held.
                ts += ["press:25", "wait:4", f"poke:{lay['smp_knob_at']:#x}:00200000",
                       f"poke:{lay['smp_knob_code']:#x}:00000004"] + samp_all(7) + [
                    f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10",
                    mem(lay["smp_lst_open"]), mem(lay["smp_lst_lock"]),
                    "tap:3", "wait:4", mem(lay["smp_lst_open"]), mem(lay["smp_lst_lock"]),
                    f"poke:{lay['smp_knob_code']:#x}:00000000", "tap:14", "wait:4", mem(lay["smp_knob_code"]),
                    "release:25", "wait:4"]
                tsjs = work / "trigsamp.json"
                ts_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", ",".join(ts), "--png-dir", work / "trigsamp", "--json", tsjs]

                picker_check = [ui_python, "-u", "scripts/emu_v0647_picker.py", "--source", ROOT,
                                "--build", bdir, "--snapshot", snap, "--stock", work / "stock_section_3_MAIN_OS.bin",
                                "--layout", ROOT / "src/dnfw/mods/waverider_code.json",
                                "--out", work / "BUG-02-picker"]

                def ts_body(tdir):
                    rc, out = run("trig-held SAMP list", ts_cmd, logs, env=EMU_ENV, trace=tdir)
                    if rc != 0 or not tsjs.exists():
                        return False, out[-800:]
                    r = json.loads(tsjs.read_text())
                    m = r["memory"]
                    lo, lk = hex(lay["smp_lst_open"]), hex(lay["smp_lst_lock"])
                    def values(addr):
                        key = hex(addr)
                        return [int(v, 16) for k, v in m.items() if k == key or k.startswith(key + "@")]
                    opens, locks = values(lay["smp_lst_open"]), values(lay["smp_lst_lock"])
                    seq = opens[:2] + locks[:1] + opens[2:3] + locks[1:2]
                    facts = {"control: no trig, no turn, nothing opens": seq[:1] == [0],
                             "a trig held and D turned: the list opens, as a lock's": seq[1:3] == [1, 1],
                             "the trig let go: the list goes": seq[3:5] == [0, 0],
                             "BUG-02 another page: picker closed and DOWN not translated":
                             opens[-2:] == [1, 0] and locks[-2:] == [1, 0]
                             and values(lay["smp_knob_code"]) == [0],
                             "each drawn": len({pathlib.Path(r["screens"][n]).read_bytes() for n in ("t0", "t1", "t2")}) >= 2}
                    if not all(facts.values()):
                        return False, f"BUG-02 display checks: {facts} {seq} {m}"
                    rc, out = run("BUG-02 held SAMP lock and selected row", picker_check, logs, env=ui_env, trace=tdir)
                    return rc == 0, out[-800:]
                later("trigsamp", "trig held + D: the sample list (ColdFire)", "trig held + D: the sample list (ColdFire)",
                      [ts_cmd, picker_check, sorted(ui_env.items())], ts_body)

            # 6i. v0.29: multi-select in the browser (a user's report: no way to delete all the
            # samples sent in). At the top, FUNC + YES marks every sample of "drum_loops"
            # (kick); RIGHT on "loops" opens its menu, SELECT ALL marks its sample; RIGHT,
            # DELETE: "DELETE 2?", YES: slots 0 and 1 emptied, the snare (no folder) kept; the
            # marks cleared, the browser still up, and the two emptied folders no longer shown
            if "smp_fb_mark_count" in lay:
                fbc, fbm = lay["smp_fb_count"], lay["smp_fb_mark_count"]
                lead = ["wait:6", "tap:2", "wait:6", f"poke:{lay['smp_periods']:#x}:00000000",     # (as 6f: the
                        f"poke:{lay['smp_pos_at']:#x}:00000000", "wait:12", "tap:2", "wait:6"]      # clock set)
                ms = base + lead + samp_all(3) + [f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10"] + turn(2) + [
                    "wait:10", "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:8", enter_ram_folders, "wait:6",
                    f"call:{fbc:#x}",
                    "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:6", "png:s1", f"call:{fbm:#x}",
                    "down", "wait:4", "right", "wait:6", "png:s2", "yes", "wait:6", f"call:{fbm:#x}",
                    "right", "wait:6", "down", "wait:3", "png:s3", "yes", "wait:6", "png:s4", "yes", "wait:10",
                    "png:s5", mem(M + 8), mem(M + 24), mem(M + 56), f"call:{fbm:#x}", mem(lay["smp_fb_open"]),
                    f"call:{fbc:#x}"]
                mjs = work / "multisel.json"
                ms_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", ",".join(ms), "--png-dir", work / "multisel", "--json", mjs]

                def ms_body(tdir):
                    rc, out = run("multi-select", ms_cmd, logs, env=EMU_ENV, trace=tdir)
                    why, good = out[-800:], False
                    if rc == 0 and mjs.exists():
                        r = json.loads(mjs.read_text())
                        m, calls = r["memory"], [c.get("d0") for c in r.get("direct_calls", [])]
                        shots = [pathlib.Path(r["screens"][n]).read_bytes() for n in ("s1", "s2", "s3", "s4", "s5")]
                        d0 = [int(str(x), 0) if x is not None else None for x in calls][1:]   # (the first: the turn's smp_quant)
                        facts = {"the top: three items (two folders, INCOMING)": d0[:1] == [3],
                                 "FUNC + YES on a folder marks its sample": d0[1:2] == [1],
                                 "SELECT ALL on the second folder: two marked": d0[2:3] == [2],
                                 "DELETE 2: slots 0 and 1 emptied, the snare kept": m[hex(M + 8)] == "00000000"
                                 and m[hex(M + 24)] == "00000000" and m[hex(M + 56)] != "00000000",
                                 "the marks cleared, the browser up, only INCOMING left":
                                 d0[3:5] == [0, 1] and int(m[hex(lay["smp_fb_open"])], 16) == 1,
                                 "each step drawn": len(set(shots)) == 5}
                        good = all(facts.values())
                        why = f"{facts} d0={d0}"
                    return good, ("FUNC + YES marks a folder's samples; SELECT ALL a folder's; DELETE takes the "
                                  "marked ones (DELETE 2?), keeps the rest, clears the marks, hides emptied folders"
                                  if good else why)
                later("multisel", "multi-select delete (ColdFire)", "multi-select delete (ColdFire)", [ms_cmd, sorted(EMU_ENV.items())], ms_body)

            # 6i2. v0.45: SELECT UNUSED (the DT2's 13.6.6; Wolljamin). Slots 0..7 loaded. Used: pattern
            # 0's kit, track 0 (ONESHOT) on SAMP 2 (slot 1); pattern 5's kit, track 3 on SAMP 4
            # (slot 3); a SAMP p-lock in pattern 5's table, track 3, step 0, on SAMP 7 (slot 6).
            # A decoy: pattern 7's track 0 is an FM machine whose slot-43 byte is 8 (slot 7):
            # not a sample machine, so not a use. Every other kit's types poked to 0 (FM).
            # SELECT UNUSED marks {0, 2, 4, 5, 7} (5); UNLOAD empties exactly those
            if "smp_fb_mark_unused" in lay:
                P0, PSTR, KSTR = 0x4121898C, 122478, 23921
                d2 = bytearray(d[:0xC10])
                for k in range(8):
                    struct.pack_into("<IIfI", d2, 8 + 16 * k, 0x84001000 + 0x40000 * k, 24000, 1.0, 1)
                us = list(base) + [f"poke:{M:#x}:{d2.hex()}"]
                for n in range(128):
                    for t in range(16):
                        if n == 0 or (n, t) == (5, 3):
                            continue
                        us.append(f"poke:{kit + KSTR * n + 52 + 1163 * t + 0xDE:#x}:00")
                us += [f"poke:{kit + 52 + 1163 * t + 0x6A:#x}:0000" for t in range(1, 16)]
                us += [f"poke:{kit + 52 + 0x6A:#x}:0200",
                       f"poke:{kit + KSTR * 5 + 52 + 1163 * 3 + 0xDE:#x}:08",
                       f"poke:{kit + KSTR * 5 + 52 + 1163 * 3 + 0x6A:#x}:0400",
                       f"poke:{kit + KSTR * 7 + 52 + 0xDE:#x}:00",
                       f"poke:{kit + KSTR * 7 + 52 + 0x6A:#x}:0800"]
                for n in range(128):                    # every pattern's SAMP index: no lock
                    tb = P0 + PSTR * n + 97872
                    us.append(f"poke:{tb + 20640:#x}:" + "ff" * (101 * 16))
                tb5 = P0 + PSTR * 5 + 97872
                us += [f"poke:{tb5 + 258 * 79:#x}:2b03" + "0700" + "ffff" * 127,
                       f"poke:{tb5 + 20640 + 101 * 3 + 43:#x}:4f",
                       "wait:4", f"call:{lay['smp_fb_mark_unused']:#x}"]
                us += [f"call:{lay['smp_fb_marked']:#x}:{k}" for k in range(8)]
                us += [f"call:{lay['smp_fb_delete']:#x}:0:0xffffffff", "wait:4"] + [mem(M + 8 + 16 * k + 4) for k in range(8)]
                ujs, usf = work / "unused.json", work / "unused.steps"
                usf.write_text(",".join(us))
                us_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", f"@{usf}", "--png-dir", work / "unused", "--json", ujs]

                def us_body(tdir):
                    rc, out = run("select unused", us_cmd, logs, env=EMU_ENV, trace=tdir)
                    why, good = out[-800:], False
                    if rc == 0 and ujs.exists():
                        r = json.loads(ujs.read_text())
                        m = r["memory"]
                        d0 = [int(str(c.get("d0")), 0) if c.get("d0") is not None else None
                              for c in r.get("direct_calls", [])]
                        fr = [int(m[hex(M + 8 + 16 * k + 4)], 16) for k in range(8)]
                        facts = {"five unused marked": d0[:1] == [5],
                                 "the marks are 0, 2, 4, 5, 7": [x & 1 for x in d0[1:9]] == [1, 0, 1, 0, 1, 1, 0, 1],
                                 "UNLOAD empties them, keeps 1, 3, 6 (a kit's SAMP, another pattern's kit, "
                                 "another pattern's SAMP lock; an FM track's byte ignored)":
                                 [x != 0 for x in fr] == [False, True, False, True, False, False, True, False]}
                        good = all(facts.values())
                        why = f"{facts} d0={d0} frames={fr}"
                    return good, ("SELECT UNUSED marks the loaded slots no pattern's kit or SAMP lock uses (5 of 8: a "
                                  "kit's SAMP, another pattern's kit, a lock in another pattern, an FM track's byte "
                                  "ignored); UNLOAD empties exactly those" if good else why)
                later("unused", "SELECT UNUSED (ColdFire)", "SELECT UNUSED (ColdFire)", [us_cmd, sorted(EMU_ENV.items())], us_body)

            # 6l. v0.31: the browser's two stores and the +Drive's library. A library of three
            # samples (two in INCOMING, one in DRUMS) put in its RAM as lib.c reads it at
            # power-on; in the standalone manager UP selects +DRIVE, YES opens its folders
            # (2); YES into the first (2 samples); YES ticks one (1 selected); RIGHT, LOAD TO
            # PROJ (the first action), YES: queued (pending); NO: back to +DRIVE's folders;
            # NO: back to the two stores; NO: closed
            if "smp_fb_store" in lay and "smp_lp_queued" in lay:
                import zlib as _z                # noqa: F401
                LRAM = SMx.MIRROR + 0x100000
                LDATA = 0x700000 + 1 + 256 + 4

                def adl(b, s=1):
                    a_, b_ = s & 0xFFFF, s >> 16
                    for x in b:
                        a_ = (a_ + x) % 65521
                        b_ = (b_ + a_) % 65521
                    return b_ << 16 | a_

                def lent(start, frames, folder, name):
                    e = bytearray(64)
                    struct.pack_into("<III", e, 0, start, frames, 0x3F800000)
                    e[12], e[13] = 1, folder
                    struct.pack_into("<I", e, 20, (frames * 2 + 511) // 512)
                    e[24:24 + len(name)] = name.encode()
                    struct.pack_into("<I", e, 60, adl(bytes(e[:60])) ^ 0x4C494245)
                    return bytes(e)
                idx = lent(LDATA, 1000, 0, "inc one") + lent(LDATA + 4, 1000, 0, "inc two") + lent(LDATA + 8, 500, 2, "drum one")
                fold = b"INCOMING".ljust(32, b"\0") + b"RECORDED".ljust(32, b"\0") + b"DRUMS".ljust(32, b"\0")
                lsteps = [f"poke:{LRAM + 0x200:#x}:{idx.hex()}", f"poke:{LRAM + 0x200 + 2048 * 64:#x}:{fold.hex()}",
                          f"poke:{lay['smp_lib_state']:#x}:00000002", f"call:{lay['smp_lib_refresh']:#x}"]
                fbs, pend = lay["smp_fb_store"], lay["smp_lib_pending"]
                ds = base + lead + lsteps + samp_all(3) + [f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10"] + turn(2) + [
                    "wait:10", "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:8", "png:d0", mem(fbs),
                    "up", "wait:4", "yes", "wait:6", "png:d1", mem(fbs), f"call:{fbc:#x}",
                    "yes", "wait:6", "png:d2", f"call:{fbc:#x}", "yes", "wait:6", "png:d3", f"call:{fbm:#x}",
                    # v0.33: FUNC + YES held on a sample previews it (+DRIVE's: asked of the
                    # loader); v0.637 (the owner's v0.636 ask, the DT2's 9.7.1): let go, it plays
                    # on; the next key that moves or acts (RIGHT here) stops it
                    "press:17", "wait:2", "press:10", "wait:6", mem(lay["smp_pv_state"]),
                    "release:10", "wait:2", "release:17", "wait:4", mem(lay["smp_pv_state"]), f"call:{fbm:#x}",
                    "right", "wait:6", mem(lay["smp_pv_state"]), "png:d4", "yes", "wait:6", mem(lay["smp_lp_queued"]),
                    "no", "wait:6", mem(lay["smp_fb_folder"]), mem(fbs), "no", "wait:6", mem(fbs),
                    "no", "wait:6", mem(lay["smp_fb_open"]),
                    # v0.33: MOVE SELECTED, then MOVE HERE (the DT2's 13.6.5): open again (on
                    # +DRIVE now), INCOMING, tick "inc one", RIGHT, MOVE SELECT (the fourth),
                    # NO up to the folders, DOWN twice to DRUMS, RIGHT, MOVE HERE (the third): DRUMS
                    # then holds two. The previous manager session closed the picker.
                    "spin:3:1", "wait:6",
                    "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:8", "yes", "wait:6", "yes", "wait:6",
                    "yes", "wait:4", "right", "wait:4", "down", "wait:2", "down", "wait:2", "down", "wait:2",
                    # One marked file now has an explicit DESELECT ALL before MOVE SELECTED.
                    *(["down", "wait:2"] if "smp_fb_bank_view" in lay else []), "yes", "wait:4",
                    "no", "wait:6", "down", "wait:4", "down", "wait:4", "right", "wait:4", "png:mv", "down", "wait:2", "down", "wait:2",
                    "yes", "wait:6", "yes", "wait:6", f"call:{fbc:#x}", "png:mv2"]
                djs = work / "drive.json"
                d_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                         "--snapshot", snap, "--steps", ",".join(ds), "--png-dir", work / "drive", "--json", djs]
                # v0.40: folders inside folders (takton: a pack's nested folders flattened into
                # many top-level "TRANCE STARTER PAC"s): a three-level library with look-alike
                # names at different levels and an old import's flat folder, driven through
                # every level (scripts/emu_drive_nest.py: its facts; v0.39's code fails them)
                nest = "smp_fb_titletext" in lay
                njs_ = work / "drive_nest.json"
                dn_cmd = [a.venv, "-u", "scripts/emu_drive_nest.py", "--build", bdir, "--snapshot", snap,
                          "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--json", njs_, "--png-dir", work / "drive_nest"]

                def d_body(tdir):
                    def browser():
                        return run("+drive browser", d_cmd, logs, env=EMU_ENV, trace=tdir)

                    def folders():
                        return run("+drive nested folders", dn_cmd, logs, env=EMU_ENV, trace=tdir)

                    if pair_drive and nest and mem_available_gb() >= 2 * SIDE_MEM_GB:
                        (rc, out), second = drive_runs(browser, folders)
                    else:
                        rc, out = browser()
                        second = None
                    why, good = out[-800:], False
                    if rc == 0 and djs.exists():
                        r = json.loads(djs.read_text())
                        m = r["memory"]
                        d0 = [int(str(c.get("d0")), 0) for c in r.get("direct_calls", [])][2:]   # (the refresh's, the turn's)
                        sh = [pathlib.Path(r["screens"][n]).read_bytes() for n in ("d0", "d1", "d2", "d3", "d4")]
                        S = hex(fbs)
                        facts = {"standalone manager shows the two stores": int(m[S], 16) == 0xFFFFFFFF,
                                 "UP, YES: +DRIVE, its three folders (v0.33: RECORDED shows, named, though empty)":
                                 int(m[f"{S}@1"], 16) == 1 and d0[0:1] == [3],
                                 "YES: INCOMING's two samples": d0[1:2] == [2],
                                 "YES ticks one": d0[2:3] == [1],
                                 "v0.33: FUNC + YES held previews it; v0.637: let go, it plays on; "
                                 "the next key (RIGHT) stops it":
                                 int(m[hex(lay["smp_pv_state"])], 16) in (1, 2, 3)
                                 and int(m[f"{hex(lay['smp_pv_state'])}@3"], 16) in (1, 2, 3)
                                 and int(m[f"{hex(lay['smp_pv_state'])}@4"], 16) == 0,
                                 "the preview ticks nothing (still one)": d0[3:4] == [1],
                                 "v0.33: MOVE SELECTED, MOVE HERE: DRUMS holds two": d0[4:5] == [2],
                                 "LOAD TO PROJ queues it": int(m[hex(lay["smp_lp_queued"])], 16) == 1,
                                 "NO: +DRIVE's folders": int(m[hex(lay["smp_fb_folder"])], 16) == 0xFFFFFFFF
                                 and int(m[f"{S}@7"], 16) == 1,
                                 "NO: the two stores": int(m[f"{S}@8"], 16) == 0xFFFFFFFF,
                                 "NO: closed": int(m[hex(lay["smp_fb_open"])], 16) == 0,
                                 "each step drawn": len(set(sh)) == 5}
                        good = all(facts.values())
                        why = f"{facts} d0={d0} mem={m}"
                    if good and nest:
                        rc, out = second if second is not None else folders()
                        r = json.loads(njs_.read_text()) if njs_.exists() else {}
                        good = rc == 0 and bool(r.get("ok")) and len(r.get("facts", {})) >= 24
                        why = (json.dumps({k: v for k, v in r.get("facts", {}).items() if not v})[:900]
                               + " " + json.dumps(r.get("seen", {}))[:600]) if r else out[-800:]
                    return good, ("the two stores, +DRIVE's folders and samples, a tick, LOAD TO PROJECT "
                                  "queued, NO back up a level each time and closed at the top"
                                  + ("; v0.40: folders inside folders, three levels (look-alike names, an old "
                                     "flat folder): each level's folders then samples, the path in the title, "
                                     "preview, LOAD TO PROJECT, NO up onto the folder left, MOVE, a folder's "
                                     "FUNC + YES all it holds, SELECT ALL a list's own, CREATE FOLDER inside, "
                                     "DELETE of a folder with folders inside, the rest untouched" if nest else "")
                                  if good else why)
                later("drive", "+DRIVE browser (ColdFire)", "+DRIVE browser (ColdFire)",
                      [d_cmd] + ([dn_cmd] if nest else []) + [sorted(EMU_ENV.items())], d_body)

                # 6l1b. v0.637 (the owner's v0.636 ask: "it only loads 16 at a time. I need it to load
                # all of the samples at a time"; link.c LPQ): LOAD TO PROJECT's queue takes a whole
                # selection. The same library; 40 entries asked at once (smp_lib_load, as the
                # browser's LOAD TO PROJ asks one a marked sample): every one taken (0), 40 queued,
                # 40 pending at once; then one more than the queue holds is refused (-1), not lost
                LPQN = 40
                lq = base + lead + lsteps + ["wait:4"] + [f"call:{lay['smp_lib_load']:#x}:{k % 3}" for k in range(LPQN)] + [
                    mem(lay["smp_lp_queued"]), f"call:{lay['smp_lib_pending']:#x}", "wait:2"]
                lqjs = work / "lpq.json"
                lq_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", ",".join(lq), "--png-dir", work / "lpq", "--json", lqjs]

                def lq_body(tdir):
                    rc, out = run("+drive load queue", lq_cmd, logs, env=EMU_ENV, trace=tdir)
                    if rc != 0 or not lqjs.exists():
                        return False, out[-800:]
                    r = json.loads(lqjs.read_text())
                    d0 = [int(str(c.get("d0")), 0) & 0xFFFFFFFF for c in r.get("direct_calls", [])]
                    asks = d0[-(LPQN + 1):-1]
                    pend = d0[-1] if d0 else None
                    q = int(r["memory"][hex(lay["smp_lp_queued"])], 16)
                    facts = {f"all {LPQN} asks taken": len(asks) == LPQN and all(x == 0 for x in asks),
                             f"{LPQN} queued": q == LPQN, f"at least {LPQN - 1} pending at once (v0.635: 16)": pend is not None
                             and LPQN - 1 <= pend <= LPQN}
                    good = all(facts.values())
                    return good, (f"LOAD TO PROJECT: {LPQN} asked at once, all queued (the queue holds 256; "
                                  "v0.635 refused a 17th)" if good else f"{facts} d0 {d0[-45:]} queued {q}")
                later("lpq", "LOAD TO PROJECT takes a whole selection (ColdFire)",
                      "LOAD TO PROJECT takes a whole selection (ColdFire)", [lq_cmd, sorted(EMU_ENV.items())], lq_body)

                # 6l2. v0.39 (the owner, v0.38): +DRIVE's keys as Elektron's lists, and long names
                # as the DT2's. A folder of 17: "SHORT ONE.WAV", then 16 hi-hats whose names are
                # one but for their last two characters (his "AT HIHAT": six rows of "AT BIRDHOUSE
                # HI-HA"). Held DOWN steps on by itself, in the list and in the action menu;
                # FUNC + DOWN a page; a knob turned pushed in a page a detent, unpushed one; D
                # pushed leaves +DRIVE up (stock took it); NO still goes up. An unselected long
                # name is head...tail; the selected one scrolls from its start to its end; moved
                # off, it is head...tail again and the new one starts from its start
                if "smp_fb_rowtext" in lay and "smp_mq_off" in lay:
                    hh = [f"AT BIRDHOUSE HI-HAT CLOSED VEL {k:02d}" for k in range(16)]
                    # v0.41: a user's v0.38 INCOMING folder (his video: hands off, the cursor going
                    # between the top two rows by itself)
                    pab = ["LC_FTR_100_FX_IMPACT_01.WAV", "LC_FTR_100_FX_RISE_01.WAV", "LC_FTR_BASS_A#_02.WAV",
                           "LC_FTR_BASS_G.WAV", "LC_FTR_PERC_01.WAV", "LC_FTR_PERC_07_01.WAV"]
                    nidx = lent(LDATA, 1000, 2, "SHORT ONE.WAV") + b"".join(
                        lent(LDATA + 4 + 4 * k, 1000 + k, 2, nm) for k, nm in enumerate(hh)) + b"".join(
                        lent(LDATA + 4 + 64 + 4 * k, 1000 + k, 0, nm) for k, nm in enumerate(pab))
                    nfold = b"INCOMING".ljust(32, b"\0") + b"RECORDED".ljust(32, b"\0") + b"AT HIHAT".ljust(32, b"\0")
                    TICK = 0x4058E8D4
                    rt, mq, cur, mcur = lay["smp_fb_rowtext"], lay["smp_mq_off"], lay["smp_fb_cur"], lay["smp_fb_mcur"]
                    snap_ = [mem(rt, 144), mem(mq), mem(cur), mem(TICK)]
                    ns = base + lead + [f"poke:{LRAM + 0x200:#x}:{nidx.hex()}", f"poke:{LRAM + 0x200 + 2048 * 64:#x}:{nfold.hex()}",
                                        f"poke:{lay['smp_lib_state']:#x}:00000002", f"call:{lay['smp_lib_refresh']:#x}"]
                    ns += samp_all(3) + [f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:10"] + turn(2) + [
                        "wait:10", "press:17", "wait:2", "yes", "wait:2", "release:17", "wait:8", "up", "wait:4", "yes", "wait:6",
                        f"poke:{lay['smp_fb_folder']:#x}:00000002", f"poke:{cur:#x}:00000000",
                        f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:6", "png:n0"] + snap_      # 0: the folder
                    # (the emulator's clock, the 1.5 kHz ticks at 0x4058e8d4, does not run: it is set
                    # as time would move it: the repeat's 0.4 s then 0.08 s steps, the marquee's 1 s
                    # rest and 0.2 s a character)
                    def clock(t):
                        return [f"poke:{TICK:#x}:{t:08x}", "wait:2"]
                    ns += clock(100) + ["press:14", "wait:2"] + clock(700) + clock(850) + clock(1000) + snap_   # 1: held DOWN
                    ns += ["release:14", "wait:2"] + clock(1300) + snap_ + clock(1600) + snap_                  # 2, 3: let go
                    # 4-19: the marquee of the row it stopped on (selected at tick 1000)
                    MQT = (1100, 1900, 2600, 2900, 3200, 4100, 5000, 6200, 7400, 7700, 8200, 8700, 8850, 9000, 9500, 10900)
                    for t in MQT:
                        ns += clock(t) + snap_
                    ns += ["down", "wait:3"] + snap_                                                               # 20: moved off
                    ns += ["press:17", "wait:2", "down", "wait:2", "release:17", "wait:3"] + snap_                  # 21: FUNC + DOWN
                    ns += [f"poke:{cur:#x}:00000000", "wait:3", "turn:3:1", "wait:3"] + snap_                     # 22: pushed, two detents
                    ns += ["press:44", "wait:3", "release:44", "wait:4", mem(lay["smp_fb_open"]), mem(lay["smp_fb_store"]),
                           mem(lay["smp_fb_folder"]), "png:n1"]
                    ns += ["right", "wait:4"] + clock(20000) + ["press:14", "wait:2"] + clock(20700) + clock(20850) + clock(21000) + [
                           "release:14", "wait:3", mem(mcur), mem(lay["smp_fb_menu"]),
                           "png:n2", "no", "wait:4", "no", "wait:4", mem(lay["smp_fb_folder"]), mem(lay["smp_fb_open"])]
                    # v0.41: in INCOMING with the cursor on its first row, encoder A jittering (+1, -1,
                    # ... with no key, as a worn encoder resting between detents reports): the cursor
                    # moves once at most and stays; then turned by hand, three detents on and three
                    # back: a row a detent, the turn back losing one
                    jit0 = sum(1 for x in ns if x == mem(cur))
                    jrt = sum(1 for x in ns if x == mem(rt, 144))
                    ns += [f"poke:{lay['smp_fb_folder']:#x}:00000000", f"poke:{cur:#x}:00000000",
                           f"poke:{lay['smp_overlay_dirty']:#x}:00000001", "wait:6", mem(rt, 144), mem(cur), "png:n3"]
                    for _ in range(6):
                        ns += ["spin:0:1", mem(cur), "spin:0:-1", mem(cur)]
                    ns += ["png:n4"]
                    ns += ["spin:5:1", mem(cur), "spin:5:1", mem(cur), "spin:5:1", mem(cur),
                           "spin:5:-1", mem(cur), "spin:5:-1", mem(cur), "spin:5:-1", mem(cur)]
                    njs = work / "drivenav.json"
                    n_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                             "--snapshot", snap, "--steps", ",".join(ns), "--verify-panel-detents",
                             "--png-dir", work / "drivenav", "--json", njs]

                    def n_body(tdir):
                        rc, out = run("+drive keys, names", n_cmd, logs, env=EMU_ENV, trace=tdir)
                        why, good = out[-800:], False
                        if rc == 0 and njs.exists():
                            m = json.loads(njs.read_text())["memory"]

                            def at(va, i):          # the I-th read of VA
                                ks = [k for k in m if k == hex(va) or k.startswith(hex(va) + "@")]
                                return m[ks[i]] if i < len(ks) else None

                            def i32(va, i):
                                v = at(va, i)
                                return None if v is None else int.from_bytes(bytes.fromhex(v), "big", signed=True)

                            def rows(i):
                                v = at(rt, i)
                                b = bytes.fromhex(v) if v else bytes(144)
                                return [b[24 * r:24 * r + 24].split(b"\0")[0].decode("ascii", "replace") for r in range(6)]
                            ticks = [i32(TICK, i) for i in range(23)]
                            curs = [i32(cur, i) for i in range(23)]
                            offs = [i32(mq, i) for i in range(23)]
                            r0 = rows(0)

                            W = 21                         # (smp_page.c's FB_W)

                            def ht(nm):                    # head...tail: ten, "...", eight
                                return nm[:10] + "..." + nm[-8:]
                            sel = curs[3]                  # the hi-hat held DOWN stopped on: hh[sel - 1]
                            mq_rows = [rows(i) for i in range(3, 20)]          # (0: let go; 1..16: the marquee)
                            name = hh[sel - 1] if sel and 1 <= sel <= 16 else ""
                            seen = {r for rs in mq_rows for r in rs}
                            top = max(0, sel + 1 - 7) if sel else 0  # seven-row directory, moved down from row zero
                            after = rows(20)
                            ntop = max(top, curs[20] + 1 - 7) if curs[20] is not None else 0
                            end = len(name) - W
                            # (selected at tick 1000: a second's rest (1500 ticks), a character each 300 to
                            # its end, a second's rest, then from the start again)

                            def mq_want(t):
                                u = (t - 1000) % (3000 + 300 * end)
                                return 0 if u < 1500 else min(end, (u - 1500) // 300)
                            want = [mq_want(t) for t in MQT]
                            facts = {
                                "a short name whole, its .WAV dropped": r0[0] == "SHORT ONE",
                                "an unselected long name head...tail (\"AT BIRDHOU...D VEL 00\")": r0[1] == ht(hh[0]) and r0[2] == ht(hh[1]),
                                "held DOWN steps on by itself (a press and three repeats)": curs[1] == 4,
                                "let go, it stops": curs[2] == curs[3] == curs[1],
                                "the selected long name starts from its start": bool(name) and mq_rows[1][sel - top] == name[:W],
                                "it scrolls on to its end, a character each 0.2 s, and starts again": offs[4:20] == want
                                and end == 12 and max(want) == end and want[-1] > 0 and 0 in want[want.index(end):]
                                and any(r == name[-W:] for r in mq_rows[1 + want.index(end)]),
                                "only the selected row scrolls": all(r == ht(hh[top + j - 1]) for rs in mq_rows
                                                                     for j, r in enumerate(rs) if top + j != sel and top + j >= 1)
                                and all(rs[sel - top] == name[o:o + W] for rs, o in zip(mq_rows[1:], want)),
                                "DOWN: the next": curs[20] == sel + 1,
                                "moved off: head...tail again": after[sel - ntop] == ht(hh[sel - 1]),
                                "the new one from its start": after[curs[20] - ntop] == hh[curs[20] - 1][:W] and offs[20] == 0,
                                "FUNC + DOWN: a seven-row page": curs[21] == min(curs[20] + 7, 16),
                                "a knob pushed in: a seven-row page a detent (two)": curs[22] == 14,
                                "D pushed: +DRIVE still up, in its folder": int(m[hex(lay["smp_fb_open"])], 16) == 1
                                and int(m[hex(lay["smp_fb_store"])], 16) == 1 and int(m[hex(lay["smp_fb_folder"])], 16) == 2,
                                "held DOWN in the action menu steps on": i32(mcur, 0) == 4 and int(at(lay["smp_fb_menu"], 0), 16) == 1,
                                "NO: out of the menu, then up a level": i32(lay["smp_fb_folder"], 1) == -1 and i32(lay["smp_fb_open"], 1) == 1}
                            jc = [i32(cur, jit0 + k) for k in range(1 + 12 + 6)]
                            jr = rows(jrt)
                            jit = jc[1:13]
                            facts.update({
                                "INCOMING: the user's six LC_FTR_ samples, the cursor on the first":
                                    jc[0] == 0 and jr[0].startswith("LC_FTR_100") and jr[1].startswith("LC_FTR_100"),
                                "an encoder jittering +1/-1, no key: the cursor moves once at most, then stays (v0.41)":
                                    None not in jit and max(jit) <= 1 and len(set(jit[1:])) == 1,
                                "turned by hand: a row a detent; turned back, the first detent back lost (v0.41)":
                                    None not in jc[13:] and jc[13:16] == [jit[-1] + 1, jit[-1] + 2, jit[-1] + 3]
                                    and jc[16:19] == [jit[-1] + 3, jit[-1] + 2, jit[-1] + 1]})
                            good = all(bool(v) for v in facts.values())
                            why = f"{ {k: v for k, v in facts.items() if not v} } cur={curs} jitter={jc} jrows={jr} off={offs} ticks={ticks} rows0={r0} rows3={rows(3)} rows20={after}"
                        return good, ("held arrows repeat in the list and the action menu, FUNC + DOWN a page, a pushed "
                                      "knob a page a detent, D pushed keeps +DRIVE, NO goes up; long names head...tail, "
                                      "the selected one scrolls to its end and back, moved off it is head...tail again; an encoder jittering +1/-1 moves the cursor once at most (v0.41)"
                                      if good else why[:1500])
                    later("drivenav", "+DRIVE keys and long names (ColdFire)", "+DRIVE keys and long names (ColdFire)",
                          [n_cmd, sorted(EMU_ENV.items())], n_body)

        # 6h. v0.28: the Monomachine machines' pages drawn as the Monomachine's (each machine its
        # own screen, none the stock grid), and their choices' detents (WPRS, two choices: four
        # detents a choice, through smp_quant as the stock setter calls it)
        from dnfw.mnm import machines as _MMq       # quasmod 1.0: none of these without Monomachine machines
        if "smp_quant" in lay and _MMq.MACHINES:
            from dnfw.mnm import machines as MMx    # noqa: PLC0415
            from dnfw.perc import machines as PMx   # noqa: PLC0415
            kit = 0x4210C08C
            snd0 = kit + 52
            st = ["wait:2", "png:stock"]
            for ty in MMx.TYPES:
                st += [f"poke:{snd0 + 0xDE:#x}:{ty:02x}", "wait:20", f"png:m{ty}"]
            wslot = PMx.PARAMS[2][1]             # SID's PWRS: the third place (ep/va: DPRO-WAVE is out)
            st += [f"poke:{snd0 + 0xDE:#x}:{MMx.TYPES[0]:02x}",
                   f"poke:{snd0 + 0x14 + 2 * wslot:#x}:0000", "wait:4"]
            st += [f"call:{lay['smp_quant']:#x}:sound0:{wslot}:0x100"] * 4
            # v0.60 (zuzsw, Thos Grol on v0.59): the page each Monomachine type gets from the
            # stock page(type, 0) (0x400c24ee, wr_page): its own descriptor, mnm_descriptors + 44 k.
            # v0.59's arithmetic gave FM+ STAT PAR's, PAR DYN's and DYN one past the table (the
            # sample machines' first: its knobs on ONESHOT's records, named "unused")
            from dnfw.waverider import pages as WPx    # noqa: PLC0415
            mdesc = lay["descriptors"] + 44 * len(WPx.PAGES)
            for ty in MMx.TYPES:
                st += [f"poke:{snd0 + 0xDE:#x}:{ty:02x}", "wait:4", f"call:0x400c24ee:{ty}:0"]
            js = work / "mnmpages.json"
            mp_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", ",".join(st), "--png-dir", work / "mnmpages", "--json", js]

            def mp_body(tdir):
                rc, out = run("mnm pages", mp_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and js.exists():
                    r = json.loads(js.read_text())
                    shots = {n: pathlib.Path(r["screens"][n]).read_bytes() for n in r["screens"]}
                    pages = [shots[f"m{ty}"] for ty in MMx.TYPES]
                    d0 = [c["d0"] for c in r["direct_calls"]]
                    top = PMx.PARAMS[2][3]
                    on = (95 * 2 * top + 127) // 254 << 8
                    facts = {"each machine its own page, none the stock grid":
                             len(set(pages)) == len(pages) and shots["stock"] not in pages,
                             "PWRS: three detents keep OFF, the fourth gives ON": d0[:4] == [0, 0, 0, on],
                             "each Monomachine type its own page record (FM+ included, v0.60)":
                             d0[4:] == [mdesc + 44 * k for k in range(len(MMx.TYPES))]}
                    good = all(facts.values())
                    why = str(facts) + f" d0 {d0}"
                return good, ("the Monomachine pages drawn, each its own; a two-choice control "
                              "four detents a choice; each type's page record its own (v0.60)" if good else why)
            later("mnmpages", "Monomachine pages and detents (ColdFire)", "Monomachine pages and detents (ColdFire)", [mp_cmd, sorted(EMU_ENV.items())], mp_body)

            # 6h2. v0.53 (owner: PLAY's four choices took too much turning): PLAY two detents a
            # choice, through smp_quant as the stock setter calls it (sound, slot 41, the value, its
            # record 254): an ONESHOT sound on FWD, one detent keeps FWD, the second gives FFWD loop
            # (32); MODE, a four-choice control too, keeps four (two detents: nothing)
            from dnfw.sampler import machines as SMq    # noqa: PLC0415
            pslot = SMq.RECORDS[SMq.PLAY_REC][0]
            mrec = SMq.MODE_REC
            mslot = SMq.RECORDS[mrec][0]
            pst = ["wait:2", f"poke:{snd0 + 0xDE:#x}:{SMq.TYPE_OF['ONESHOT']:02x}",
                   f"poke:{snd0 + 0x14 + 2 * pslot:#x}:0000", "wait:4"]
            pst += [f"call:{lay['smp_quant']:#x}:sound0:{pslot}:0x100:{SMq.PLAY_REC}"] * 2
            pst += [f"poke:{snd0 + 0xDE:#x}:{SMq.TYPE_OF['WERP']:02x}",
                    f"poke:{snd0 + 0x14 + 2 * mslot:#x}:0000", "wait:4"]
            pst += [f"call:{lay['smp_quant']:#x}:sound0:{mslot}:0x100:{mrec}"] * 2
            pjs = work / "playdet.json"
            pd_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", ",".join(pst), "--png-dir", work / "playdet", "--json", pjs]

            def pd_body(tdir):
                rc, out = run("play detents", pd_cmd, logs, env=EMU_ENV, trace=tdir)
                if rc != 0 or not pjs.exists():
                    return False, out[-800:]
                d0 = [c["d0"] for c in json.loads(pjs.read_text())["direct_calls"]]
                good = d0 == [0, 32 << 8, 0, 0]
                return good, ("After panel scaling, one input count keeps FWD, two select FWD loop, and MODE keeps four counts per choice"
                              if good else f"d0 {d0}, want [0, {32 << 8}, 0, 0]")
            later("playdet", "PLAY choice quantization after panel input scaling (ColdFire)", "PLAY choice quantization after panel input scaling (ColdFire)",
                  [pd_cmd, sorted(EMU_ENV.items())], pd_body)

            # 6h3. stereo, stage 1 (docs/stereo-assessment.md, "The build, in order"): format 2,
            # int16 L R a frame. A directory of three slots: 0 stereo (format 2), 1 mono (format 1),
            # 2 empty. smp_slot_fmt reads 2, 1, 0 (the browser's ST); TRIM keeps frames [100, 4000)
            # of each: the stereo entry moves 400 bytes (4 a frame), the mono one 200 as before;
            # frames 3900 both. (A build without stereo moves both 200: its negative control.)
            if "smp_slot_fmt" in lay and "smp_trim" in lay:
                from dnfw.sampler import machines as SMs    # noqa: PLC0415
                Ms = SMs.MIRROR
                ds = bytearray(0x10)
                struct.pack_into("<II", ds, 0, SMs.POOL_MAGIC, 3)
                a0, a1 = 0x84001000, 0x84005000
                ent = struct.pack("<IIfI", a0, 4096, 1.0, SMs.FMT_I16S) + struct.pack("<IIfI", a1, 4096, 1.0, SMs.FMT_I16)
                sst = ["wait:2", f"poke:{Ms:#x}:{ds[:8].hex()}{ent.hex()}" + "00" * 16,
                       f"poke:{lay['smp_dir_ok']:#x}:00000001", "wait:2"]
                sst += [f"call:{lay['smp_slot_fmt']:#x}:{k}" for k in (0, 1, 2)]
                sst += [f"call:{lay['smp_trim']:#x}:{k}:100:4000" for k in (0, 1)]
                sst += [f"mem:{Ms + 8:#x}:32"]
                sjs = work / "stfmt.json"
                sf_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                          "--snapshot", snap, "--steps", ",".join(sst), "--png-dir", work / "stfmt", "--json", sjs]

                def sf_body(tdir):
                    rc, out = run("stereo format", sf_cmd, logs, env=EMU_ENV, trace=tdir)
                    if rc != 0 or not sjs.exists():
                        return False, out[-800:]
                    res = json.loads(sjs.read_text())
                    d0 = [c["d0"] for c in res["direct_calls"]]
                    e = bytes.fromhex(res["memory"][f"{Ms + 8:#x}"])
                    (b0, f0), (b1, f1) = struct.unpack_from("<II", e, 0), struct.unpack_from("<II", e, 16)
                    facts = {"formats 2, 1, 0": d0[:3] == [2, 1, 0], "both trims taken": d0[3:] == [0, 0],
                             "stereo moves 4 a frame": (b0, f0) == (a0 + 400, 3900),
                             "mono moves 2 a frame": (b1, f1) == (a1 + 200, 3900)}
                    good = all(facts.values())
                    return good, ("format 2 read as stereo; TRIM moves a stereo slot 4 bytes a frame, a mono one 2"
                                  if good else f"{facts} d0 {d0} entries {b0:#x}/{f0} {b1:#x}/{f1}")
                later("stfmt", "stereo format 2 (ColdFire)", "stereo format 2 (ColdFire)",
                      [sf_cmd, sorted(EMU_ENV.items())], sf_body)

        # 6j. v0.30: a stock question's keys are stock's (a user's report: on a sample track, the
        # OS update's "UPGRADE OS NOW?" answered by our page; v0.29's save question), and a YES
        # with another key held (TRIG + YES) is stock's. On a GRID track's page: TRIG 1 held,
        # YES: no menu. FUNC + SETTINGS's SAVE ALL question (d0 forced at 0x4005f5c6: the
        # emulator's project was never saved, so stock offers the slot list instead) is seen
        # up (smp_question_up 1); its YES is the question's (it closes, no menu); back on the
        # page, YES opens the menu, NO closes it
        if "smp_question_up" in lay:
            kit = 0x4210C08C
            Q, H, S = lay["smp_question_up"], lay["smp_held_lo"], lay["slc_state"]
            qs = (f"wait:3,poke:{kit + 52 + 0xDE:#x}:0c,wait:4,tap:2,wait:6,call:{Q:#x},press:25,wait:2,yes,"
                  f"wait:4,mem:{H:#x}:4,release:25,wait:6,mem:{S:#x}:4,mem:{H:#x}:4,press:17,wait:2,tap:8,"
                  f"wait:2,release:17,wait:20,png:q,call:{Q:#x},yes,wait:30,mem:{S:#x}:4,call:{Q:#x},tap:2,"
                  f"wait:6,yes,wait:6,png:m,mem:{S:#x}:4,no,wait:6,mem:{S:#x}:4,"
                  # v0.41 (the owner, v0.40: "YES opens the slice menu, sometimes" while saving):
                  # FUNC + SETTINGS, YES, and a YES while SAVING is drawn (its view 0x40206e94 at
                  # the list's end), then one on the message after it (0x40206ddc): both stock's,
                  # no menu; smp_question_up sees both up; the message's YES takes it down
                  f"press:17,wait:2,tap:8,wait:2,release:17,wait:20,yes,wait:3,png:s,call:{Q:#x},yes,wait:3,"
                  f"mem:{S:#x}:4,wait:15,png:e,call:{Q:#x},yes,wait:6,mem:{S:#x}:4,call:{Q:#x}")
            qjs = work / "question.json"
            q_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--set-d0-at", "0x4005f5c6:0", "--steps", qs,
                     "--png-dir", work / "question", "--json", qjs]

            def q_body(tdir):
                rc, out = run("stock question", q_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and qjs.exists():
                    r = json.loads(qjs.read_text())
                    m = r["memory"]
                    d0 = [c["d0"] for c in r["direct_calls"]]
                    shots = {n: pathlib.Path(r["screens"][n]).read_bytes() for n in ("q", "m")}
                    d0 = d0 + [None] * (6 - len(d0))
                    facts = {"TRIG 1 held: seen held": m[hex(H)] == "02000000",
                             "TRIG 1 + YES: stock's, no menu": int(m[hex(S)], 16) == 0,
                             "let go: nothing held": m[f"{hex(H)}@2"] == "00000000",
                             # v0.41: after the question's YES the save's message is up (ERROR here:
                             # the emulator has no card), and it is a stock popup too, so the
                             # third probe reads 1 (0 on v0.30..v0.40, which saw only the question)
                             "the question seen up; then the save's message": d0[:3] == [0, 1, 1],
                             "its YES the question's: no menu": int(m[f"{hex(S)}@3"], 16) == 0,
                             "then YES on the page opens the menu, NO closes it":
                             int(m[f"{hex(S)}@4"], 16) != 0 and int(m[f"{hex(S)}@5"], 16) == 0,
                             "the question drawn": shots["q"] != shots["m"],
                             # v0.41
                             "SAVING seen up: YES on it is stock's, no menu": d0[3] == 1 and int(m[f"{hex(S)}@6"], 16) == 0,
                             "the message after it seen up: its YES takes it down, no menu":
                             d0[4] == 1 and d0[5] == 0 and int(m[f"{hex(S)}@7"], 16) == 0}
                    good = all(facts.values())
                    why = f"{facts} d0={d0} mem={m}"
                return good, ("a stock question's YES is the question's; TRIG + YES is stock's; the page's "
                              "own YES still opens its menu; SAVING's and its message's keys are stock's" if good else why)
            later("question", "stock questions and held keys (ColdFire)", "stock questions and held keys (ColdFire)", [q_cmd, sorted(EMU_ENV.items())], q_body)

        # 6k. v0.30: MACHINE SEL from one sample machine to another keeps SAMP (owner: the stock
        # commit resets the sound to the new machine's defaults, SAMP to OFF). Track 1 on
        # ONESHOT with SAMP 5; MACHINE SEL, DOWN, YES: the next sample machine, SAMP still 5
        if "smp_machine_commit" in lay:
            kit = 0x4210C08C
            sa, ty = kit + 52 + 20 + 2 * 43, kit + 52 + 0xDE
            ks = (f"wait:3,poke:{ty:#x}:08,poke:{sa:#x}:0500,wait:4,tap:2,wait:6,func-src,wait:20,down,wait:4,"
                  f"yes,wait:20,types,mem:{sa:#x}:2")
            kjs = work / "keepsamp.json"
            k_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--steps", ks, "--png-dir", work / "keepsamp", "--json", kjs]

            def k_body(tdir):
                rc, out = run("keep SAMP", k_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and kjs.exists():
                    r = json.loads(kjs.read_text())
                    m = r["memory"]
                    types = m.get("types@0") or [None]
                    facts = {"the next sample machine chosen": types[0] == 9,
                             "SAMP kept": m.get(hex(sa)) == "0500"}
                    good = all(facts.values())
                    why = f"{facts} types={types} mem={m}"
                return good, ("MACHINE SEL from ONESHOT to the next sample machine keeps SAMP" if good else why)
            later("keepsamp", "SAMP kept across sample machines (ColdFire)", "SAMP kept across sample machines (ColdFire)", [k_cmd, sorted(EMU_ENV.items())], k_body)

        # 6m. v0.32: FUNC + turn on our machines' controls (a tester's list; the owner: a control
        # that jumps with FUNC goes on jumping to its next value, one that does not stays put).
        # Stock's jump kept where it is right (PERC's first control, by octaves); a control of
        # choices steps one choice a click the way the knob turned; any other control of ours
        # stays where it was; nothing changes without FUNC, with a stale knob, or on a stock
        # machine. (The emulator's encoders do not move a stock page's value: the setter's own
        # call of smp_quant is made, the knob's last turn poked and its time copied from the UI
        # clock by the stock memcpy.)
        if "smp_knob_at" in lay:
            from dnfw.mnm import machines as MMf      # noqa: PLC0415
            from dnfw.perc import machines as PMf     # noqa: PLC0415
            from dnfw.sampler import machines as SMf  # noqa: PLC0415
            kit = 0x4210C08C
            snd0 = kit + 52
            clock, memcpy = 0x4058E8D4, 0x40134490
            ptch, other = PMf.PARAMS[0][1], PMf.PARAMS[2][1]
            wprs, wlo, wtop = PMf.PARAMS[2][1], PMf.PARAMS[2][2], PMf.PARAMS[2][3]   # ep/va: SID's PWRS (DPRO-WAVE is out)
            w_on = wlo + (95 * 2 * wtop + 127) // 254
            w_off = wlo + (31 * 2 * wtop + 127) // 254
            dwave = dict(zip(MMf.NAMES, MMf.TYPES)).get("DPRO-WAVE")   # quasmod 1.0: None (its cases left out)
            q = next(r for r in SMf.QUANT if r[1] == SMf.PLAY_REC and "ONESHOT" in r[0])
            play = SMf.RECORDS[SMf.PLAY_REC][0]
            p_from, p_to = q[3][0], q[3][1]

            rid = {sl: r for r, sl, _lo, _t in PMf.PARAMS}
            rid[play] = SMf.PLAY_REC
            lfo_rec, lfo_slot = 94, 60                # v0.33: an LFO record (stock's, LFO3's first)
            from dnfw.va import machines as FSf       # noqa: PLC0415  (ep/va: the VA synth, type 18)
            frid = {sl: r for r, sl, _lo, _t in FSf.SLOTS.values()}

            def fcase(ty, slot, old, held, knob, fresh, value, filt=0, a_old=None):
                s = [f"poke:{snd0 + 0xDE:#x}:{ty:02x}", f"poke:{snd0 + 0xDF:#x}:{filt & 0xFF:02x}",
                     f"poke:{snd0 + 20 + 2 * slot:#x}:{old:04x}"]
                if a_old is not None:                # v0.640: A's value first (FUNC + A moves it)
                    s += [f"poke:{snd0 + 20 + 2 * rec_slot(45):#x}:{a_old:04x}"]
                s += [
                     f"poke:{lay['smp_func_held']:#x}:{held:08x}",
                     f"poke:{lay['smp_knob_d']:#x}:{knob & 0xFFFFFFFF:08x}"]
                s += [f"call:{memcpy:#x}:{lay['smp_knob_at']:#x}:{clock:#x}:4"] if fresh else \
                     [f"poke:{lay['smp_knob_at']:#x}:80000000"]   # (half the clock away: stale)
                r = lfo_rec if slot == lfo_slot else frid[slot] if ty == FSf.TYPE else rid[slot]       # (the setter passes the record: v0.33 reads it)
                s += [f"call:{lay['smp_quant']:#x}:sound0:{slot}:{value:#x}:{r}"]
                if a_old is not None:                # A, read back (0x40116018 returns the long at its arg + 12)
                    a_at = snd0 + 20 + 2 * rec_slot(45)
                    s += [f"call:0x40116018:{(a_at & ~3) - 12:#x}"]
                return s
            # v0.640 (owner, 2026-11-24: FUNC + turn "should snap to 25, 50, 75, 100"): what stayed put goes to
            # the next quarter of its record's range (fmt.c quarter), and on an effect's FLTR pages every
            # control does; FUNC + A there (stock: the envelope's delay, record 44) turns A (45) instead
            def rec_range(rid_):
                o = 0x401F7F94 + 60 * rid_ - 0x40000400
                return struct.unpack(">ii", stock3[o + 8:o + 16])

            def quarter(v, rid_, d):
                lo, hi = (x >> 8 for x in rec_range(rid_))
                if hi - lo <= 8:
                    return max(lo, min(hi, (v >> 8) + d)) << 8
                to = (hi if d > 0 else lo) << 8
                for k in range(5):
                    m_ = (lo + ((hi - lo) * k + 2) // 4) << 8
                    if d > 0 and m_ > v:
                        to = m_
                        break
                    if d < 0 and m_ < v:
                        to = m_
                return to

            def rec_slot(rid_):
                o = 0x401F7F94 + 60 * rid_ - 0x40000400
                return struct.unpack(">i", stock3[o + 4:o + 8])[0]

            # v0.642 (owner, 2026-11-25: FUNC + turn "should snap in relation to the length of the encoder"):
            # fmt.c travel: the knob keeps its own travel (RAW = the turn's start + every detent), the value the
            # last quarter RAW has reached the way it turns; a quarter of the knob's travel to the next quarter
            def per(rid_):
                lo, hi = (x >> 8 for x in rec_range(rid_))
                return max(1, (hi - lo + 2) // 4)

            def travel(c, acc, rid_):
                lo, hi = (x >> 8 for x in rec_range(rid_))
                raw = max(lo, min(hi, c + acc))
                pts = [lo + ((hi - lo) * k + 2) // 4 for k in range(5)]
                if acc > 0:
                    up = [m for m in pts if c < m <= raw]
                    return (max(up) if up else c) << 8
                down = [m for m in pts if raw <= m < c]
                return (min(down) if down else c) << 8
            from dnfw.mfx2 import program as P2f       # noqa: PLC0415
            for r_ in (44, 45, 46):
                rid[rec_slot(r_)] = r_
            q_o = per(rid[other])
            cases = [("PERC's first control: stock's octave jump kept", (5, ptch, 0x4000, 1, 1, True, 0x4C00), 0x4C00),
                     ("v0.642: PERC, another control: one detent right is not a quarter of the knob's travel: as it is",
                      (5, other, 0x2000, 1, 1, True, 0x7F00), travel(0x20, 1, rid[other])),
                     ("v0.642: ... a quarter of the knob's travel more, the same turn: the next quarter of its range",
                      (5, other, 0x2000, 1, q_o, True, 0x7F00), travel(0x20, 1 + q_o, rid[other])),
                     ("v0.642: PERC, another control: turned back left a quarter's travel: the quarter below",
                      (5, other, 0x2000, 1, -q_o, True, 0x0000), travel(0x20, -q_o, rid[other])),
                     ("v0.642: CHORUS on a stock machine's track, DEP (record 46), a quarter's travel: the next quarter",
                      (1, rec_slot(46), 0x2000, 1, per(46), True, 0x2100, P2f.CHORUS), travel(0x20, per(46), 46)),
                     ("v0.640: CHORUS, FUNC + A (stock: the envelope's delay, record 44): the delay stays",
                      (1, rec_slot(44), 0x1000, 1, per(45), True, 0x7F00, P2f.CHORUS, 0x1000), 0x1000),
                     ("SID's PWRS, right: the next choice in one click", (dwave, wprs, w_off << 8, 1, 1, True, 0x0000), w_on << 8),
                     ("SID's PWRS, left: back in one click", (dwave, wprs, w_on << 8, 1, -1, True, 0x7F00), w_off << 8),
                     ("ONESHOT's PLAY, right: the next mode in one click", (8, play, p_from << 8, 1, 1, True, 0x0000), p_to << 8),
                     ("no FUNC: as it is", (5, other, 0x2000, 0, 1, True, 0x2100), 0x2100),
                     ("a stale knob: as it is", (5, other, 0x2000, 1, 1, False, 0x2100), 0x2100),
                     ("a stock machine: as it is", (1, other, 0x2000, 1, 1, True, 0x2100), 0x2100),
                     ("v0.33: an LFO control on PERC: stock's FUNC jump kept", (5, lfo_slot, 0x2000, 1, 1, True, 0x4000), 0x4000),
                     ("v0.33: an LFO control on a Monomachine track: stock's", (dwave, lfo_slot, 0x2000, 1, 1, True, 0x4000), 0x4000),
                     ("v0.33: an LFO control on ONESHOT: stock's", (8, lfo_slot, 0x2000, 1, 1, True, 0x4000), 0x4000)]
            # ep/va: the VA synth (as De-Pattern's FASCIA). With FUNC, a choice steps one a click (WAV1
            # right, ENV2's DST left), a knob goes by the quarters of its travel, a tune by octaves inside
            # -24..+24; without FUNC each choice takes four detents, up from its first option and down
            # from its last (three keep it, the fourth moves it), a jump lands in the choice it reaches,
            # and a tune stops at +-24
            fsl = {c: FSf.SLOTS[c][1] for c in FSf.CONTROLS}
            frep = FSf.rep_word
            ft = FSf.TYPE
            q_l, q_f = per(FSf.SLOTS["LEV1"][0]), per(FSf.SLOTS["SNC"][0])
            cases += [("the VA's WAV1, FUNC right: the next choice in one click",
                       (ft, fsl["WAV1"], frep("WAV1", 0), 1, 1, True, 0x0000), frep("WAV1", 1)),
                      ("the VA's DST (ENV2), FUNC left: back one choice in one click",
                       (ft, fsl["DST2"], frep("DST2", len(FSf.CHOICES["DST2"]) - 1), 1, -1, True, 0x7F00),
                       frep("DST2", len(FSf.CHOICES["DST2"]) - 2)),
                      ("the VA's LEV1 (a knob), FUNC, a quarter's travel: the next quarter",
                       (ft, fsl["LEV1"], 0x2000, 1, q_l, True, 0x7F00), travel(0x20, q_l, FSf.SLOTS["LEV1"][0])),
                      ("the VA's SNC (FM Tone's record), FUNC, a quarter's travel: the next quarter",
                       (ft, fsl["SNC"], 0x2000, 1, q_f, True, 0x7F00), travel(0x20, q_f, FSf.SLOTS["SNC"][0])),
                      ("the VA's TUN1, FUNC right: an octave up", (ft, fsl["TUN1"], 0x4000, 1, 1, True, 0x4100), 0x4C00),
                      ("the VA's TUN1, FUNC right from +20: held at +24", (ft, fsl["TUN1"], 0x5400, 1, 1, True, 0x5500), 0x5800),
                      ("the VA's TUN2, FUNC left: an octave down", (ft, fsl["TUN2"], 0x4000, 1, -1, True, 0x3F00), 0x3400),
                      ("the VA's TUN1 without FUNC: as it is", (ft, fsl["TUN1"], 0x4000, 0, 1, True, 0x4100), 0x4100),
                      ("the VA's TUN1 past +24: held", (ft, fsl["TUN1"], 0x5800, 0, 1, True, 0x5900), 0x5800),
                      ("the VA's TUN2 past -24: held", (ft, fsl["TUN2"], 0x2800, 0, -1, True, 0x2700), 0x2800)]
            for c in (c for c in FSf.CONTROLS if FSf.is_choice(c)):
                n = len(FSf.CHOICES[c])
                lo_w, hi_w = frep(c, 0), frep(c, n - 1)
                for k in range(4):
                    cases.append((f"the VA's {c} up, detent {k + 1} of 4", (ft, fsl[c], lo_w, 0, 1, True, lo_w + 0x100),
                                  frep(c, 1) if k == 3 else lo_w))
                for k in range(4):
                    cases.append((f"the VA's {c} down, detent {k + 1} of 4", (ft, fsl[c], hi_w, 0, -1, True, hi_w - 0x100),
                                  frep(c, n - 2) if k == 3 else hi_w))
                # (on a record of a few steps every move is a small one: there a jump is a write with no
                # knob turned just before it, a MIDI CC's)
                cases.append((f"the VA's {c}: a jump lands in the choice it reaches",
                              (ft, fsl[c], lo_w, 0, 1, FSf.SLOTS[c][3] > 8, frep(c, n - 1) & 0xFF00), frep(c, n - 1)))
            cases = [c for c in cases if c[1][0] is not None]      # quasmod 1.0: no DPRO WAVE, no cases of it
            fs = ["wait:3"]
            for _n, args, _w in cases:
                fs += fcase(*args)
            fs += [f"poke:{lay['smp_func_held']:#x}:00000000", f"poke:{snd0 + 0xDE:#x}:01", "wait:4"]
            fjs = work / "functurn.json"
            f_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--steps", ",".join(fs), "--png-dir", work / "functurn", "--json", fjs]

            def f_body(tdir):
                rc, out = run("FUNC + turn", f_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and fjs.exists():
                    calls = [c for c in json.loads(fjs.read_text())["direct_calls"]
                             if int(str(c.get("fn", "0")), 0) == lay["smp_quant"]]
                    got = [c["d0"] & 0xFFFF for c in calls]
                    facts = {n: (g == w) for (n, _a, w), g in zip(cases, got)}
                    reads = [c["d0"] & 0xFFFFFFFF for c in json.loads(fjs.read_text())["direct_calls"]
                             if int(str(c.get("fn", "0")), 0) == 0x40116018]
                    a_at = snd0 + 20 + 2 * rec_slot(45)
                    a_got = None if not reads else (reads[0] >> 16 if a_at % 4 == 0 else reads[0]) & 0xFFFF
                    facts["v0.642: ... and A (record 45) goes to its next quarter instead, a quarter's travel on"] = \
                        a_got == travel(0x10, per(45), 45)
                    good = len(got) == len(cases) and all(facts.values())
                    why = f"{facts} got={[hex(g) for g in got]}"
                return good, ("FUNC + turn: PERC's first control keeps stock's octave jumps; other controls of ours "
                              "move in quarters of their range as the knob travels (v0.642: one detent is not a "
                              "quarter; a quarter of the knob's travel is), on an effect's pages too, FUNC + A moving "
                              "A and not the delay; choices step one a click either way (WPRS, PLAY); no change "
                              "without FUNC, with a stale knob, or on a stock machine" if good else why)
            later("functurn", "FUNC + turn (ColdFire)", "FUNC + turn (ColdFire)", [f_cmd, sorted(EMU_ENV.items())], f_body)

        # (6m2, v0.55..v0.63's flexpool, FLEX buffers in SAMP: gone with FLEX, v0.631/v0.635)

        # 6n. v0.32: the DSP load meter. smp_dsp_load gives the last half second's peak (the
        # idle packets' unit 18, permille) in percent, rounded, and -1 when none came in the last
        # second; a PERC page with FUNC held draws it in the tempo's place
        if "smp_dsp_load" in lay:
            kit = 0x4210C08C
            ms = ["wait:3", f"poke:{kit + 52 + 0xDE:#x}:05", "wait:20", "png:tempo",
                  f"poke:{lay['smp_load_peak']:#x}:00000274",                  # 628 permille
                  # (the emulator runs no audio periods: the clock and the packet's time are set)
                  f"poke:{lay['smp_periods']:#x}:00001000", f"poke:{lay['smp_load_seen']:#x}:00000fff",
                  f"call:{lay['smp_dsp_load']:#x}",
                  f"poke:{lay['smp_func_held']:#x}:00000001", "tap:2", "wait:10", "png:load",   # (a page key: drawn again)
                  f"poke:{lay['smp_func_held']:#x}:00000000",
                  f"poke:{lay['smp_load_seen']:#x}:00000000",
                  f"call:{lay['smp_dsp_load']:#x}", "wait:4"]
            # Trigger the three former banners during real UI polls. Count calls to stock's
            # title-bar setter, independent of OLED animation or message expiry.
            ms += ["wait:15", "reset-trace", "png:quiet",
                   f"poke:{lay['smp_load_peak']:#x}:000003b6", f"poke:{lay['smp_load_seen']:#x}:00000fff",
                   "wait:10", "png:high",
                   f"poke:{lay['smp_skip_at']:#x}:00001001", "wait:10", "png:skipped",
                   f"poke:{lay['smp_late_blocks']:#x}:00000001", "wait:10", "png:late"]
            mjs = work / "meter.json"
            m_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--steps", ",".join(ms), "--png-dir", work / "meter", "--json", mjs,
                     "--count", "0x4005628c", "--count", hex(lay["tn_poll"])]

            def m_body(tdir):
                rc, out = run("load meter", m_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and mjs.exists():
                    r = json.loads(mjs.read_text())
                    d0 = [c["d0"] for c in r["direct_calls"] if int(str(c["fn"]), 0) == lay["smp_dsp_load"]]
                    shots = {k: pathlib.Path(v).read_bytes() for k, v in r["screens"].items()}
                    facts = {"628 permille reads 63 %": d0[:1] == [63],
                             "none in the last second reads -1": d0[1:2] == [-1],
                             "FUNC held draws something else in the tempo's place": shots.get("tempo") != shots.get("load")}
                    counts = r["counts"]
                    facts["UI polls with high load, a skipped voice and a late frame post no title messages"] = (
                        counts.get(f"{lay['tn_poll']:#010x}", 0) > 0
                        and counts.get("0x4005628c", 0) == 0
                        and all(name in shots for name in ("quiet", "high", "skipped", "late")))
                    good = len(d0) == 2 and all(facts.values())
                    why = f"{facts} d0={d0}"
                return good, ("the DSP load meter: the half second's peak in percent, none when the DSP is "
                              "silent; drawn in place of the tempo while FUNC is held; no DSP warning pop-ups" if good else why)
            later("meter", "DSP load meter (ColdFire)", "DSP load meter (ColdFire)", [m_cmd, sorted(EMU_ENV.items())], m_body)

        # 6n2. v0.645 (owner, 2026-11-27: "Use the standalone Digitakt instrument as the baseline. Repeat the same
        # passage with the Monomachine filter, then add reverb. Record when the artifact first appears, the peak CPU
        # load, and the overrun count for each configuration ... Aim for zero overruns"; routing changes "while audio
        # is already playing and before another trig occurs"): scripts/emu_fx_load.py --check, in three parts. Every
        # configuration: no frame overrun; the light ones no voice left out and no effect left dry either; R1 the
        # route put in and taken out mid-note; C1o the MnM Filter against the exact filter; C5 an FX track's notes
        # moving voice to voice with no silent block. Each part's numbers (peak and mean load, overruns, voices left
        # out, tracks left dry, routing gains) are in its json and log
        # (the fuller projects' FM Tone voices are the emulator's slowest, ten times a sample voice: 48 blocks, a note
        # and its first 30 ms, their steady state; C2+8FM is left to a run of its own: --only fxload-load is quick to
        # widen once there is time)
        # v0.645 (owner, 2026-11-27: "test the Mono Machine reverb with the routings on Digitakt instruments within
        # (Sampler instruments)"): fxload-sampler
        fx_parts = {"fxload-route": ("R1,C1,C1o,C5", 120), "fxload-chain": ("C0,C2v,C3,C4v", 120),
                    "fxload-sampler": ("S1,S2,S3,S4", 120), "fxload-load": ("C4,C2+4FM,C4+4FM", 48),
                    # 0.648-t11 (owner, 2026-12-07: "I can't seem to chain more than four tracks at once"): B1 + B2
                    "fxload-longchain": ("K5,K8,KR6", 48),
                    # 0.648-t15 (owner, 2026-12-09: "Main goal: No overruns"): 96 blocks, the notes at 1, 41 and 81
                    "fxload-xreverb": ("XR6F,XR6S,XR6M", 96), "fxload-xmix": ("XK7F,XS8", 96),
                    # 0.648-t16: MnM Dynamix (its cost measured on D2 and D6 at 48 blocks)
                    "fxload-dynamix": ("D2,D6,KD8,CD", 48), "fxload-xdynamix": ("XD8F", 96),
                    # 0.648-t18: MnM Delay with its EQ and SRR (its cost measured on M2 and M6 at 48 blocks)
                    "fxload-mdly": ("M2,M6,KM8,CM", 48), "fxload-xmdly": ("XM8F", 96)}
        for fx_id, (fx_only, fx_blocks) in fx_parts.items():
            fx_js = work / f"{fx_id}.json"
            fx_cmd = [a.sharc_py, "-u", "scripts/emu_fx_load.py", "--image", a.stock, "--digikit", a.digikit_sharc,
                      "--only", fx_only, "--blocks", str(fx_blocks), "--check", "--json", fx_js]

            def fx_body(tdir, fx_id=fx_id, fx_cmd=fx_cmd, fx_js=fx_js):
                rc, out = run(fx_id, fx_cmd, logs, trace=tdir)
                good = rc == 0 and "fx load: PASS" in out
                lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL", "load peak"))]
                if good:
                    nums = []
                    try:
                        cf = json.loads(fx_js.read_text())["configs"]
                        nums = [f"{k}: peak {v['peak_load']}, overruns {v['overruns']}, voices out "
                                f"{v['voices_left_out']}, dry {v['tracks_left_dry']}" for k, v in cf.items() if v.get("ok")]
                    except (OSError, ValueError, KeyError):
                        pass
                    return True, "; ".join(nums) or "every criterion met"
                return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
            later(fx_id, dict(EMU)[fx_id], dict(EMU)[fx_id], [fx_cmd], fx_body)

        # 0.648-t11 (owner, 2026-12-07, option A2; C2 measured, not taken): the guard's per-machine floors and the sample floor against
        # each machine's worst block, measured as the guard measures it (scripts/emu_voice_costs.py)
        for vc_group in ("mnmA", "mnmB", "mnmC", "mnmD", "mnmDX", "smpA", "smpB"):     # 0.648-t17: mnmC GND; mnmD(X) SWAVE
            vc_id = f"voicecost-{vc_group}"
            vc_js = work / f"{vc_id}.json"
            vc_cmd = [a.sharc_py, "-u", "scripts/emu_voice_costs.py", "--image", a.stock, "--digikit", a.digikit_sharc,
                      "--group", vc_group, "--check", "--json", vc_js]

            def vc_body(tdir, vc_id=vc_id, vc_cmd=vc_cmd):
                rc, out = run(vc_id, vc_cmd, logs, trace=tdir)
                good = rc == 0 and "voice costs: PASS" in out
                lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
                if good:
                    return True, "; ".join(ln[4:].strip() for ln in lines)[:900]
                return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
            later(vc_id, dict(EMU)[vc_id], dict(EMU)[vc_id], [vc_cmd], vc_body)

        # T17 round 2 (owner, 2026-12-10: fewer mutes, "more accurate"): the settled-voice estimate against each
        # Monomachine voice's real cost, block by block (scripts/emu_t17_settle.py)
        for st_group, st_sweep in (("mnmA", False), ("mnmB", False), ("mnmC", False), ("mnmD", False), ("mnmDX", False),
                                   ("mnmA", True), ("mnmB", True), ("mnmC", True), ("mnmD", True)):
            st_id = f"settle-sweep{st_group[3:]}" if st_sweep else f"settle-{st_group}"
            st_js = work / f"{st_id}.json"
            st_cmd = [a.sharc_py, "-u", "scripts/emu_t17_settle.py", "--image", a.stock, "--digikit", a.digikit_sharc,
                      "--group", st_group, "--check", "--json", st_js] + (["--sweep"] if st_sweep else [])

            def st_body(tdir, st_id=st_id, st_cmd=st_cmd):
                rc, out = run(st_id, st_cmd, logs, trace=tdir)
                good = rc == 0 and "settle: PASS" in out
                lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
                if good:
                    return True, "; ".join(ln[4:].strip() for ln in lines)[:900]
                return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
            later(st_id, dict(EMU)[st_id], dict(EMU)[st_id], [st_cmd], st_body)

        # T17 round 2: voices held on later tracks while earlier tracks start notes (scripts/emu_t17_held.py)
        for hd_proj in ("LN", "LS", "LM"):
            hd_id = f"held-{hd_proj}"
            hd_cmd = [a.sharc_py, "-u", "scripts/emu_t17_held.py", "--image", a.stock, "--digikit", a.digikit_sharc,
                      "--only", hd_proj, "--check", "--json", work / f"{hd_id}.json"]

            def hd_body(tdir, hd_id=hd_id, hd_cmd=hd_cmd):
                rc, out = run(hd_id, hd_cmd, logs, trace=tdir)
                good = rc == 0 and "held: PASS" in out
                lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
                if good:
                    return True, "; ".join(ln[4:].strip() for ln in lines)[:900]
                return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
            later(hd_id, dict(EMU)[hd_id], dict(EMU)[hd_id], [hd_cmd], hd_body)

        # 0.648-t17: the GND voices past what a frame holds (scripts/emu_t17_gnd_overload.py)
        go_js = work / "gnd-overload.json"
        go_cmd = [a.sharc_py, "-u", "scripts/emu_t17_gnd_overload.py", "--image", a.stock, "--digikit", a.digikit_sharc,
                  "--blocks", "96", "--json", go_js]

        def go_body(tdir):
            rc, out = run("gnd-overload", go_cmd, logs, trace=tdir)
            good = rc == 0 and "gnd overload: PASS" in out
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
            if good:
                return True, "; ".join(ln[4:].strip() for ln in lines)[:900]
            return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
        later("gnd-overload", dict(EMU)["gnd-overload"], dict(EMU)["gnd-overload"], [go_cmd], go_body)

        # 0.648-t17: the SWAVE voices past what a frame holds (scripts/emu_t17_swave_overload.py)
        so_js = work / "swave-overload.json"
        so_cmd = [a.sharc_py, "-u", "scripts/emu_t17_swave_overload.py", "--image", a.stock, "--digikit",
                  a.digikit_sharc, "--blocks", "96", "--json", so_js]

        def so_body(tdir):
            rc, out = run("swave-overload", so_cmd, logs, trace=tdir)
            good = rc == 0 and "swave overload: PASS" in out
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
            if good:
                return True, "; ".join(ln[4:].strip() for ln in lines)[:900]
            return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
        later("swave-overload", dict(EMU)["swave-overload"], dict(EMU)["swave-overload"], [so_cmd], so_body)

        # 0.648-t17: SWAVE's DSP code against its model past the Monomachine step's runs (scripts/emu_t17_swave_exact.py)
        se_js = work / "swave-exact.json"
        se_cmd = [a.sharc_py, "-u", "scripts/emu_t17_swave_exact.py", "--image", a.stock, "--digikit",
                  a.digikit_sharc, "--json", se_js]

        def se_body(tdir):
            rc, out = run("swave-exact", se_cmd, logs, trace=tdir)
            good = rc == 0 and "swave exact (emulator): PASS" in out
            lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("ok", "FAIL"))]
            if good:
                return True, f"{len(lines)} checks, every voice-block bit-exact"
            return False, " | ".join(ln for ln in lines if ln.startswith("FAIL"))[:900] or out[-800:]
        later("swave-exact", dict(EMU)["swave-exact"], dict(EMU)["swave-exact"], [se_cmd], se_body)

        t8_amp_json = work / "t8-reverb-amp.json"
        t8_amp_globals = work / "t8-amp-native-globals.json"
        t8_amp_globals_cmd = ["bash", "scripts/emulib/run_emac_checked.sh", "--results", work / "t8-amp-globals-emac",
                             ui_python, "-u", "scripts/emu_t8_fx_frame.py", "--build", a.build,
                             "--stock", a.stock, "--snapshot", snap, "--json", t8_amp_globals]
        t8_amp_cmd = [a.sharc_py, "-u", "scripts/emu_t8_reverb_amp.py", "--image", a.stock,
                      "--digikit", a.digikit_sharc, "--build", a.build,
                      "--main", bdir / "section_3_MAIN_OS.bin", "--global-frame", t8_amp_globals,
                      "--json", t8_amp_json]
        t24_out = work / "t24-fx-return.json"
        t24_cmd = [a.sharc_py, "-u", "scripts/emu_t24_fx_return.py", "--image", a.stock, "--build", a.build,
                   "--digikit", a.digikit_sharc, "--global-frame", t8_amp_globals, "--amp", t8_amp_json,
                   "--controller", snap, "--json", t24_out]

        def t8_amp_body(tdir):
            rc, out = run("T8 reverb native global FX frame", t8_amp_globals_cmd, logs, env=ui_env, trace=tdir)
            if rc or not t8_amp_globals.is_file():
                return False, out[-1600:]
            try:
                emu_t8_fx_frame.validate_report(json.loads(t8_amp_globals.read_text()),
                    main_sha256=hashlib.sha256(sec3).hexdigest(),
                    stock_sha256=hashlib.sha256(pathlib.Path(a.stock).read_bytes()).hexdigest(),
                    snapshot_sha256=hashlib.sha256(pathlib.Path(snap).read_bytes()).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid reverb native global-FX frame capture: {error}"
            rc, out = run("T8 reverb AMP", t8_amp_cmd, logs, trace=tdir)
            if rc or not t8_amp_json.is_file():
                return False, out[-1600:]
            try:
                t8_amp_validation.validate_report(json.loads(t8_amp_json.read_text()),
                    section7_sha256=hashlib.sha256(sec7).hexdigest(), build_sha256=sha,
                    main_sha256=hashlib.sha256(sec3).hexdigest(),
                    global_frame_sha256=hashlib.sha256(t8_amp_globals.read_bytes()).hexdigest(),
                    stock_sha256=hashlib.sha256(pathlib.Path(a.stock).read_bytes()).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid reverb envelope evidence: {error}"
            rc, out = run("T24 native FX return", t24_cmd, logs, trace=tdir)
            if rc or not t24_out.is_file():
                return False, out[-1600:]
            try:
                emu_t24_fx_return.validate_report(json.loads(t24_out.read_text()),
                    build_sha256=sha, section7_sha256=hashlib.sha256(sec7).hexdigest(),
                    global_frame_sha256=hashlib.sha256(t8_amp_globals.read_bytes()).hexdigest(),
                    snapshot_sha256=hashlib.sha256(t8_amp_json.with_suffix(".native-init.snap").read_bytes()).hexdigest())
            except (ValueError, TypeError, KeyError, OSError) as error:
                return False, f"invalid native FX return: {error}"
            return True, ("22 assembled-DSP checks on both SIMD recipient lanes: routing, gate-off, retrigger and reset"
                          " | XM8F: 112 transfers and six active blocks on both channels")

        later("t8-reverb-amp", dict(EMU)["t8-reverb-amp"], "T8 reverb AMP",
              [t8_amp_globals_cmd, t8_amp_cmd, t24_cmd, [sha], sorted(ui_env.items())], t8_amp_body)

        t8_stress_json = work / "t8-fx-stress.json"
        t8_globals_json = work / "t8-fx-native-globals.json"
        t8_globals_cmd = ["bash", "scripts/emulib/run_emac_checked.sh", "--results", work / "t8-fx-globals-emac",
                          ui_python, "-u", "scripts/emu_t8_fx_frame.py", "--build", a.build,
                          "--stock", a.stock, "--snapshot", snap, "--json", t8_globals_json]
        t8_stress_cmd = [a.sharc_py, "-u", "scripts/emu_t8_fx_stress.py", "--image", a.stock,
                         "--build", a.build, "--digikit", a.digikit_sharc,
                         "--global-frame", t8_globals_json, "--json", t8_stress_json]

        def t8_stress_body(tdir):
            rc, out = run("T8 native global FX frame", t8_globals_cmd, logs, env=ui_env, trace=tdir)
            if rc or not t8_globals_json.is_file():
                return False, out[-1800:]
            globals_report = json.loads(t8_globals_json.read_text())
            from emu_t8_fx_frame import validate_report
            try:
                validate_report(globals_report,
                                main_sha256=hashlib.sha256(sec3).hexdigest(),
                                stock_sha256=hashlib.sha256(pathlib.Path(a.stock).read_bytes()).hexdigest(),
                                snapshot_sha256=hashlib.sha256(pathlib.Path(snap).read_bytes()).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid native global-FX frame capture: {error}"
            rc, out = run("T8 FM and FX stress", t8_stress_cmd, logs, trace=tdir)
            if rc or not t8_stress_json.is_file():
                return False, out[-1800:]
            report = json.loads(t8_stress_json.read_text())
            from t8_stress_validation import validate_native_fixture, validate_master_summary
            try:
                validate_native_fixture(report, t8_stress_json,
                    stock_sha256=hashlib.sha256(pathlib.Path(a.stock).read_bytes()).hexdigest(),
                    stock_section7_sha256=hashlib.sha256(stock7).hexdigest(),
                    candidate_section7_sha256=hashlib.sha256(sec7).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid native stress fixture: {error}"
            configs = report.get("configs", {})
            good = (report.get("ok") is True
                    and report.get("section7_sha256") == hashlib.sha256(sec7).hexdigest()
                    and report.get("stock_sha256") == hashlib.sha256(pathlib.Path(a.stock).read_bytes()).hexdigest()
                    and report.get("build_sha256") == sha
                    and report.get("main_sha256") == hashlib.sha256(sec3).hexdigest()
                    and report.get("global_frame_sha256") == hashlib.sha256(t8_globals_json.read_bytes()).hexdigest()
                    and report.get("global_frame") == globals_report
                    and report.get("frame_cycles") == 666667 and report.get("memory_scale") == 0.9
                    and report.get("guard_override") is False and report.get("diagnostic_only") is False
                    and report.get("blocks", 0) >= 160 and set(configs) == {"T8-4FM", "T8-6FM", "T8-8FM"})
            blocks = report.get("blocks", 0)
            good = (good and report.get("release_block") == blocks - 32
                    and report.get("note_blocks") == list(range(1, blocks - 32, 40)))

            def complete_audio(audio, expected):
                return (audio.get("words") == expected and audio.get("invalid") == 0
                        and audio.get("nonzero", 0) > 0 and audio.get("peak", 0) > 1e-8
                        and isinstance(audio.get("sha256"), str)
                        and re.fullmatch(r"[0-9a-f]{64}", audio["sha256"]) is not None)
            def complete_master(audio):
                try:
                    return validate_master_summary(audio, blocks=blocks, active_end=blocks-32)
                except (ValueError, TypeError, KeyError):
                    return False
            for name in ("T8-4FM", "T8-6FM", "T8-8FM"):
                case = configs.get(name, {})
                checks = case.get("checks", {})
                good = good and case.get("ok") is True and bool(checks) and all(v is True for v in checks.values())
                good = good and all(checks.get(key) is True for key in (
                    "stock master mix complete finite audible", "False master mix complete finite audible",
                    "True master mix complete finite audible", "zero frame overruns", "zero omitted voices",
                    "zero dry bypasses", "timing never changes any captured voice",
                    "0 all captured source/FX/FM samples finite", "1 all captured source/FX/FM samples finite",
                    "ONESHOT is audible before its route", "last reverb track is audible",
                    "reverb release tail is audible", "32 complete release blocks captured",
                    "stock master native clip exact and flat blocks justified",
                    "False master native clip exact and flat blocks justified",
                    "True master native clip exact and flat blocks justified",
                    "stock master globally varies in both channels",
                    "False master globally varies in both channels",
                    "True master globally varies in both channels"))
                voices = [str(v) for v in (9, 10, 11, 12, 1, 2, 3, 5)[:int(name[3])]]
                stock_voices = case.get("stock", {})
                good = (good and set(stock_voices) == set(voices)
                        and complete_master(case.get("stock_main", {})))
                for voice in voices:
                    control = stock_voices.get(voice, {})
                    good = (good and control.get("tuning_correct") is True
                            and control.get("tempo_correct") is True)
                    for where, size in (("raw", 32), ("post", 64)):
                        good = good and complete_audio(control.get(where, {}), size * blocks)
                runs = case.get("runs", [])
                good = good and len(runs) == 2 and [r.get("timed") for r in runs] == [False, True]
                main_hashes = []
                for run_report in runs:
                    good = good and len(run_report.get("per_block", [])) == report.get("blocks")
                    if run_report.get("timed") is True:
                        good = good and all(row.get("end", 666668) <= 666667
                                            and row.get("skips") == 0 and row.get("mfx_skips") == 0
                                            for row in run_report.get("per_block", []))
                    observed_voices = run_report.get("voices", {})
                    good = good and set(observed_voices) == set(voices)
                    for voice in voices:
                        observed = observed_voices.get(voice, {})
                        control = stock_voices.get(voice, {})
                        good = (good and observed.get("tuning_correct") is True
                                and observed.get("tempo_correct") is True)
                        for where, size in (("raw", 32), ("post", 64)):
                            audio = observed.get(where, {})
                            good = (good and complete_audio(audio, size * blocks)
                                    and audio.get("sha256") == control.get(where, {}).get("sha256"))
                    master = run_report.get("main", {})
                    master_hash = master.get("sha256", "")
                    good = good and complete_master(master)
                    main_hashes.append(master_hash)
                good = good and len(main_hashes) == 2 and main_hashes[0] == main_hashes[1]
            return good, out[-1800:] if not good else "4/6/8 audible FM voices match stock; routed Filter/Reverb, repeated notes and tails; no omission, bypass or overrun"

        later("t8-fx-stress", dict(EMU)["t8-fx-stress"], "T8 FM and FX stress",
              [t8_globals_cmd, t8_stress_cmd, [sha], sorted(ui_env.items())], t8_stress_body)

        # 6o. v0.33: MACHINE SEL to a Monomachine machine gives it its own start (dnfw.mnm's
        # DEFAULTS: SID on PULS, PW at the middle), not the shared records' defaults. A real
        # MACHINE SEL first (6k's: ONESHOT to the next sample machine; its commit's arguments
        # kept), then the commit called again for track 1 to SID: its eight records' words
        if "smp_machine_commit" in lay and _MMq.MACHINES:     # quasmod 1.0: no SID, no MnM defaults step
            from dnfw.mnm import machines as MMo     # noqa: PLC0415
            from dnfw.perc import machines as PMo    # noqa: PLC0415
            from dnfw.perc import live as PLo        # noqa: PLC0415
            kit = 0x4210C08C
            snd0 = kit + 52
            sa, ty = snd0 + 20 + 2 * 43, snd0 + 0xDE
            sid = MMo.TYPES[MMo.NAMES.index("SID 6581")]
            cm = lay["smp_machine_commit"]
            want = [PLo.knob_word(x, top, lo) for (_r, _s, lo, top), x in zip(PMo.PARAMS, MMo.DEFAULTS["SID 6581"])]
            os_ = (f"wait:3,poke:{ty:#x}:08,poke:{sa:#x}:0500,wait:4,tap:2,wait:6,func-src,wait:20,down,wait:4,"
                   f"yes,wait:20,call:{cm:#x}:arg1@{cm:#x}:0:{sid}:arg4@{cm:#x}:arg5@{cm:#x},wait:10,types,"
                   + ",".join(f"mem:{snd0 + 20 + 2 * sl:#x}:2" for _r, sl, _lo, _t in PMo.PARAMS))
            ojs = work / "mnmdefaults.json"
            o_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--args-at", hex(cm), "--steps", os_, "--png-dir", work / "mnmdefaults",
                     "--json", ojs]

            def o_body(tdir):
                rc, out = run("mnm defaults", o_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and ojs.exists():
                    m = json.loads(ojs.read_text())["memory"]
                    types = m.get("types@0") or [None]
                    got = [int(m.get(f"{snd0 + 20 + 2 * sl:#x}", "0") or "0", 16) for _r, sl, _lo, _t in PMo.PARAMS]
                    facts = {"track 1 is SID": types[0] == sid, "its eight controls at SID's own start": got == want}
                    good = all(facts.values())
                    why = f"{facts} got={[hex(g) for g in got]} want={[hex(w) for w in want]} types={types}"
                return good, ("MACHINE SEL to SID: its eight controls at its own start (PULS, PW at the middle)"
                              if good else why)
            later("mnmdefaults", "Monomachine start values (ColdFire)", "Monomachine start values (ColdFire)", [o_cmd, sorted(EMU_ENV.items())], o_body)

        # 6f. ep/va: the VA synth (type 18, dnfw.va.machines), De-Pattern's FASCIA and ORGAN steps on its
        # table. The snapshot booted on v0.14, so its MACHINE SEL list is v0.14's (the list is copied at
        # boot; 6o's reason): a real MACHINE SEL first (ONESHOT to the next sample machine, its commit's
        # arguments kept), then that commit (rec.c smp_machine_commit) called for track 1 to the VA: track 1
        # is the VA and its 40 controls hold their DEFAULTS. NO: its six pages, each its own and none the
        # stock grid (pngs p0..p4), the sixth page key back at the first. A p-lock on step 1 of LEV1
        # (WaveTone's record) and FIN1 (FM Tone's 208, slot 58): with [TRIG 1] held their two cells are
        # inverted, no other changes. SYN held: values for labels. The LFO list: each record named as its
        # control, and offered (but NO_LFO's three). TRK + CLEAR: the machine's defaults come back
        if "smp_machine_commit" in lay and "wr_lfo_mask" in lay:
            from dnfw.va import machines as FSg          # noqa: PLC0415
            kit = 0x4210C08C
            snd0 = kit + 52
            tyg = snd0 + 0xDE
            tb0 = 0x4121898C + 97872                     # pattern 0's lock table (6i2's)
            recs = 0x401F7F94
            hard, dust = FSg.SLOTS["LEV1"][1], FSg.SLOTS["FIN1"][1]
            lk_hard, lk_dust = 0x7F00, 0x7F00
            cm = lay["smp_machine_commit"]
            gs = [f"wait:3,poke:{tyg:#x}:01", "wait:4", "tap:2", "wait:10", "png:wt",
                  f"poke:{tyg:#x}:08", f"poke:{snd0 + 20 + 2 * 43:#x}:0500", "wait:4", "tap:2", "wait:6",
                  "func-src", "wait:20", "down", "wait:4", "yes", "wait:20",
                  f"call:{cm:#x}:arg1@{cm:#x}:0:{FSg.TYPE}:arg4@{cm:#x}:arg5@{cm:#x}", "wait:10", "types"]
            gs += [f"mem:{snd0 + 20 + 2 * FSg.SLOTS[c][1]:#x}:2" for c in FSg.CONTROLS]
            npg = len(FSg.PAGES)
            gs += ["no", "wait:10", "png:p0"]
            for pg in range(1, npg):
                gs += ["tap:2:0.3", "wait:10", f"png:p{pg}"]   # (a short press: the page; a longer one shows values)
            gs += ["tap:2:0.3", "wait:10", "png:r0"]
            # (as stock p-locks: RECORD on (grid recording), a trig placed on step 1, the locks
            # written into the playing pattern's table, then [TRIG 1] held; emu_slides' way)
            gs += ["tap:19", "wait:10", "tap:25", "wait:10", "mem:0x42c5a9a0:4",
                   f"poke:{tb0 + 20640:#x}:" + "ff" * (101 * 16),
                   f"poke:{tb0 + 258 * 78:#x}:{hard:02x}00{lk_hard:04x}" + "ffff" * 127,
                   f"poke:{tb0 + 258 * 79:#x}:{dust:02x}00{lk_dust:04x}" + "ffff" * 127,
                   f"poke:{tb0 + 20640 + hard:#x}:4e", f"poke:{tb0 + 20640 + dust:#x}:4f",
                   "wait:4", "png:r1", "press:25", "wait:10", "png:l0", "release:25", "wait:10",
                   "tap:19", "wait:10", "png:r2", "press:2", "wait:30", "png:v0", "release:2", "wait:10"]
            named = [FSg.SLOTS[c][0] for c in FSg.CONTROLS]
            gs += [f"mem:{recs + 60 * r + 0x30:#x}:4" for r in named + list(FSg.UNUSED_RECORDS)]
            gs += [f"mem:{recs + 60 * r + 0x28:#x}:4" for r in named]
            gs += [f"call:{lay['wr_lfo_mask']:#x}:{r}" for r in named + list(FSg.UNUSED_RECORDS)]
            # RIFT v0.4: TRK + CLEAR (hooks.S fsc_clear_hook): every control's word moved off its
            # default, then [TRK] held with [FUNC] + [PLAY] (CLEAR): the machine's defaults come back
            # (stock's would leave WaveTone's and FM Tone's; no clear would leave the moved words)
            dwm = FSg.default_words()
            gs += [f"poke:{snd0 + 20 + 2 * FSg.SLOTS[c][1]:#x}:{(dwm[c] ^ 0x1000) & 0xFFFF:04x}" for c in FSg.CONTROLS]
            gs += ["wait:4", "press:16", "wait:4", "press:17", "wait:4", "tap:20", "wait:10", "release:17",
                   "wait:4", "release:16", "wait:30", "png:cleared"]
            gs += [f"mem:{snd0 + 20 + 2 * FSg.SLOTS[c][1]:#x}:2" for c in FSg.CONTROLS]
            # [SYN] held, [RIGHT] through every factory sound and round to the first, then [LEFT] to the last (rec.c
            # va_preset_step): each one's 40 words, its AMP envelope
            from dnfw.va import presets as FSp            # noqa: PLC0415
            amp_at = {62: 81, 64: 83, 65: 84, 66: 85}    # AMP ATK DEC SUS REL: record -> slot
            flt_at = {45: 71, 46: 72, 47: 73, 48: 74}    # 2026-12-15: FLTR's envelope ATK DEC SUS REL: record -> slot
            psets = [*range(1, len(FSp.PRESETS)), 0, len(FSp.PRESETS) - 1]
            gs += ["press:2", "wait:30"]
            for n, k in enumerate(psets):
                gs += [f"tap:{15 if n < len(psets) - 1 else 13}", "wait:10", f"png:s{k}"]   # 2026-12-19: RIGHT, LEFT
                gs += [f"mem:{snd0 + 20 + 2 * FSg.SLOTS[c][1]:#x}:2" for c in FSg.CONTROLS]
                gs += [f"mem:{snd0 + 20 + 2 * amp_at[r]:#x}:2" for r in FSp.AMP_RECORDS]
                gs += [f"mem:{snd0 + 20 + 2 * flt_at[r]:#x}:2" for r in FSp.FLT_RECORDS]
            gs += ["release:2", "wait:40", "png:after"]
            # MACHINE SEL opened on the VA (FUNC + SYN: it keeps SYN's release): its UP moves in its list (the snapshot's has
            # no VA: the cursor is on its last row), and DOWN on
            # the page again, SYN let go, loads nothing
            gs += ["func-src", "wait:20", "png:ms0", "tap:11", "wait:10", "png:ms1", "no", "wait:20", "tap:14", "wait:10"]
            gs += [f"mem:{snd0 + 20 + 2 * FSg.SLOTS[c][1]:#x}:2" for c in FSg.CONTROLS]
            gjs, gsf = work / "va.json", work / "va.steps"
            gsf.write_text(",".join(gs))
            g_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--args-at", hex(cm), "--steps", f"@{gsf}", "--png-dir", work / "va",
                     "--json", gjs]

            def g_body(tdir):
                rc, out = run("va", g_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and gjs.exists():
                    import numpy as np                     # noqa: PLC0415
                    from PIL import Image                  # noqa: PLC0415
                    r = json.loads(gjs.read_text())
                    m = r["memory"]
                    shots = {n: np.array(Image.open(f).convert("L")) > 128 for n, f in r["screens"].items()}
                    sc = shots["p0"].shape[1] // 128

                    def cell(img, i):                      # cell i's area (smp_page.c: x - 1..x + 24, y - 8..y + 19)
                        x0 = 20 + 26 * (i & 3)             # screen rows (y down): the top row's canvas 53..26,
                        y0, h = (10, 28) if i < 4 else (38, 26)   # the bottom row's 25..0 (its own, unshared)
                        return img[y0 * sc:(y0 + h) * sc, x0 * sc:(x0 + 26) * sc]
                    keys = [k for k in m if not k.startswith("types") and not k.startswith("0x42c5a9a0")]
                    words = [int(m[k], 16) for k in keys[:len(FSg.CONTROLS)]]
                    playing = int(m.get("0x42c5a9a0", "0") or "0", 16)
                    want = [FSg.default_words()[c] for c in FSg.CONTROLS]
                    types = m.get("types@0") or [None]
                    flip = [float((cell(shots["l0"], i) != cell(shots["r1"], i)).mean()) for i in range(8)]
                    page = FSg.CONTROLS[:8]
                    locked = {page.index("LEV1"), page.index("FIN1")}
                    vals = [int(m[k], 16) for k in keys[len(FSg.CONTROLS):]]
                    nn = len(named) + len(FSg.UNUSED_RECORDS)
                    short_p, long_p = vals[:nn], vals[nn:nn + len(named)]
                    blobs = list(platform.runtime(sec3))

                    def cstr(ptr):
                        for va, blob in blobs:
                            if va <= ptr < va + len(blob):
                                end = blob.index(b"\0", ptr - va)
                                return blob[ptr - va:end].decode("ascii", "replace")
                        return f"<{ptr:#x}: not ours>"
                    shorts = [cstr(x) for x in short_p]
                    longs = [cstr(x) for x in long_p]
                    masks = [c["d0"] for c in r["direct_calls"] if int(str(c["fn"]), 0) == lay["wr_lfo_mask"]]
                    each = len(FSg.CONTROLS) + len(FSp.AMP_RECORDS) + len(FSp.FLT_RECORDS)
                    after_ms = [int(m[k], 16) for k in keys[-len(FSg.CONTROLS):]]
                    tail = [int(m[k], 16) for k in keys[-(each * len(psets) + 2 * len(FSg.CONTROLS)):-len(FSg.CONTROLS)]]
                    cleared = tail[:len(FSg.CONTROLS)]
                    sounds = [tail[len(FSg.CONTROLS) + each * n:][:each] for n in range(len(psets))]
                    meant = [[FSp.words(k)[c] for c in FSg.CONTROLS] + [x << 8 for x in FSp.PRESETS[k][2]]
                             + [x << 8 for x in FSp.fltr(k)] for k in psets]
                    facts = {
                        "MACHINE SEL's commit to the VA: track 1 is the VA": types[0] == FSg.TYPE,
                        "its 40 controls at their DEFAULTS": words == want,
                        f"{npg} pages, each its own, none the stock grid":
                        len({shots[f"p{k}"].tobytes() for k in range(npg)}) == npg
                        and not any((shots[f"p{k}"] == shots["wt"]).all() for k in range(npg)),
                        "the last page key comes back to the first page's cells":
                        all((cell(shots["r0"], i) == cell(shots["p0"], i)).all() for i in range(8)),
                        "the playing pattern is the one whose table holds the locks": playing + 97872 == tb0,
                        "[TRIG 1] held: LEV1's and FIN1's cells inverted (p-locked)": all(flip[i] > 0.6 for i in locked),
                        "... and no other cell changed": all(flip[i] < 0.02 for i in range(8) if i not in locked),
                        "SYN held: the labels give way to the values": float((shots["v0"] != shots["r2"]).mean()) > 0.005,
                        "the LFO list names each control (short)": shorts[:len(named)] == [FSg.label(c) for c in FSg.CONTROLS],
                        "... and long": longs == [FSg.LONG_NAMES[c] for c in FSg.CONTROLS],
                        "... and its unused records -": all(x == "-" for x in shorts[len(named):]),
                        "every control an LFO destination, but NO_LFO's and the spares": len(masks) == nn
                        and all((x != 0) == (c not in FSg.NO_LFO + FSg.SPARE) for c, x in zip(FSg.CONTROLS, masks[:len(named)])),
                        "... the unused records left out": all(x == 0 for x in masks[len(named):]),
                        "TRK + CLEAR: every control back at its machine's defaults, not stock's": cleared == want,
                        "MACHINE SEL on the VA: UP moves in its list, and no sound is loaded there or after it":
                        after_ms == meant[-1][:len(FSg.CONTROLS)] and not (shots["ms0"] == shots["ms1"]).all(),
                        "SYN + DOWN / UP: every factory sound, 40 controls and the AMP's envelope": sounds == meant,
                        "no fault reported, no stack freed": not r.get("fault_reports") and not r.get("stack_frees"),
                    }
                    good = all(facts.values())
                    why = (json.dumps({k: v for k, v in facts.items() if not v}) + f" types={types[:2]} words="
                           f"{[hex(w) for w in words]} cleared={[hex(w) for w in cleared]} flip={[round(f, 2) for f in flip]} shorts={shorts} longs={longs} masks={masks}")[:1500]
                return good, ("the VA: MACHINE SEL's commit gives it its defaults (the snapshot's list is v0.14's: the real "
                              f"list is not driven here); its {npg} pages drawn, each its own; p-locked LEV1 and FIN1 lit as "
                              "stock lights a lock, nothing else; SYN held shows values; its 40 records named and offered "
                              "to the LFOs (but SLI, BND, the filter's TRK); TRK + CLEAR brings its defaults back" if good else why)
            later("va", "the VA synth: MACHINE SEL, 6 pages, p-locks, LFO names, TRK + CLEAR (ColdFire)",
                  "the VA synth: MACHINE SEL, 6 pages, p-locks, LFO names, TRK + CLEAR (ColdFire)", [g_cmd, sorted(EMU_ENV.items())], g_body)

        # 6p. v0.33: our overlays let go when the page under them goes (docs/freeze-hunt.md).
        # The sample list opened on track 1 (a SAMP turn), then TRK + [TRIG 2] to track 2, a
        # stock machine: the next UP is not the list's (it closes); then MACHINE SEL in and
        # out (FUNC + SRC, NO), and YES on a SLICE track's page still answers (its menu, or
        # NO SAMPLE ON SAMP)
        if "smp_lst_open" in lay and "smp_held_lo" in lay:
            from dnfw.sampler import machines as SMp    # noqa: PLC0415
            kit = 0x4210C08C
            snd0, snd1 = kit + 52, kit + 52 + 1163
            srec = SMp.RECORDS[SMp.SAMP_REC][0]
            lo_ = lay["smp_lst_open"]
            hs = [f"wait:3,poke:{snd0 + 0xDE:#x}:08,poke:{snd1 + 0xDE:#x}:00,poke:{snd0 + 0x6A:#x}:0200",
                  "wait:4,tap:2,wait:8",
                  f"call:{lay['smp_quant']:#x}:sound0:{srec}:{3 << 8:#x}:{SMp.SAMP_REC}",
                  f"poke:{snd0 + 0x6A:#x}:0300,poke:{lay['smp_overlay_dirty']:#x}:00000001,wait:10,png:h0,mem:{lo_:#x}:4",
                  "press:16,wait:2,press:26,wait:3,release:26,wait:2,release:16,wait:10,mem:0x42431a6c:1",
                  f"up,wait:6,mem:{lo_:#x}:4,png:h1",
                  "press:16,wait:2,press:25,wait:3,release:25,wait:2,release:16,wait:10",
                  f"poke:{snd0 + 0xDE:#x}:0d,poke:{snd0 + 0x6A:#x}:0000,wait:4,tap:2,wait:8",
                  "func-src,wait:20,no,wait:10,png:h2,yes,wait:8,png:h3"]
            hjs = work / "hooks.json"
            h_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--steps", ",".join(hs), "--png-dir", work / "hooks", "--json", hjs]

            def h_body(tdir):
                rc, out = run("hooks let go", h_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and hjs.exists():
                    r = json.loads(hjs.read_text())
                    m = r["memory"]
                    sh = {n: pathlib.Path(r["screens"][n]).read_bytes() for n in ("h2", "h3")}
                    facts = {"the list opens on track 1": int(m[hex(lo_)], 16) == 1,
                             "TRK + [TRIG 2]: track 2": int(m["0x42431a6c"], 16) == 1,
                             "UP there: the list closed, not taking it": int(m[f"{hex(lo_)}@2"], 16) == 0,
                             "after MACHINE SEL in and out, YES on a SLICE page answers": sh["h2"] != sh["h3"]}
                    good = all(facts.values())
                    why = f"{facts} mem={m}"
                return good, ("the sample list lets go when another track is active; YES on a SLICE page "
                              "answers after MACHINE SEL" if good else why)
            later("hooks", "overlays let go (ColdFire)", "overlays let go (ColdFire)", [h_cmd, sorted(EMU_ENV.items())], h_body)

        # 6r. v0.35: MACHINE SEL's columns (flupperich6l, v0.33: with a machine low in our long
        # SRC list chosen, RIGHT showed an empty FLTR column: stock's LEFT / RIGHT keeps the
        # list's top row, and stock's lists never scroll). Track 1 on WaveTone: MACHINE SEL,
        # nine DOWNs to GRID, YES, RIGHT: the FLTR column drawn with MULTI-MODE marked on its
        # first row; LEFT: GRID under the cursor again; RIGHT once more: the same column
        if "colsw" in lay:
            kit = 0x4210C08C
            ty = kit + 52 + 0xDE
            rs = (f"wait:3,poke:{ty:#x}:01,wait:4,tap:2,wait:6,func-src,wait:20," + "down,wait:3," * 9
                  + "png:r0,yes,wait:20,right,wait:20,png:r1,left,wait:20,png:r2,right,wait:20,png:r3,types,"
                  + "no,wait:10,png:v0,press:2,wait:30,png:v1,release:2,wait:10,png:v2")   # v0.35: SYN held (O14)
            rjs = work / "colsw.json"
            r_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                     "--snapshot", snap, "--steps", rs, "--png-dir", work / "colsw", "--json", rjs]

            def r_body(tdir):
                rc, out = run("machine sel columns", r_cmd, logs, env=EMU_ENV, trace=tdir)
                why, good = out[-800:], False
                if rc == 0 and rjs.exists():
                    import numpy as np                     # noqa: PLC0415
                    from PIL import Image                  # noqa: PLC0415
                    r = json.loads(rjs.read_text())

                    def lit(name, y0, y1, x0=76, x1=116):   # the list column, in screen pixels
                        im = np.array(Image.open(r["screens"][name]).convert("L")) > 128
                        k = im.shape[1] // 128
                        return float(im[y0 * k:y1 * k, x0 * k:x1 * k].mean())
                    types = r["memory"].get("types@0") or [None]
                    facts = {"track 1 is GRID": types[0] == 12,
                             "RIGHT: the FLTR column's first row marked": lit("r1", 8, 16) > 0.3,
                             "... and its list drawn": lit("r1", 8, 60) > 0.1,
                             "LEFT: the SRC column's bottom row (GRID) marked": lit("r2", 52, 60) > 0.3,
                             "RIGHT again: the same FLTR column": pathlib.Path(r["screens"]["r3"]).read_bytes()
                             == pathlib.Path(r["screens"]["r1"]).read_bytes(),
                             # O14: SYN held long on GRID's page shows its values, let go shows its labels
                             "SYN held: the page changes": pathlib.Path(r["screens"]["v1"]).read_bytes()
                             != pathlib.Path(r["screens"]["v0"]).read_bytes(),
                             "SYN let go: the page as before": pathlib.Path(r["screens"]["v2"]).read_bytes()
                             == pathlib.Path(r["screens"]["v0"]).read_bytes()}
                    good = all(facts.values())
                    why = f"{facts} types={types} lit={lit('r1', 8, 16):.3f}/{lit('r1', 8, 60):.3f}/{lit('r2', 52, 60):.3f}"
                return good, ("MACHINE SEL: RIGHT from GRID shows the FLTR column from its top, LEFT returns "
                              "to GRID; SYN held shows the page's values" if good else why)
            later("colsw", "MACHINE SEL columns, SYN held (ColdFire)", "MACHINE SEL columns, SYN held (ColdFire)", [r_cmd, sorted(EMU_ENV.items())], r_body)

        # 6s. v0.45 (v0.44's BOUNCE froze the unit on MACHINE SEL's YES, and at every power-on of
        # a project holding a BOUNCE track: pages.py wr_label indexed past the Monomachine's label
        # tables and walked absolute 0x000000EE, zero RAM in the emulator, nothing on the unit).
        # Not from ui800M-v014, whose MACHINE SEL rows are v0.14's: boot400M with this build
        # installed (its own rows), the kit given every one of our types at the UI's first draw
        # (the newest on the active track) and booted on; then each track of ours drawn (FLTR,
        # SYN) and every row of LIST_NEW picked through MACHINE SEL's own list. A read below
        # 0x40000000 by code that is not stock's fails, as does EXCEPTION (scripts/emu_machine_boot.py,
        # scripts/emu_machine_sweep.py)
        # (v0.635: 17, FLEX's old type, is no machine and LOAD makes it a ONESHOT; set on a track here
        # without LOAD, it stands for a type met with no machine: its tables' rows must hold)
        from dnfw.waverider import coldfire as _cfm     # noqa: PLC0415
        from dnfw.sampler import machines as _smr     # noqa: PLC0415
        # quasmod 1.0: the machines MACHINE SEL offers (retired types load as ONESHOTs: engine checks that)
        mb_types = sorted((t for t in _cfm.NEW_TYPES if t not in _smr.RETIRED_TYPES), reverse=True)
        FX_LIVE = 21 in mb_types
        mb_snap, mb_js, ms_js = work / "machines-boot.snap", work / "machines-boot.json", work / "machines.json"
        stock_sec = work / "stock_section_3_MAIN_OS.bin"
        mb_cmd = [a.venv, "-u", "scripts/emu_machine_boot.py", "--build", bdir, "--stock", stock_sec,
                  "--snapshot", ROOT.parent / "digikit/out/snapshots/dn2-1.11/boot400M.snap",
                  "--types", ",".join(map(str, mb_types)), "--out", mb_snap, "--json", mb_js]
        # v0.644 (owner, 2026-11-27: "If any one run is slower than the other, you need to reevaluate how to inspect
        # that criteria"): on the M4 bench this step took 96 min, every other step done by minute 54, its parts one
        # after another; and ROUTE AUDIO TO ran only once the FLTR sweep had passed (v0.643 rc3's run never reached
        # it). Now, after the power-on, every part runs at once from that one snapshot, each its own process, and
        # each whatever another found: our tracks' pages; MACHINE SEL's list and the FLTR list in shards (each shard
        # picks the row before its first again, so every change from one row to the next is still made); ROUTE
        # AUDIO TO. The shards are fixed (the commands, so the reuse key, are the same on every machine); how many
        # run at once is DNFW_MACHINES_JOBS (the bench's scheduler), else by cores and memory
        tr_cmd = [a.venv, "-u", "scripts/emu_machine_sweep.py", "--snapshot", mb_snap, "--stock", stock_sec,
                  "--mod-types", ",".join(map(str, mb_types)), "--png-dir", work / "machines" / "tracks", "--json",
                  work / "machines-tracks.json"]
        # 0.648-t18: since T17 our types are more than the 16 tracks, so the power-on above leaves the last six out
        # and has SWAVE-ENS, no longer the FX machine, on track 1 (ROUTE AUDIO TO's OUT box checks read track 1's
        # page as the FX machine's: the first T18 gate run). A second power-on: the FX machine on track 1, each type
        # the first one had no track for after it, stock's FM Tone (0) on the rest; those types' pages drawn from it,
        # and ROUTE AUDIO TO run on it
        mb2_rest = mb_types[16:]
        mb2_types = [21, *mb2_rest, *([0] * (15 - len(mb2_rest)))]
        assert not FX_LIVE or (len(mb2_types) == 16 and set(mb_types) <= {*mb_types[:16], *mb2_types})
        mb2_snap = work / "machines-boot2.snap"
        mb2_cmd = [a.venv, "-u", "scripts/emu_machine_boot.py", "--build", bdir, "--stock", stock_sec,
                   "--snapshot", ROOT.parent / "digikit/out/snapshots/dn2-1.11/boot400M.snap",
                   "--types", ",".join(map(str, mb2_types)), "--out", mb2_snap, "--json", work / "machines-boot2.json"]
        tr2_cmd = [a.venv, "-u", "scripts/emu_machine_sweep.py", "--snapshot", mb2_snap, "--stock", stock_sec,
                   "--mod-types", ",".join(map(str, [21, *mb2_rest])), "--png-dir", work / "machines" / "tracks2",
                   "--json", work / "machines-tracks2.json"]
        _nl = len(_cfm.LIST_NEW)                   # quasmod 1.0: shards of four over however many the list has
        MS_SHARDS = tuple((lo, min(lo + 4, _nl)) for lo in range(0, _nl, 4))
        ms_cmds = [(f"MACHINE SEL {lo + 1}-{hi}",
                    [a.venv, "-u", "scripts/emu_machine_sweep.py", "--snapshot", mb_snap, "--stock", stock_sec,
                     "--list", ",".join(map(str, _cfm.LIST_NEW)), "--list-range", f"{lo}:{hi}",
                     "--png-dir", work / "machines" / f"part{lo}", "--json", work / f"machines-{lo}.json"])
                   for lo, hi in MS_SHARDS]
        ms_cmd = [c for _n, c in ms_cmds]
        MB_ENV = {**EMU_ENV, "DT2_SYX": str(pathlib.Path(a.stock).resolve())}
        # v0.632, the Monomachine effects in the filter slot (docs/mfx.md): from the same power-on,
        # every row of MACHINE SEL's FLTR list picked in order (stock's six, then CHORUS, FLANGER,
        # PHASER, RING MOD, REVERB), the track's filter byte read, the FLTR page's ten records' names
        # read (the effect's own on an effect, stock's on a stock filter and again at the end), and
        # each effect's TRIG cell turned up and down (scripts/emu_machine_sweep.py --filters)
        mf_cmd = None
        if "mfx_slot" in lay:
            from dnfw.mfx import coldfire as _mfl, pages as _mfp     # noqa: PLC0415
            mf_names, mf_js = work / "mfx_names.json", work / "mfx.json"
            mf_names.write_text(json.dumps({str(t): {str(rid): nm[1] for rid, nm in names.items()}
                                            for t, names in _mfp.SETS.items() if t in _mfl.NEW_FILTERS}))
            # v0.637: and each effect's start values (dnfw.mfx.pages START: WID 127, TRIG ON, the band
            # filter open), read from the track's sound after its pick
            mf_start = work / "mfx_start.json"
            mf_start.write_text(json.dumps({str(t): {str(rid): v for rid, v in _mfp.defaults(t).items()}
                                            for t in _mfp.SETS if t in _mfl.NEW_FILTERS}))
            # v0.644: in shards: stock's filters (quick: no knobs turned) in one, the effects two at a time, the
            # last with the first row again (stock's names back)
            # v0.645: the picks are the list's rows but its divider (-1, between the stock filters and the effects)
            fl_picks = [t for t in _mfl.LIST_NEW if t >= 0]
            n_fl = len(fl_picks) + 1
            n_stock = sum(1 for t in fl_picks if t not in _mfl.NEW_FILTERS)
            # 0.648-t16: n_fl - 1, so 14 rows (MnM Dynamix the 13th) end in a shard of two as the others, not four
            # (T15 13 rows: the same cuts as before, 0 6 8 10 13)
            fl_cuts = [0, n_stock, *range(n_stock + 2, n_fl - 1, 2), n_fl]
            mf_cmds = [(f"the FLTR list {lo + 1}-{hi}",
                        [a.venv, "-u", "scripts/emu_machine_sweep.py", "--snapshot", mb_snap, "--stock", stock_sec,
                         "--filters", ",".join(map(str, fl_picks)), "--filter-range", f"{lo}:{hi}",
                         "--filter-names", mf_names, "--filter-start", mf_start, "--png-dir", work / "mfx" / f"part{lo}",
                         "--json", work / f"mfx-{lo}.json"])
                       for lo, hi in zip(fl_cuts, fl_cuts[1:])]
            mf_cmd = [c for _n, c in mf_cmds]

        # v0.640: SETUP > ROUTE AUDIO TO on the same power-on (scripts/emu_route_screen.py): the owner's
        # mockup entered by his keys, a loop and a sixth target refused, the DSP's record, closed and reopened
        rt_cmd = None
        if "rt_mask" in lay:
            rt_cmd = [a.venv, "-u", "scripts/emu_route_screen.py", "--snapshot", mb2_snap, "--stock", stock_sec,
                      "--png-dir", work / "route", "--json", work / "route.json"]
        # v0.645 (owner, 2026-11-27: "Add a page indicator on the right"; then "please remove the yes: routing text as
        # it's just visible in page 2"): the FX page's two page marks, kept while a knob shows its value, TRACK
        # ROUTING's, and no YES:ROUTING text in the bar (scripts/emu_fx_cue.py). 0.648-t14 (owner, 2026-12-08: "the
        # menu that goes to the track routing page is still long. That needs to be dots like everything else"): the
        # marks are stock's own page dots, checked pixel for pixel as stock's two-page FLTR page draws them
        cue_cmd = None
        if "rt_marks" in lay:
            cue_cmd = [a.venv, "-u", "scripts/emu_fx_cue.py", "--snapshot", mb_snap, "--stock", stock_sec,
                       "--png-dir", work / "fx_cue", "--json", work / "fx_cue.json"]

        def mb_jobs():
            """v0.644: the parts at once: DNFW_MACHINES_JOBS, else a core each (one kept) and 1.5 GB of available
            memory each, at most 6"""
            try:
                n = int(os.environ.get("DNFW_MACHINES_JOBS", "0"))
            except ValueError:
                n = 0
            if n > 0:
                return n
            mem_gb = 8.0
            try:
                for ln in pathlib.Path("/proc/meminfo").read_text().splitlines():
                    if ln.startswith("MemAvailable:"):
                        mem_gb = int(ln.split()[1]) / 1e6
            except OSError:
                pass
            return max(1, min(6, (os.cpu_count() or 2) - 1, int(mem_gb // 1.5)))

        def mb_body(tdir):
            import concurrent.futures as _cf    # noqa: PLC0415  (the standard library's, not ours)
            for nm, cmd in (("power-on", mb_cmd), ("power-on 2", mb2_cmd if FX_LIVE else None)):
                if cmd is None:                 # quasmod 1.0: no FX machine, so no second power-on
                    continue
                rc, out = run(f"machines: {nm}", cmd, logs, env=MB_ENV, trace=tdir)
                if rc != 0 or "machine boot: PASS" not in out:
                    return False, f"{nm}: " + " | ".join(ln.strip() for ln in out.splitlines()
                                                         if "FAIL" in ln)[:600] + " ... " + out[-400:]
            # (name, command, what its log must say): the longest first
            parts = [(f"machines: {n}", c, ("machine sweep: PASS", "FLTR list sweep"))
                     for n, c in (mf_cmds if mf_cmd else [])][1:]
            parts += [(f"machines: {n}", c, ("machine sweep: PASS", "MACHINE SEL sweep")) for n, c in ms_cmds]
            if rt_cmd:
                parts.append(("machines: ROUTE AUDIO TO", rt_cmd, ("route screen: PASS",)))
            if cue_cmd:
                parts.append(("machines: the FX page's cue and page marks", cue_cmd, ("fx cue: PASS",)))
            parts.append(("machines: our tracks' pages", tr_cmd, ("machine sweep: PASS", "our machines' pages")))
            if FX_LIVE:
                parts.append(("machines: our tracks' pages 2", tr2_cmd, ("machine sweep: PASS", "our machines' pages")))
            if mf_cmd:
                n0, c0 = mf_cmds[0]
                parts.append((f"machines: {n0}", c0, ("machine sweep: PASS", "FLTR list sweep")))
            jobs = mb_jobs()
            # v0.644: the bench's scheduler lends cores as they free (DN2_SLOTS_GRANT: how many parts may run now;
            # DN2_SLOTS_WANT: how many could, written here); without it, `jobs` at once as before
            want_f, grant_f = os.environ.get("DN2_SLOTS_WANT"), os.environ.get("DN2_SLOTS_GRANT")
            lent = bool(want_f and grant_f)
            print(f"  (machines: {len(parts)} parts from the two power-ons, "
                  + (f"up to {jobs} at once as the bench lends cores)" if lent else f"{jobs} at once)"), flush=True)

            def one(part):
                name, cmd, want = part
                rc_, out_ = run(name, cmd, logs, env=MB_ENV, trace=tdir)
                wild_ = LOWTRAP.pop(threading.get_ident(), None)      # (a wild read in a part: the step's, below)
                return name, rc_ == 0 and all(w in out_ for w in want), out_, wild_
            if not lent:
                with _cf.ThreadPoolExecutor(max_workers=jobs) as ex:
                    done = list(ex.map(one, parts))
            else:
                def ask(n):
                    try:
                        tmp = pathlib.Path(want_f + ".tmp")
                        tmp.write_text(f"{n}\n")
                        os.replace(tmp, want_f)
                    except OSError:
                        pass

                def given():
                    try:
                        return max(1, min(jobs, int(pathlib.Path(grant_f).read_text().strip() or 1)))
                    except (OSError, ValueError):
                        return 1
                got, todo, going, most = {}, list(enumerate(parts)), {}, 0
                with _cf.ThreadPoolExecutor(max_workers=jobs) as ex:
                    while todo or going:
                        ask(min(jobs, len(todo) + len(going)))
                        while todo and len(going) < given():
                            i, part = todo.pop(0)
                            going[ex.submit(one, part)] = i
                        most = max(most, len(going))
                        ended, _ = _cf.wait(list(going), timeout=2.0, return_when=_cf.FIRST_COMPLETED)
                        for f in ended:
                            got[going.pop(f)] = f.result()
                ask(0)
                done = [got[i] for i in range(len(parts))]
                print(f"  (machines: at most {most} parts at once)", flush=True)
            bad = []
            for name, ok_, out_, wild_ in done:
                if wild_:
                    LOWTRAP.setdefault(threading.get_ident(), []).extend(wild_)
                if not ok_:
                    fails = [ln.strip() for ln in out_.splitlines() if ln.strip().startswith("FAIL")
                             or "Traceback" in ln or "Error" in ln]
                    bad.append(f"{name.split(': ', 1)[1]}: " + (" | ".join(fails[:6]) or out_[-300:].strip()))
            said = (f"two power-ons, types {mb_types[:16]} then {mb2_types} on the tracks, each track of ours "
                    f"drawn, and all "
                    f"{len(_cfm.LIST_NEW)} rows of MACHINE SEL's own list picked: no read below 0x40000000 "
                    "by our code, no EXCEPTION")
            if mf_cmd:
                said += (f"; all {len(fl_picks)} rows of the FLTR list picked (stock's six, past the divider, the "
                         f"{len(fl_picks) - 6} effects offered), each effect's page named as its own, its TRIG cell "
                         "following its knob, stock's names back after")
            if rt_cmd:
                said += ("; SETUP > ROUTE AUDIO TO: the owner's example routed by holding and pressing [TRIG]s, a "
                         "loop and a sixth target refused, the DSP's record checked, kept through NO and YES; v0.643: "
                         "YES on the FX page opens TRACK ROUTING (v0.645: no YES:ROUTING text in its bar), each pattern its own routes; "
                         "v0.644: TRACK ROUTING redrawn with each pattern's routes while it is up; 0.648-t14: the box "
                         "of the track the UI is on filled when no [TRIG] is held (on open, after [TRK] + [TRIG] with "
                         "it open or closed), a held [TRIG]'s box filled instead")
            if cue_cmd:
                said += ("; 0.648-t14: stock's page dots on the FX page (1 of 2, kept while a knob shows its value) "
                         "and TRACK ROUTING (2 of 2), as stock's two-page FLTR page; no YES:ROUTING text in the bar")
            said += f" ({len(parts)} parts from the two power-ons)"
            return not bad, (said if not bad else f"{len(bad)} of {len(parts)} parts failed: " + " || ".join(bad))
        later("machines", "every machine through MACHINE SEL's own list; a power-on with ours on the tracks (ColdFire)",
              "every machine, MACHINE SEL's own list (ColdFire)",
              [c for c in (mb_cmd, mb2_cmd if FX_LIVE else None, tr_cmd, tr2_cmd if FX_LIVE else None, *ms_cmd,
                           *(mf_cmd or []), rt_cmd, cue_cmd) if c is not None] + [sorted(MB_ENV.items())],
              mb_body)

        # 6q. v0.33: the sample pages driven at random (scripts/emu_fuzz_ui.py: SAMP turns,
        # the list, the browser and its menu, page and [TRIG] keys, MACHINE SEL, the machine
        # changed under the page): two seeds, each must finish, fault nothing in our code and
        # answer the last probe. v0.34 (docs/timing-model.md): the audio interrupt fires on
        # its own at its real cadence throughout (digikit's SSI0/eDMA event source, through
        # the real vectors), preempting the mod's UI code as on the unit; a CPU exception,
        # the interrupt no longer delivered, or audio frames overrunning fail the seed. It
        # needs the section the snapshot was booted with beside it (its own build's edits
        # are put back to stock first)
        # v0.38 (blskk's crash): first a fixed arp scenario (a SLICE track at NOTE, the arp on,
        # KEYBOARD's CHORD MEMORY with 12-note chords, keys held while the sequencer ticks, the
        # RECORDER and ARP pages up); the seeds also turn the arp, KEYBOARD and the sequencer; every
        # run fails on a free() of a stack address (emu_waverider_menu.py's stack_frees)
        if "smp_lst_open" in lay:
            snap_sec = pathlib.Path(str(snap) + ".section_3_MAIN_OS.bin")
            fz_cmd = [sys.executable, "scripts/emu_fuzz_ui.py", bdir, "3,7", "--steps", "24",
                      "--venv", a.venv, "--snapshot", snap, "--json", work / "fuzz.json",
                      "--isr-frame", "75000"]

            def fz_body(tdir):
                if not snap_sec.exists():
                    return False, f"missing {snap_sec} (the snapshot's own MAIN OS section): the real-rate interrupt needs it"
                rc, out = run("ui fuzz", fz_cmd, logs, env={**EMU_ENV, "PYTHONPATH": str(ROOT / "src")}, trace=tdir)
                return rc == 0, (out.strip().splitlines()[-1] if rc == 0 else out[-800:])
            later("fuzz", "UI fuzz, two seeds, the audio interrupt at its real rate (ColdFire)", "UI fuzz, two seeds, real-rate ISR (ColdFire)", [fz_cmd, sorted(EMU_ENV.items())], fz_body)

        # 6q'. v0.645 (owner, 2026-11-27: "sequencer checks under load (pattern mode, song mode / Song Edit, Note Edit,
        # arpeggiator ... and routing)", then "Just do a sequence test and get the run ready"): one fixed scenario,
        # the audio interrupt at its real rate as the fuzz's (scripts/emu_seq_load.py): track 1 routed to an FX
        # machine on A01, PLAY, the arp held, the FX page, note editor and ARP page up while it plays, A02 cued
        # with PTN + [TRIG] 2 (the routes follow it into the DSP's record), A01 cued as songs cue (stock's cue
        # routine), SONG pressed and held; the fuzz's judge (no fault in our code, no exception, the interrupt kept,
        # frames within budget, the last probe) and the scenario's own facts
        if "rt_mask" in lay and "smp_lst_open" in lay:
            snap_sec2 = pathlib.Path(str(snap) + ".section_3_MAIN_OS.bin")
            sq_cmd = [sys.executable, "scripts/emu_seq_load.py", bdir, "--venv", a.venv, "--snapshot", snap,
                      "--json", work / "seqload.json", "--isr-frame", "75000"]

            def sq_body(tdir):
                if not snap_sec2.exists():
                    return False, f"missing {snap_sec2} (the snapshot's own MAIN OS section): the real-rate interrupt needs it"
                rc, out = run("seq load", sq_cmd, logs, env={**EMU_ENV, "PYTHONPATH": str(ROOT / "src")}, trace=tdir)
                good = rc == 0 and "seq load: PASS" in out
                lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(("FAIL", "audio frames"))]
                return good, (" | ".join(lines[:6]) or out[-600:].strip())
            later("seqload", "the sequencer under load with an FX route: pattern mode, a song's cue, the arp, pages (ColdFire)",
                  "sequencer under load (ColdFire)", [sq_cmd, sorted(EMU_ENV.items())], sq_body)

        # 6s. DIRECT JUMP (csrc/jump, docs/jump.md; scripts/emu_jump.py): the sequencer ticked
        # through stock's own ISR, a pattern cued with PTN + TRIG. Off: every tick's sequencer
        # state is stock's (same digest as the stock image's run). On (PTN + YES): the switch
        # within one step of the cue, and from the step after it every track goes on from its
        # own step in the playing pattern, wrapped by its new length (Elektron's rule; per
        # pattern, per track with lengths 5, 7, 3, and after a 12-step pattern's loop and a
        # half into a 16-step one); with equal lengths from PLAY, where stock plays that pattern
        # from PLAY. On, a cue through the sequencer's own cue routine (program changes,
        # chains, songs): stock's. The setting written to its sector, read back at power-on, NO turns
        # it off. v0.40 (owner: "works ~70% of the time", not when rapid-fired): 83 cues one after
        # another at every phase after the previous switch, pairs before one switch, PTN held
        # across two: each at the first step boundary, from where the pattern was (v0.39's code
        # fails 29). No fault anywhere
        if "jmp_on" in lay:
            jdir = work / "jump"
            jdir.mkdir(exist_ok=True)
            jruns = [("off", "pp", True), ("off", "pp", False), ("pc", "pp", False), ("on", "pp", False),
                     ("ref", "pp", True), ("on", "pt", False), ("ref", "pt", True), ("on", "odd", False),
                     ("persist", "pp", False), ("rapid", "pp", False)]
            jcmds = [[a.venv, "-u", "scripts/emu_jump.py", "--build", bdir, "--snapshot", snap, "--scenario", sc,
                      "--variant", var, "--png-dir", jdir / "screens", "--json", jdir / f"{sc}_{var}_{'stock' if st else 'build'}.json"]
                     + (["--stock"] if st else []) for sc, var, st in jruns]

            def jump_body(tdir):
                res = {}
                for (sc, var, st), cmd in zip(jruns, jcmds):
                    rc, out = run(f"jump {sc} {var} {'stock' if st else 'build'}", cmd, logs, env=EMU_ENV, trace=tdir)
                    got = re.findall(r"^emu_jump \w+: (\{.*\})$", out, re.M)
                    if not got:
                        return False, f"{sc}/{var}: no result (rc {rc}): {out[-600:]}"
                    res[(sc, var, st)] = json.loads(got[-1])
                    if rc != 0 or res[(sc, var, st)].get("faults"):
                        return False, f"{sc}/{var}: rc {rc}, faults {res[(sc, var, st)].get('faults')}"
                stock_off = res[("off", "pp", True)]["trace_digest"]
                why = []
                if res[("off", "pp", False)]["trace_digest"] != stock_off:
                    why.append("off: the sequencer's state differs from stock's")
                pc = res[("pc", "pp", False)]
                if pc["trace_digest"] != stock_off or pc["jmp"]["jmp_count"] != 0:
                    why.append("a cue not from the PTN view jumped")
                for var in ("pp", "pt", "odd"):
                    on, ref = res[("on", var, False)], res.get(("ref", var, True))
                    if on.get("on") != 1 or not on.get("sector_after_yes", "").startswith("444e3253"):
                        why.append(f"{var}: PTN + YES did not turn it on and write it")
                    sw = on.get("switch_global")
                    if sw is None or on["switch_after_cue_ticks"] > 6 or on["jmp"]["jmp_count"] != 1:
                        why.append(f"{var}: no switch within a step of the cue ({on.get('switch_after_cue_ticks')} ticks)")
                        continue
                    if not on.get("rule_ok"):
                        why.append(f"{var}: after the jump, steps {on.get('rule_bad')} do not go on from the playing pattern's")
                    if ref is not None:
                        after = [g for g in on["steps"] if int(g) > sw]
                        bad = [g for g in after if on["steps"][g] != ref["steps"].get(g)]
                        if bad or len(after) < 20:
                            why.append(f"{var}: after the jump, steps {bad[:4]} are not where stock plays that pattern")
                if not res[("persist", "pp", False)].get("ok"):
                    why.append("the setting did not persist (or wrote outside its sector)")
                rp = res[("rapid", "pp", False)]
                if not rp.get("ok"):
                    why.append(f"rapid fire: {rp.get('n_bad')} of {rp.get('cues')} cues not switched at the next "
                               f"boundary from where the pattern was, e.g. {rp.get('bad', [])[:2]}")
                on = res[("on", "pp", False)]
                return not why, ("; ".join(why) if why else
                                 f"off and a program-change cue: stock's state every tick; on: switched "
                                 f"{on['switch_after_cue_ticks']} tick(s) after the cue, start step {on['jmp']['jmp_last']}; "
                                 "every track goes on from its own step, wrapped by its new length (per pattern; per "
                                 "track, lengths 5, 7, 3; after a 12-step pattern's loop and a half, start "
                                 f"{res[('on', 'odd', False)]['jmp']['jmp_last']}), and from PLAY where stock plays it; "
                                 "the setting written, read back at power-on, turned off; v0.40: rapid fire, "
                                 f"{res[('rapid', 'pp', False)].get('cues')} cues at every phase after a switch "
                                 "(pairs, PTN held across two), each at the next boundary")
            later("jump", "DIRECT JUMP (ColdFire)", "DIRECT JUMP (ColdFire)", [*jcmds, sorted(EMU_ENV.items())], jump_body)

        # 6s. parameter slides (docs/slides.md, scripts/emu_slides.py): on the ColdFire, a trig's
        # locks applied as the frame ISR's note block applies them, then the real frame ISR every
        # frame: with SLIDE on, FILTER FREQ and FM TONE's FDBK ramp to the trig's locks over SLEN,
        # exact per frame, and land on them; a knob, a tempo change, a trigless lock, a retrig,
        # a new sound, a trig with no p-lock; the lock table's SAVE/LOAD and step clear. With
        # SLIDE off, and for every lock table, the same as stock 1.11 byte for byte: every frame's
        # smoother state and output arrays (the emulator's own EMAC, and the instrument's
        # arithmetic), what SAVE stores and LOAD restores, and stock skipping our records.
        # v0.40: copy and paste through the panel (track copy/clear/paste, trig copy/paste) carry
        # SLD/SLEN exactly as the track's stock lock beside them (both fail on v0.39's code)
        # v0.40 review (scripts/emu_slides_paths.py): every hooked paste site driven and counted --
        # shift right/left, track paste and its UNDO, page copy/paste and its UNDO, page autocopy
        # on lengthening -- each against the whole lock table; slot 80 (shift and autocopy treat
        # our records as stock's): the same routines with and without our records make the same
        # writes outside them, from the same memory, and never touch the sound; a track and a trig
        # paste on a nearly full lock table keep every stock lock (939cbc42 dropped two)
        # v0.40 (a user's report): a trig with a stock p-lock on a sample machine's SAMP (ONESHOT)
        # and on SLICE's SLCE, through stock's builder and applier and the real frame ISR (with
        # smp_mod_apply): the frame's word, played through the DSP's model, is exactly the locked
        # sample / slice, with the track's value on two others; unlocked trigs the track's (v0.39:
        # the lock was a scaled offset from the track's value)
        if "sl_smooth" in lay:
            sl_cmds = [[a.venv, "-u", "scripts/emu_slides.py", "--build", bdir, "--snapshot", snap,
                        "--json", work / f"slides-{k}.json",
                        *(["--stock"] if k == "stock" else ["--png-dir", work / "slides-png"])]
                       for k in ("build", "stock")]

            cutoff_cmd = [a.venv, "-u", "scripts/emu_v0647_locks.py", "--id", "BUG-03",
                          "--main", bdir / "section_3_MAIN_OS.bin", "--stock", work / "stock_section_3_MAIN_OS.bin",
                          "--snapshot", snap, "--layout", ROOT / "src/dnfw/mods/waverider_code.json",
                          "--json", work / "relative-cutoff.json", "--png-dir", work / "relative-cutoff-png"]

            def sl_body(tdir):
                outs = []
                for k, cmd in zip(("build", "stock"), sl_cmds):
                    rc, out = run(f"slides {k}", cmd, logs, env=EMU_ENV, trace=tdir)
                    if rc != 0 or "PASS" not in out.strip().splitlines()[-1]:
                        return False, f"{k}: " + out[-800:]
                    outs.append(json.loads((work / f"slides-{k}.json").read_text()))
                b, s = outs
                same = [k for k in ("off_shas_emac", "off_shas", "plain_stored_sha", "plain_loaded_sha",
                                    "ours_loaded_rest_sha") if b.get(k) != s.get(k)]
                if same or not s.get("stock_skips_ours"):
                    return False, f"differs from stock: {same or 'stock did not skip ids 200/201'}"
                fb, fs = b.get("trig2_frame"), s.get("trig2_frame")
                if not fb or not fs or len(bytes.fromhex(fs)) != 1024:
                    return False, "TRIG page 2: missing or incomplete OLED frame"
                if fb != fs:
                    return False, "TRIG page 2 differs from the stock OLED frame"
                rc, out = run("relative cutoff locks", cutoff_cmd, logs, env=EMU_ENV, trace=tdir)
                if rc != 0:
                    return False, out[-800:]
                return True, (f"SLIDE on: FREQ and FDBK ramp over {b['expected_ramp_frames']} frames "
                              f"(1 step at {b['tempo_word_after_isr'] / 120:g} BPM), exact, landing on the "
                              f"locks; {len(b['checks'])} checks; SLIDE off: {len(b['off_shas'])} frames' "
                              f"arrays and lock-table SAVE/LOAD identical to stock 1.11; TRIG page 2 matches stock "
                              f"pixel for pixel; E/F cannot create old slide locks. Existing projects' slides pass "
                              f"track, page and trig copy, paste and undo, shift, autocopy, and full-table checks. "
                              f"SAMP and SLCE locks play the selected sample and slice.")
            later("slides", "parameter slides (ColdFire)", "parameter slides (ColdFire)",
                  [*sl_cmds, cutoff_cmd, sorted(EMU_ENV.items())], sl_body)

        # v0.631 (docs/flex-removal.md): FLEX is out, as BOUNCE was in v0.48; this replaced v0.49's
        # flexcore with v0.48's bouncegone (three checks added) and kept that step's other checks
        # (SAMP never glides, the RECORDER's CHAN knob and FILE NAME keys, the Monomachine's TUNE).
        # v0.635: FLEX out whole: an old FLEX track LOADs as a ONESHOT, recorder trigs LOAD as nothing.
        # Always run: not keyed to a symbol, so it can never drop out unseen
        fg_js = work / "flexgone.json"
        fg_cmd = [a.venv, "-u", "scripts/emu_flexgone.py", "--build", bdir, "--snapshot", snap,
                  "--json", fg_js, "--png-dir", work / "flexgone"]

        def fg_body(tdir):
            rc, out = run("flex gone", fg_cmd, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0 or not last.startswith("PASS"):
                return False, out[-900:]
            return True, (f"{last[6:]}: an older project's FLEX track (type 17) LOADs through the stock "
                          f"converter as a ONESHOT, its values kept; played, its SAMP (a buffer's code) heard "
                          f"as set, nothing sent to the DSP; recorder trigs (id 202) LOAD as nothing, the slide "
                          f"beside them kept, saved again with no id 202; the LED site and the MUTE SRC site "
                          f"stock's; record 244's text stock's; FUNC + VOICE the plain RECORDER; SAMP past the "
                          f"slots heard as set, not settable past 127; SAMP never glides; CHAN, FILE NAME; the "
                          f"Monomachine's TUNE")
        later("flexgone", "FLEX out: an older project's FLEX track and recorder trigs (ColdFire)",
              "FLEX out: an older project's FLEX track and recorder trigs (ColdFire)",
              [fg_cmd, sorted(EMU_ENV.items())], fg_body)

        # v0.48 (owner, 2026-11-09): no text outside its place, every value of a control at one
        # place and size: the RECORDER in every state of its centre box and R.LEN through its values
        rx_js = work / "rectext.json"
        rx_cmd = [a.venv, "-u", "scripts/emu_rectext.py", "--build", bdir, "--snapshot", snap,
                  "--json", rx_js, "--png-dir", work / "rectext"]

        def rx_body(tdir):
            rc, out = run("recorder text", rx_cmd, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0 or not last.startswith("PASS"):
                return False, out[-900:]
            return True, (f"{last[6:]}: every centre-box message of the RECORDER inside its box (no "
                          f"pixel in the gutters, the border untouched), R.LEN's MAX and step counts on "
                          f"one line inside their column")
        later("rectext", "RECORDER text inside its places, every state and R.LEN value (ColdFire)",
              "RECORDER text inside its places, every state and R.LEN value (ColdFire)",
              [rx_cmd, sorted(EMU_ENV.items())], rx_body)

        # v0.48 (owner, 2026-11-09: "chromatic view is gone after REC grid mode ... i wish it
        # [persisted], across all tracks and machine types"). KEYBOARD's state is the long at
        # 0x42431a99 in this snapshot (the keyboard object's +56: 0x40047088 toggles it,
        # 0x4004702e sets it; found with --access). KEYBOARD on; RECORD (grid recording on):
        # off, as stock; RECORD again (off): on again (stock left it off); to track 2 (made an
        # ONESHOT) with TRK + [TRIG 3]: still on; RECORD twice there: on; KEYBOARD off; RECORD
        # twice: still off (nothing given back that was not taken)
        from dnfw.sampler import machines as SMk        # noqa: PLC0415
        KB = "mem:0x42431a99:4"
        kb_steps = ["wait:6", KB, "tap:18", "wait:8", KB, "tap:19", "wait:8", KB, "tap:19", "wait:8", KB,
                    f"poke:{0x4210C08C + 52 + 1163 * 2 + 0xDE:#x}:{SMk.TYPE_OF['ONESHOT']:02x}",
                    "press:16", "wait:2", "tap:27", "wait:2", "release:16", "wait:8", KB,
                    "tap:19", "wait:8", KB, "tap:19", "wait:8", KB,
                    "tap:18", "wait:8", KB, "tap:19", "wait:8", KB, "tap:19", "wait:8", KB, "png:end"]
        kb_js = work / "kbrec.json"
        kb_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                  "--snapshot", snap, "--steps", ",".join(kb_steps), "--png-dir", work / "kbrec", "--json", kb_js]
        KB_WANT = [0, 1, 0, 1, 1, 0, 1, 0, 0, 0]

        def kb_body(tdir):
            rc, out = run("keyboard rec", kb_cmd, logs, env=EMU_ENV, trace=tdir)
            if rc != 0 or not kb_js.exists():
                return False, out[-900:]
            got = [int(v, 16) for v in json.loads(kb_js.read_text())["memory"].values()]
            if got != KB_WANT:
                return False, f"KEYBOARD's word {got}, wanted {KB_WANT}"
            return True, ("KEYBOARD on; RECORD (grid recording): off as stock; RECORD again: on again; on "
                          "another track, an ONESHOT: still on, and through RECORD twice; KEYBOARD off: "
                          "RECORD twice leaves it off")
        later("kbrec", "KEYBOARD kept through grid recording (ColdFire)",
              "KEYBOARD kept through grid recording (ColdFire)", [kb_cmd, sorted(EMU_ENV.items())], kb_body)

        # v0.61: microtuning (csrc/sampler/tune.c, docs/microtuning.md). The frame: tn_retune on 16
        # voices (voice 15 of no track), POOLE ROD12 at ROOT D with every track tuned but track 4:
        # each tuned voice its pitch class's offset, track 4's and voice 15's NOTE words as they
        # were (the negative controls), and 12-TET on every track: nothing moved. The UI: KB SETUP
        # (FUNC + KEYBOARD) draws TUNE in its empty H slot; H turned tunes this track (JUST MAJOR,
        # then JUST MINOR), pushed opens TUNING; A, B, C, D there; YES on a factory tuning stays,
        # on USER 8 opens EDIT, whose B moves the note's cents; NO, NO closes; FUNC + YES copies
        # FROM in. And on the main page (KB SETUP closed) H and its push are stock's: nothing of
        # ours moves (the negative control)
        if "tn_retune" in lay:
            from dnfw.waverider import tunings as TUg     # noqa: PLC0415
            L = {n: lay[n] for n in ("tn_retune", "tn_set", "tn_mask", "tn_cur", "tn_root", "tn_ui", "tn_user", "tn_opens")}
            scratch, vt_va = 0x46A08000, 0x80005308
            vtrack = "".join(f"{v if v < 15 else 0xFF:08x}" for v in range(16))
            words = [((60 + v) << 8) | 0x10 for v in range(16)]
            nw = "0000" + "".join(f"{w:04x}" for w in words)
            M = lambda n, k=4: f"mem:{L[n]:#x}:{k}"                       # noqa: E731
            ts = ["wait:3", f"poke:{vt_va:#x}:{vtrack}"]
            from dnfw.sampler import machines as SMt     # noqa: PLC0415
            ty5 = 0x4210C08C + 52 + 1163 * 5 + 0xDE      # track 6's machine (the snapshot's kit)
            for tun, mask in ((9, 0xFFFF & ~(1 << 3)), (0, 0xFFFF)):
                ts += [f"call:{L['tn_set']:#x}:{tun}:2:{mask}", f"poke:{scratch:#x}:{nw}",
                       f"call:{L['tn_retune']:#x}:{scratch:#x}", f"mem:{scratch:#x}:34"]
            # track 6 made a SLICE track: its voice never retuned (the note picks the slice)
            ts += [f"mem:{ty5:#x}:1", f"poke:{ty5:#x}:{SMt.TYPE_OF['SLICE']:02x}",
                   f"call:{L['tn_set']:#x}:9:2:{0xFFFF & ~(1 << 3)}", f"poke:{scratch:#x}:{nw}",
                   f"call:{L['tn_retune']:#x}:{scratch:#x}", f"mem:{scratch:#x}:34"]
            ts += [f"call:{L['tn_set']:#x}:0:0:0"]
            # the negative control first: the main page, H turned and pushed
            ts += ["spin:7:4", "wait:3", "tap:48", "wait:3", M("tn_mask"), M("tn_ui"), "png:main_h"]
            ts += ["press:17", "tap:18", "release:17", "wait:6", "png:kb0",
                   "spin:7:2", "wait:3", M("tn_mask"), M("tn_cur"), "png:kb1",
                   "spin:7:2", "wait:3", M("tn_cur"),
                   "tap:48", "wait:3", M("tn_ui"), "png:tuning",
                   "spin:1:3", "wait:2", "spin:3:2", "wait:2", M("tn_root"), M("tn_mask"),
                   "tap:10", "wait:2", M("tn_ui"),
                   "spin:0:30", "wait:2", M("tn_cur"), "tap:10", "wait:2", M("tn_ui"), "png:edit",
                   "spin:1:4", "wait:2", M("tn_user", 192),
                   "spin:3:9", "wait:2", "press:17", "tap:10", "release:17", "wait:2", M("tn_user", 192), "png:edit2",
                   "tap:12", "wait:2", M("tn_ui"), "tap:12", "wait:3", M("tn_ui"), "png:closed"]
            tu_js = work / "tune.json"
            tu_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", ",".join(ts), "--png-dir", work / "tune", "--json", tu_js]

            def tu_body(tdir):
                rc, out = run("microtuning", tu_cmd, logs, env=EMU_ENV, trace=tdir)
                if rc != 0 or not tu_js.exists():
                    return False, out[-900:]
                r = json.loads(tu_js.read_text())
                mem = r["memory"]

                def seq(addr):
                    a_ = hex(addr)
                    ks = sorted((k for k in mem if k == a_ or k.startswith(a_ + "@")),
                                key=lambda k: int(k.split("@")[1]) if "@" in k else -1)
                    return [bytes.fromhex(mem[k]) for k in ks]
                frames = [list(struct.unpack(">17H", b))[1:] for b in seq(scratch)]
                i32s = {n: [struct.unpack(">i", b)[0] for b in seq(L[n])] for n in ("tn_mask", "tn_cur", "tn_root", "tn_ui")}
                users = [list(struct.unpack(">96h", b)) for b in seq(L["tn_user"])]
                pr = TUg.tenths(TUg.FACTORY[9][2])

                def want(skip):
                    o = []
                    for v, w in enumerate(words):
                        pc = ((w >> 8) - 2) % 12
                        n = pr[pc] * 256
                        f = (n + 500) // 1000 if n >= 0 else -((-n + 500) // 1000)
                        o.append(w if v == 15 or v in skip else max(0, min(0x7FFF, w + f)))
                    return o
                shots = {n: pathlib.Path(r["screens"][n]).read_bytes() if n in r["screens"] else b""
                         for n in ("main_h", "kb0", "kb1", "tuning", "edit", "edit2", "closed")}
                mk, cu, ui = i32s["tn_mask"], i32s["tn_cur"], i32s["tn_ui"]
                u8 = TUg.USER_SLOTS - 1                # USER 8
                facts = {
                    "POOLE ROD12 at ROOT D: each tuned voice its offset; track 4's and voice 15's as they were":
                        len(frames) == 3 and frames[0] == want({3}) and frames[0] != words,
                    "12-TET on every track: no NOTE word moved": len(frames) == 3 and frames[1] == words,
                    "a SLICE track's voice never retuned; the others as before":
                        len(frames) == 3 and frames[2] == [w if v == 5 else x for v, (w, x) in enumerate(zip(words, want({3})))]
                        and frames[2] != frames[0],
                    "the main page: H turned and pushed, nothing of ours moved (stock's)":
                        mk[:1] == [0] and ui[:1] == [0],
                    "KB SETUP: H tunes this track (JUST MAJOR, then JUST MINOR)":
                        mk[1:2] == [1] and cu[:2] == [1, 2],
                    "H pushed: TUNING; B ROOT D#, D ALL on": ui[1:2] == [1] and i32s["tn_root"] == [3] and mk[2:3] == [0xFFFF],
                    "YES on a factory tuning: TUNING stays; on USER 8: EDIT":
                        ui[2:4] == [1, 2] and cu[2:3] == [TUg.USER_SLOTS + len(TUg.FACTORY) - 1],
                    "EDIT: B moves the note's cents by whole cents; FUNC + YES copies FROM (POOLE ROD12) in":
                        len(users) == 2 and users[0][12 * u8] == 40
                        and users[1][12 * u8:12 * u8 + 12] == TUg.tenths(TUg.FACTORY[9][2]),
                    "NO back to TUNING, NO closes": ui[4:6] == [1, 0],
                    "the screens drawn, each its own": all(shots.values()) and len(set(shots.values())) == len(shots),
                }
                good = all(facts.values())
                return good, ("tn_retune tunes only tuned tracks' voices by their pitch class; KB SETUP's H and the "
                              "TUNING / EDIT pages work; H elsewhere is stock's" if good else
                              json.dumps({k: v for k, v in facts.items() if not v}) + f" frames={frames} i32={i32s} "
                              f"users={[u[84:96] for u in users]}")
            later("tune", "microtuning: KB SETUP's TUNE, the TUNING page, the frame's retune (ColdFire)",
                  "microtuning: KB SETUP's TUNE, the TUNING page, the frame's retune (ColdFire)",
                  [tu_cmd, sorted(EMU_ENV.items())], tu_body)

        # v0.61: each project's tuning record (scripts/emu_tune.py: power-on, a change written
        # after two seconds into its own sectors, LOAD / NEW / a power cycle, a corrupted copy, both
        # corrupted, another project's record refused, ERASE's lock, every write in its region)
        if "tn_poll" in lay:
            tr_syms = work / "tune_syms.json"
            tr_syms.write_text(json.dumps({k: v for k, v in lay.items() if k.startswith(("smp_", "tn_", "rt_", "rp_"))}))
            tr_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", f"link16:{tr_syms}:tune", "--png-dir", work / "tunerec"]

            def tr_body(tdir):
                rc, out = run("tuning record", tr_cmd, logs, env=EMU_ENV, trace=tdir)
                res = work / "tunerec" / "link16_tune.json"
                if rc != 0 or not res.exists():
                    return False, out[-900:]
                r = json.loads(res.read_text())
                facts = r.get("facts", {})
                good = bool(r.get("ok")) and len(facts) >= (15 if "rt_pat" in lay else 9) and all(facts.values())   # quasmod: 9
                return good, ("each project's tuning: written after two seconds into its own sectors, read on "
                              "LOAD and at power-on, reset by NEW, a corrupted copy falls back, another project's "
                              "refused, nothing written under ERASE's lock, every write in its region; v0.643, each "
                              "pattern's routes kept with the project (a block of its own), taken up when the pattern "
                              "playing changes, kept by SAVE AS, cleared by NEW, a corrupted copy falls back" if good else
                              json.dumps({k: v for k, v in facts.items() if not v})[:800] + f" writes={r.get('writes')}")
            later("tunerec", "microtuning: each project's tuning record (ColdFire)",
                  "microtuning: each project's tuning record (ColdFire)", [tr_cmd, sorted(EMU_ENV.items())], tr_body)

        # v0.62: the slice editor's requests (impbox; scripts/emu_slicefine.py, the +Drive and the
        # DSP played by Python): an edit goes to the DSP at once, from RAM (its changed words),
        # the +Drive 0.2 s after the knobs rest; FUNC + END lands on a zero crossing, the linked start with it
        # (END alone: no snap); ZOOM to a view of 128..255 frames, the view's own frames read and
        # drawn as the sample's lowest and highest per column (zoom 0: none read); a note on the
        # editor's track picks its slice (another track's, or SLCE fixed: nothing); NO keeps it all
        if "slc_live_sends" in lay:
            sf_syms = work / "slicefine_syms.json"
            sf_syms.write_text(json.dumps({k: v for k, v in lay.items() if k.startswith(("smp_", "slc_", "slm_", "wr_"))}))
            sf_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                      "--snapshot", snap, "--steps", f"link16:{sf_syms}:slicefine", "--png-dir", work / "slicefine"]

            def sf_body(tdir):
                rc, out = run("slice editor", sf_cmd, logs, env=EMU_ENV, trace=tdir)
                res = work / "slicefine" / "link16_slicefine.json"
                if rc != 0 or not res.exists():
                    return False, out[-900:]
                r = json.loads(res.read_text())
                facts = r.get("facts", {})
                required = {
                    "RC4 active read: hardware loading screen and persistent editor footer",
                    "T29 SLICES: same pitch, two accepted locks, table unchanged",
                    "T29 OLED: moving voice cursor, stale, idle and foreign voice controls",
                    "T29 long stereo: edit before the complete overview",
                    "RC4 FUNC + D snaps only the loop point to a source PCM zero crossing",
                    "RC4 real intervals: empty to whole, packed right halves, delete leftward and append into a gap",
                    "RC4 encoder D changes only the selected loop point; the actual DSP table and reopened slot match",
                    "RC4 deleting the last slice stays empty after save and reopen",
                    "RC4 imported 64-slice table: add at capacity preserves loops, last removal and refill are exact",
                    "RC4 overlapping FREE intervals and equal starts: midpoint inserted and selected in order, deletion persists",
                    "10 a recording: deep zoom to its last span with its own frames, medium view read, FUNC + END snaps",
                    "11 a finished read is reused at once; another slot's, or the slot changed, is read in full",
                    "12 END, START and LOOP turned come into view and stay in it; POS alone leaves them and edits nothing",
                    "14 the position bar shows the view the knobs set at once, before the waveform reaches it",
                }
                if missing := sorted(required.difference(facts)):
                    return False, f"Missing slice editor cases: {missing}"
                good = r.get("ok") is True and all(facts.values())
                return good, ("the slice editor: live edits to the DSP at once, the +Drive after the knobs rest, FUNC + END on a zero "
                              "crossing, the view's own frames at deep zoom, a played slice picked, the view's glide, held arrows, all kept" if good else
                              json.dumps({k: v for k, v in facts.items() if not v})[:600] + f" {r.get('detail')}"[:300])
            later("slicefine", "SLICE editor: live edits, zero-crossing snap, deep zoom, a played slice picked (ColdFire)",
                  "SLICE editor: live edits, zero-crossing snap, deep zoom, a played slice picked (ColdFire)",
                  [sf_cmd, [sha], sorted(EMU_ENV.items())], sf_body)

        # v0.48 (Error Kit): THRES on the coupled emulator (emu_coupled.py: the ColdFire and the
        # DSP together, block by block): a -34 dB tone on IN; THRES 30 (tick -45 dB) starts the
        # take on the ARM; THRES 110 holds it back, and turned to 30 while armed it starts
        th_js = work / "thres.json"
        th_cmd = [a.coupled_py, "-u", "scripts/emu_coupled_thres.py", "--build", a.build, "--stock", a.stock,
                  "--snapshot", snap, "--json", th_js]

        def th_body(tdir):
            rc, out = run("thres coupled", th_cmd, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0 or not last.startswith("PASS"):
                return False, out[-900:]
            return True, (f"{last[6:]}: on the ColdFire and the DSP together, a -34 dB tone on IN: THRES 30 (its "
                          f"tick at -45 dB) starts the take on the ARM; THRES 110 holds it back, and turned to 30 "
                          f"while armed, it starts without a new ARM")
        later("thres", "THRES on both processors (coupled)", "THRES on both processors (coupled)",
              [th_cmd, sorted(EMU_ENV.items())], th_body)

        # FR-02: keep stereo load and end-to-end identity independently reusable.
        st_syms = work / "fr02_stereo_syms.json"
        st_syms.write_text(json.dumps(lay))
        st_cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", ROOT, "--build", bdir,
                  "--snapshot", snap, "--steps", f"link16:{st_syms}:stereo", "--png-dir", work / "stload"]

        def st_body(tdir):
            rc, out = run("FR-02 stereo load", st_cmd, logs, env=EMU_ENV, trace=tdir)
            res = work / "stload" / "link16_stereo.json"
            if rc != 0 or not res.exists():
                return False, "FR-02: " + out[-900:]
            r = json.loads(res.read_text())
            grid_cases = r.get("transient_grid_cases", [])
            checked_slots = {trial.get("slot") for trial in grid_cases if trial.get("ok") is True}
            if r.get("transient_grid") is not True or not {2, 3, 4} <= checked_slots:
                return False, "Missing sparse, silent, short or boundary transient-grid pass"
            return r.get("ok") is True, "FR-02: " + json.dumps(r)[:900]
        later("stload", "FR-02 stereo load, analysis and editor frames (ColdFire)",
              "FR-02 stereo load, analysis and editor frames (ColdFire)",
              [st_cmd, [sha], sorted(EMU_ENV.items())], st_body)

        sr_js = {pl: work / f"stroute_{pl}.json" for pl in ("stereo", "L", "R")}
        sr_cmds = [[a.coupled_py, "-u", "scripts/emu_coupled_stereo.py", "--build", a.build,
                    "--stock", a.stock, "--snapshot", snap, "--pool", pl, "--json", sr_js[pl]]
                   for pl in ("stereo", "L", "R")]
        sr_cmp = [a.coupled_py, "-u", "scripts/emu_coupled_stereo.py", "--compare",
                  sr_js["stereo"], sr_js["L"], sr_js["R"]]

        def sr_body(tdir):
            pools = ("stereo", "L", "R")

            def one(i):
                return run(f"FR-02 stroute {pools[i]}", sr_cmds[i], logs, env=EMU_ENV, trace=tdir)

            trials = stereo_runs(one) if pair_stereo else (one(i) for i in range(3))
            for pl, (rc, out) in zip(pools, trials):
                if rc != 0 or not sr_js[pl].exists():
                    return False, "FR-02: " + out[-900:]
            rc, out = run("FR-02 stroute compare", sr_cmp, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            return rc == 0 and last.startswith("PASS"), "FR-02: " + out[-900:]
        later("stroute", "FR-02 stereo L/R identity through both processors (coupled)",
              "FR-02 stereo L/R identity through both processors (coupled)",
              [*sr_cmds, sr_cmp, sorted(EMU_ENV.items())], sr_body)

        # (v0.631: v0.49's coupled flex step is gone with FLEX; v0.635: v0.55's flexplay and v0.52's
        # FLEX MUTE SRC steps, keyed to symbols no build has had since v0.631, too: docs/flex-removal.md)

        # v0.48 (impbox, the owner: "exact dt2"): STRT, LEN, LOOP's fine records (fmt.c
        # smp_fine), on the ColdFire emulator: swapped in on ONESHOT/STRETCH/REPITCH (v0.48..v0.634 BOUNCE too),
        # every byte back on WaveTone, none on GRID/SLICE/WERP, a fresh machine's LEN 120.00
        fs_js = work / "fineswap.json"
        fs_cmd = [a.venv, "-u", "scripts/emu_fine_swap.py", "--build", a.build, "--snapshot", snap, "--json", fs_js]

        def fs_body(tdir):
            rc, out = run("fine swap", fs_cmd, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0:
                return False, "\n".join(l for l in out.splitlines() if l.startswith("FAIL"))[-900:] or out[-900:]
            return True, (f"{last}: STRT/LEN/LOOP carry FREQ's fine words while ONESHOT (all three), STRETCH or "
                          f"REPITCH (STRT, LEN) is the active track; every byte of the records and "
                          f"runtime entries back on WaveTone; none on GRID, SLICE, WERP; a fine STRT kept "
                          f"through track changes; a fresh machine's LEN at 120.00")
        later("fineswap", "STRT/LEN/LOOP fine records swapped in and out (ColdFire)",
              "STRT/LEN/LOOP fine records swapped in and out (ColdFire)", [fs_cmd, sorted(EMU_ENV.items())], fs_body)

        # ... and STRT's knob: every knob step with the inputs of one of stock FREQ's makes
        # the same change (emu_fine_knob.py over emu_encoder_trace.py)
        fk_js = work / "fineknob.json"
        fk_cmd = [a.venv, "-u", "scripts/emu_fine_knob.py", "--build", a.build, "--snapshot", snap, "--json", fk_js]

        def fk_body(tdir):
            rc, out = run("fine knob", fk_cmd, logs, env=EMU_ENV, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            if rc != 0 or not last.startswith("PASS"):
                return False, out[-900:]
            return True, last[6:]
        later("fineknob", "STRT's knob against stock's fine FREQ (ColdFire)",
              "STRT's knob against stock's fine FREQ (ColdFire)", [fk_cmd, sorted(EMU_ENV.items())], fk_body)

        wet_name = "Monomachine DTIM wet pitch, sample counts and instruction budget (SHARC)"
        wet_cmd = [sys.executable, "-u", "scripts/verify_dtim_wet.py", a.build.resolve(), work / "dtim-wet"]
        wet_env = {"DNFW_DIGIKIT_SHARC": str(pathlib.Path(a.digikit_sharc).resolve())}

        def wet_body(tdir):
            rc, out = run("dtim-wet", wet_cmd, logs, env=wet_env, trace=tdir)
            return rc == 0, out[-1800:]

        # Include the full input image digest explicitly. A stale pass from another image
        # may never stand in for executing its own loaded effect, even on a renamed file.
        later("dtim-wet", wet_name, wet_name, [wet_cmd, [sha, wet_env["DNFW_DIGIKIT_SHARC"]]], wet_body)

        native_name = "DTIM playback against the original Monomachine DSP"
        native_json = work / "dtim-native.json"
        native_cmd = [sys.executable, "-u", "scripts/verify_dtim_native.py",
                      "--build", a.build.resolve(), "--json", native_json]

        def native_body(tdir):
            rc, message = run("dtim-native", native_cmd, logs, env=wet_env, trace=tdir)
            if rc or not native_json.is_file():
                return False, message[-1800:]
            evidence = json.loads(native_json.read_text())
            cases = evidence.get("cases", {})
            required = {"narrow_turn", "wide_turn", "long_turn", "crossover_111",
                        "crossover_217", "crossover_227", "crossover_270"}
            reference = ROOT / "test/v0647_reference/dtim_native_motion.json"
            matches = (evidence.get("section7_sha256") == hashlib.sha256(sec7).hexdigest()
                       and evidence.get("reference_sha256") == hashlib.sha256(reference.read_bytes()).hexdigest()
                       == "6bb6c599b9cb409d86bfdc9313209770c2efe66ede594471644c88ed8ea69d7c"
                       and evidence.get("ok") is True and required <= cases.keys()
                       and all(row.get("ok") is True and row.get("checks")
                               and all(row["checks"].get(key) is True for key in ("native_time_and_mode", "rate", "motion", "wet_audio"))
                               for row in cases.values()))
            return matches, message[-1800:]

        later("dtim-native", native_name, native_name,
              [native_cmd, [sha, wet_env["DNFW_DIGIKIT_SHARC"]]], native_body)

        # 0.648-t10 (owner, 2026-12-07: "NEVER TOUCH DTIM or ALTER HOW IT SOUNDS"; "It used to be good
        # with what's on the GitHub build"): the candidate's own assembled effects routine renders 38
        # delay scenarios (types 12, 13 and 14) sample for sample as the published GitHub v0.648 image
        # did: every output word, the whole delay ring and every delay state word
        github_name = "Monomachine delay DSP sample-identical to GitHub v0.648 (SHARC)"
        github_json = work / "dtim-github.json"
        github_ref = ROOT / "test/v0648_reference/dtim_github_v0648.json"
        github_cmd = [a.sharc_py, "-u", "scripts/verify_dtim_github.py", "--build", a.build.resolve(),
                      "--json", github_json, "--jobs",
                      str(max(1, min(8, int(os.environ.get("DNFW_DTIM_JOBS", "3")))))]

        def github_body(tdir):
            rc, message = run("dtim-github", github_cmd, logs, env=wet_env, trace=tdir)
            if rc or not github_json.is_file():
                return False, message[-1800:]
            evidence = json.loads(github_json.read_text())
            reference = json.loads(github_ref.read_text())
            cases = evidence.get("cases", {})
            matches = (evidence.get("ok") is True and evidence.get("build_sha256") == sha
                       and evidence.get("section7_sha256") == hashlib.sha256(sec7).hexdigest()
                       and evidence.get("reference_sha256") == hashlib.sha256(github_ref.read_bytes()).hexdigest()
                       == "b0836e55ec7569be45aeecd594ecd8f711bc118828682a62e278f27870a36b87"
                       and len(cases) == 38 and set(cases) == set(reference["scenarios"])
                       and all(row.get("ok") is True and all(row.get("checks", {}).get(key) is True
                                                             for key in ("blocks", "output", "ring", "state"))
                               for row in cases.values()))
            return matches, message[-1800:]

        later("dtim-github", github_name, github_name,
              [github_cmd, [sha, wet_env["DNFW_DIGIKIT_SHARC"]]], github_body)


        # v0.647: real ColdFire control and sequencer paths.
        delay_js = work / "v0647-delayctrl.json"
        delay_cmd = [a.venv, "-u", "scripts/emu_v0647_delay_controls.py",
                     "--build", a.build, "--snapshot", snap, "--json", delay_js]

        def delay_body(tdir):
            rc, out = run("BUG-05 FR-03 delay controls", delay_cmd, logs, env=EMU_ENV, trace=tdir)
            if rc or not delay_js.exists():
                return False, "BUG-05 / FR-03: " + out[-1200:]
            report = json.loads(delay_js.read_text())
            facts = report.get("results", [])
            good = bool(facts) and not report.get("failed_ids") and all(x.get("passed") for x in facts)
            return good, "BUG-05 / FR-03: " + str(facts)[-1400:]
        later("delayctrl", "BUG-05 / FR-03 DTIM fine input and note divisions (ColdFire)",
              "BUG-05 / FR-03 DTIM fine input and note divisions (ColdFire)",
              [delay_cmd, sorted(EMU_ENV.items())], delay_body)

        grid_name = "GRID slice selection, playback boundaries and sample output (SHARC)"
        grid_report = work / "grid-dsp.json"
        grid_cmd = [sys.executable, "-u", "scripts/verify_grid_dsp.py",
                    "--build", a.build.resolve(), "--json", grid_report]

        def grid_body(tdir):
            rc, out = run("GRID DSP", grid_cmd, logs, env=wet_env, trace=tdir)
            if rc or not grid_report.is_file():
                return False, out[-1200:]
            report = json.loads(grid_report.read_text())
            cases = report.get("cases", {})
            required = {"four_grid_fixed_clamps", "last_slice_fixed", "last_slice_by_note",
                        "last_slice_forward_loop", "last_slice_reverse_loop", "five_minute_last_frame",
                        "largest_valid_directory_length", "short_final_slice", "slice_machine_shared_endpoint"}
            return (report.get("ok") is True and required <= cases.keys()
                    and all(row.get("checks") and all(row["checks"].values()) for row in cases.values())
                    and report.get("source_section7_sha256") == hashlib.sha256(sec7).hexdigest()), out[-1200:]

        later("grid-dsp", grid_name, grid_name, [grid_cmd, [sha, wet_env["DNFW_DIGIKIT_SHARC"]]], grid_body)

        gestures_name = "PAGE looping and trig parameter locks through the panel (ColdFire)"
        gestures_dir = work / "grid-gestures"
        gestures_cmd = [ui_python, "-u", "scripts/emu_grid_gestures.py", "--sections", bdir,
                        "--stock-sections", os.environ["DT2_SECTIONS"], "--snapshot", snap,
                        "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--out", gestures_dir]

        def gestures_body(tdir):
            rc, out = run("PAGE and trig gestures", gestures_cmd, logs, env=ui_env, trace=tdir)
            report_file = gestures_dir / "summary.json"
            if rc or not report_file.is_file():
                return False, out[-1200:]
            report = json.loads(report_file.read_text())
            main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
            required = ("page_loops", "oneshot-start", "stock-filter-cutoff")
            return (report.get("passed") is True and all(report.get(name) for name in required)
                    and report.get("section3_sha256") == main_hash), out[-1200:]

        later("grid-gestures", gestures_name, gestures_name, [gestures_cmd, [sha], sorted(ui_env.items())], gestures_body)

        src_turns_name = "Digitakt SRC encoder response and REPITCH parameters (ColdFire)"
        src_turns_dir = work / "digitakt-src-turns"
        src_turns_cmd = [ui_python, "-u", "scripts/emu_digitakt_src_turns.py",
                         "--stock", work / "stock_section_3_MAIN_OS.bin", "--main", bdir / "section_3_MAIN_OS.bin",
                         "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--snapshot", snap, "--out", src_turns_dir]

        def src_turns_body(tdir):
            rc, out = run("Digitakt SRC turns", src_turns_cmd, logs, env=ui_env, trace=tdir)
            report_file = src_turns_dir / "src-turns.json"
            if rc or not report_file.is_file():
                return False, out[-1200:]
            report = json.loads(report_file.read_text())
            main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
            checks = report.get("checks", {})
            machines = ("ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE")
            all_pages = all(any(key.startswith(f"{machine} SRC {page} ") for key in checks)
                            for machine in machines for page in (1, 2))
            return (report.get("passed") is True and all_pages and all(checks.values())
                    and report.get("main_sha256") == main_hash), out[-1200:]

        later("digitakt-src-turns", src_turns_name, src_turns_name,
              [src_turns_cmd, [sha], sorted(ui_env.items())], src_turns_body)

        sttoggle_name = "FUNC + D: a sample track's STEREO / MONO, only on its SRC page (ColdFire)"
        sttoggle_dir = work / "sttoggle"
        sttoggle_cmd = [ui_python, "-u", "scripts/emu_stereo_toggle.py",
                        "--stock", work / "stock_section_3_MAIN_OS.bin", "--main", bdir / "section_3_MAIN_OS.bin",
                        "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--snapshot", snap, "--out", sttoggle_dir]

        def sttoggle_body(tdir):
            rc, out = run("STEREO-MONO toggle", sttoggle_cmd, logs, env=ui_env, trace=tdir)
            report_file = sttoggle_dir / "stereo-toggle.json"
            if rc or not report_file.is_file():
                return False, out[-1200:]
            report = json.loads(report_file.read_text())
            main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
            checks = report.get("checks", {})
            return (report.get("passed") is True and len(checks) >= 11 and all(checks.values())
                    and report.get("main_sha256") == main_hash), out[-1200:]

        later("sttoggle", sttoggle_name, sttoggle_name, [sttoggle_cmd, [sha], sorted(ui_env.items())], sttoggle_body)

        t8_encoder_dir = work / "t8-encoders"
        t8_encoder_cmd = [ui_python, "-u", "scripts/emu_t8_encoders.py",
                          "--stock", work / "stock_section_3_MAIN_OS.bin", "--main", bdir / "section_3_MAIN_OS.bin",
                          "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--snapshot", snap,
                          "--out", t8_encoder_dir]

        def t8_encoder_body(tdir):
            rc, out = run("T8 encoder regression", t8_encoder_cmd, logs, env=ui_env, trace=tdir)
            path = t8_encoder_dir / "encoders.json"
            if rc or not path.is_file():
                return False, out[-1600:]
            report = json.loads(path.read_text())
            checks = report.get("checks", {})
            good = (report.get("ok") is True and report.get("faults") == 0
                    and report.get("main_sha256") == hashlib.sha256(sec3).hexdigest()
                    and report.get("casecounts") == {"total": 65, "passed": 65}
                    and len(checks) == 65 and all(v is True for v in checks.values()))
            return good, out[-1600:] if not good else "65 checks: all six sampler PLAY controls plus native A-H packets; zero CPU faults"

        later("t8-encoders", dict(EMU)["t8-encoders"], "T8 encoders",
              [t8_encoder_cmd, [sha], sorted(ui_env.items())], t8_encoder_body)

        t8_dcut_dir = work / "t8-dcut"
        t8_dcut_cmd = ["bash", "scripts/emulib/run_emac_checked.sh", "--results", work / "t8-dcut-emac",
                       ui_python, "-u", "scripts/emu_t8_dcut.py",
                       "--stock", work / "stock_section_3_MAIN_OS.bin", "--main", bdir / "section_3_MAIN_OS.bin",
                       "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--snapshot", snap, "--out", t8_dcut_dir]

        t8_dcut_record_cmds = {}
        for record_range in ("LP", "HP"):
            record_json = t8_dcut_dir / f"live-record-{record_range}.json"
            record_cmd = ["bash", "scripts/emulib/run_emac_checked.sh", "--results", work / f"t8-dcut-record-{record_range}-emac",
                          ui_python, "-u", "scripts/emu_t8_dcut_record.py", "--build", a.build, "--stock", a.stock,
                          "--snapshot", snap, "--json", record_json]
            if record_range == "LP":
                record_cmd.append("--low-control")
            t8_dcut_record_cmds[record_range] = (record_cmd, record_json)

        def t8_dcut_body(tdir):
            rc, out = run("T8 D CUT panel", t8_dcut_cmd, logs, env=ui_env, trace=tdir)
            path = t8_dcut_dir / "result.json"
            if rc or not path.is_file():
                return False, out[-1600:]
            report = json.loads(path.read_text())
            turns, held = report.get("turns", []), report.get("held", [])
            multi = report.get("multiple_held", {})
            before, after = multi.get("before", []), multi.get("after", [])
            good = (report.get("ok") is True and report.get("faults") == 0
                    and report.get("main_sha256") == hashlib.sha256(sec3).hexdigest()
                    and report.get("labels") == {"0": "-127", "127": "0", "128": "+1", "254": "+127"}
                    and report.get("native_getter") == [[v, v if v != 0xffff else 0xffffffff]
                                                         for v in (0, 0x7f00, 0x8000, 0xc800, 0xfe00, 0xffff)]
                    and len(turns) == 36
                    and all((r["after"] - r["before"]) * r["delta"] >= 0 for r in turns)
                    and any(r["after"] > 0x7f00 for r in turns) and any(r["after"] < 0x7f00 for r in turns)
                    and len(held) == 2 and 0x7f00 < held[1] < held[0]
                    and before == [held[1], 0xfe00] and len(after) == 2
                    and all(0x7f00 < b < a for a, b in zip(before, after))
                    and before[0] - after[0] == before[1] - after[1]
                    and report.get("saved_locks") == after
                    and report.get("native_loader") == [[0x7fff, 0x7fff], [0x8000, 0x8000],
                                                           [0xfe00, 0xfe00], [0xfe01, 0xffff],
                                                           [0xfffe, 0xffff], [0xffff, 0xffff]]
                    and report.get("neighbor_slots_preserved") == [77, 79]
                    and report.get("saved_lp") == 0x1800)
            from t8_dcut_validation import validate_native_reports
            try:
                validate_native_reports(report, stock_main_sha256=hashlib.sha256(stock3).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid DCUT modulation/smoothing evidence: {error}"
            if not good:
                return False, out[-1600:]
            recordings = {}
            for record_range, (record_cmd, record_json) in t8_dcut_record_cmds.items():
                rc, record_out = run(f"T8 D CUT {record_range} live recording", record_cmd, logs, env=ui_env, trace=tdir)
                if rc or not record_json.is_file():
                    return False, record_out[-1600:]
                recordings[record_range] = json.loads(record_json.read_text())
            from t8_dcut_validation import validate_recordings
            try:
                validate_recordings(recordings, main_sha256=hashlib.sha256(sec3).hexdigest())
            except (ValueError, TypeError, KeyError) as error:
                return False, f"invalid DCUT recorded playback evidence: {error}"
            return True, "panel/locks/save-load; 18,243 modulation and 9,600 eligibility cases; native smoothing; LP/HP live-record replay and routed carrier context"

        later("t8-dcut", dict(EMU)["t8-dcut"], "T8 D CUT panel",
              [t8_dcut_cmd, *[cmd for cmd, _ in t8_dcut_record_cmds.values()], [sha], sorted(ui_env.items())], t8_dcut_body)

        sampler_display_cmd = [ui_python, "-u", "scripts/emu_sampler_display.py", "--sections", bdir,
                               "--stock-sections", os.environ["DT2_SECTIONS"], "--snapshot", snap,
                               "--out", work / "sampler-display", "--layout", ROOT / "src/dnfw/mods/waverider_code.json"]

        def sampler_display_body(tdir):
            rc, output = run("sampler display", sampler_display_cmd, logs, env=ui_env, trace=tdir)
            manifest = work / "sampler-display" / "manifest.json"
            if rc or not manifest.is_file():
                return False, output[-1200:]
            report = json.loads(manifest.read_text())
            main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
            if report.get("passed") is not True or report.get("section3_sha256") != main_hash:
                return False, "Missing display pass on this image"
            machines = {frame["machine"] for frame in report["frames"]}
            if machines != {"ONESHOT", "WERP", "STRETCH", "REPITCH", "SLICE", "GRID"}:
                return False, f"Incomplete SRC display coverage: {sorted(machines)}"
            if not report.get("last_slice_end") or not report.get("last_slice_end_file"):   # Eugene 2026-12-18
                return False, "Missing the SRC page's last slice end line checks"
            if not report.get("scan_wait"):                 # Eugene 2026-12-18: the DT2's line before the scan
                return False, "Missing the SRC page's line-before-the-scan check"
            reference = report.get("slice_reference", {})
            if (any(reference.get(tag) != tag for tag in ("footer", "linked", "free"))
                    or reference.get("opening_position") != 0
                    or any(type(reference.get(tag)) is not int
                           for tag in ("start_position", "end_position", "loop_position"))):
                return False, "Missing hardware editor header and footer checks"
            gestures = {
                "empty", "empty-again", "full-1-of-1", "remove-first", "remove-select-left",
                "split-select-right", "append-in-gap", "shorten-3-of-3",
                *(f"split-{i}-of-{i}" for i in range(2, 8)),
                *(f"delete-{i}-of-{i}" for i in range(3, 7)),
                *(f"append-{i}-of-{i}" for i in range(4, 7)),
                *(f"delete-through-{i}" for i in range(6)),
            }
            if missing := sorted(gestures.difference(report.get("slice_structure", []))):
                return False, f"Missing physical slice edit gestures: {missing}"
            sequencer = report.get("sequencer_trigs", {})
            for state in ("src", "menu", "loading", "editor"):
                trial = sequencer.get(state, {})
                operations = [(step.get("step"), step.get("placed")) for step in trial.get("steps", [])]
                if (operations != [(2, True), (9, True), (16, True), (16, False), (9, False), (2, False)]
                        or trial.get("page_loop_roundtrip") is not True
                        or trial.get("preserved_locks_and_length") is not True):
                    return False, f"Missing sequencer TRIG and PAGE regression pass in {state}"
            return True, output[-1200:]

        later("samplerdisplay", "Digitakt machine SRC pages and stereo slice editor (ColdFire)",
              "Digitakt machine SRC pages and stereo slice editor (ColdFire)",
              [sampler_display_cmd, [sha], sorted(ui_env.items())], sampler_display_body)

        sample_ui_cmd = [ui_python, "-u", "scripts/emu_sample_badge_browser.py", "--build", bdir,
                         "--snapshot", snap, "--out", work / "sample-ui"]

        def sample_ui_body(tdir):
            rc, output = run("sample UI", sample_ui_cmd, logs, env=ui_env, trace=tdir)
            return rc == 0, output[-1200:]

        later("sample-ui", "sample transpose badge and file preview actions (ColdFire)",
              "sample transpose badge and file preview actions (ColdFire)",
              [sample_ui_cmd, sorted(ui_env.items())], sample_ui_body)

        picker_out = work / "sample-picker"
        picker_cmd = [ui_python, "-u", "scripts/emu_sample_picker_flow.py", "--build", bdir,
                      "--snapshot", snap, "--out", picker_out]

        def picker_body(tdir):
            rc, output = run("sample picker", picker_cmd, logs, env=ui_env, trace=tdir)
            if rc:
                return False, output[-1200:]
            main_hash = hashlib.sha256((bdir / "section_3_MAIN_OS.bin").read_bytes()).hexdigest()
            required = {
                "picker-flow": (
                    "two nonadjacent marked files copied into separate pool slots",
                    "YES marks the highlighted RAM sample and advances one row",
                    "held A waits for 400 ms before selecting",
                    "first A hold selects one row and waits 80 ms to repeat",
                    "A release stops repeated selection immediately",
                    "pushed A turn pages without marking on hold or release",
                    "+Drive YES 3 advances and retains preceding marks",
                    "A hold at the final file marks it once and never wraps",
                ),
                "picker-empty": ("requested slot PCM copied into the project pool",),
            }
            for flow, checks in required.items():
                trace_file = picker_out / flow / "trace.json"
                if not trace_file.is_file():
                    return False, f"{flow} did not produce its trace"
                report = json.loads(trace_file.read_text())
                if (report.get("passed") is not True or report.get("faults") != 0
                        or report.get("main_sha256") != main_hash):
                    return False, f"{flow} lacks a fault-free pass on this image"
                for check in checks:
                    if report.get("checks", {}).get(check) is not True:
                        return False, f"{flow} did not pass: {check}"
            return True, output[-1200:]

        later("sample-picker", "bank A sample picker, held trigs and multi-select manager through the panel (ColdFire)",
              "sample picker", [picker_cmd, [sha], sorted(ui_env.items())], picker_body)

        playback_json = work / "dtimplay.json"
        calibration = work / "dtim-emac"
        wrapper = "scripts/emulib/run_emac_checked.sh"
        emulator = ["bash", wrapper, "--results", calibration, a.venv]
        def isolated_emulator(step):
            return ["bash", wrapper, "--results", work / (step + "-checked-emac"), a.venv]

        playback_cmd = [*isolated_emulator("dtimplay"), "-u", "scripts/emu_dtim_lock_playback.py", "--build", a.build,
                        "--stock", a.stock, "--snapshot", snap, "--json", playback_json]
        calibration_key = []
        if any(wanted(sid) for sid in ("dtimplay", "live-record", "slice-length-panel", "dtim-control-audio", "t8-dcut-frame",
                                       "plock-detents", "fx-level", "slicemode")):
            # Reproduce the calibration in each fresh work directory before looking for
            # a reusable playback. The Linux wrapper also compiles and tests its EMAC
            # correction here. Changed outputs or wrapper code invalidate the pass.
            rc, result = run("DTIM emulator calibration", [*emulator, "-c", "pass"], logs, env=EMU_ENV)
            if rc:
                gate("ColdFire emulator calibration", False, result[-1200:])
            try:
                inputs = [ROOT / wrapper, HERE / "emulib/emac_vectors.py", HERE / "emulib/coldfire_emac.c",
                          calibration / "native.json"]
                inputs.extend(path for path in sorted(calibration.iterdir()) if path.name != "native.json")
                calibration_key = [sha, *[f"{p.name}={hashlib.sha256(p.read_bytes()).hexdigest()}" for p in inputs]]
            except OSError as e:                # 0.648-t13 (KEEP_GOING): its steps then fail on their own
                if not rc:
                    raise
                calibration_key = [sha, f"calibration failed: {e}"]

        t8_frame_json = work / "t8-dcut-frame.json"
        t8_frame_cmd = [*isolated_emulator("dcut-frame"), "-u", "scripts/emu_t8_dcut_frames.py", "--build", a.build,
                        "--stock", a.stock, "--snapshot", snap, "--json", t8_frame_json]

        def t8_frame_body(tdir):
            rc, out = run("T8 D CUT outbound frame", t8_frame_cmd, logs, env=EMU_ENV, trace=tdir)
            if rc or not t8_frame_json.is_file():
                return False, out[-1600:]
            report = json.loads(t8_frame_json.read_text())
            good = (report.get("ok") is True and report.get("faults") == [] and not report.get("halt")
                    and report.get("main_sha256") == hashlib.sha256(sec3).hexdigest()
                    and report.get("seen", {}).get("51200") == 51200
                    and report.get("seen", {}).get("6144") == 6144)
            return good, out[-1600:] if not good else "LP and HP words both preserved through actual voice allocation and outbound DSP frames"

        later("t8-dcut-frame", dict(EMU)["t8-dcut-frame"], "T8 D CUT frame",
              [t8_frame_cmd, calibration_key, sorted(EMU_ENV.items())], t8_frame_body)

        def playback_body(tdir):
            rc, out = run("BUG-05 DTIM playback", playback_cmd, logs, env=EMU_ENV, trace=tdir)
            if rc or not playback_json.exists():
                return False, out[-1200:]
            report = json.loads(playback_json.read_text())
            return report.get("passed") is True, out[-1200:]
        later("dtimplay", "BUG-05 microtimed DTIM lock playback (ColdFire)", "BUG-05 playback",
              [playback_cmd, sorted(EMU_ENV.items()), calibration_key], playback_body)

        from emulib.live_record_machine import verify_report as verify_live_report
        live_report = work / "live-record.json"
        live_cmd = [*isolated_emulator("live"), "-u", "scripts/emu_live_record.py", "--build", a.build.resolve(),
                    "--stock", a.stock.resolve(), "--snapshot", snap, "--json", live_report,
                    "--jobs", os.environ.get("DNFW_LIVE_RECORD_JOBS", "1")]
        live_name = "live recording of notes and parameter locks across machines (ColdFire)"
        live_env = {**EMU_ENV, "PYTHONPATH": os.pathsep.join(filter(None, (
            str(ROOT / "src"), os.environ.get("PYTHONPATH"))))}

        def live_body(tdir):
            rc, message = run("live-record", live_cmd, logs, env=live_env, trace=tdir)
            if rc or not live_report.is_file():
                return False, message[-1200:] or "Missing live-record emulator report"
            try:
                report = json.loads(live_report.read_text())
                verify_live_report(report, sha, hashlib.sha256(sec3).hexdigest())
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                return False, f"Invalid live recording evidence: {exc}"
            return True, f"{len(report['cases'])} machine and keyboard cases, automation, MIDI and FX passed"

        later("live-record", live_name, live_name, [live_cmd, calibration_key, sorted(live_env.items())], live_body)

        # 0.648-t12 (owner, 2026-12-07: "I can't parameter-lock samples selection in the Digitakt
        # engines"): on each of the six sample machines, through the panel, SAMP (D on SRC) turned
        # outside recording moves the track's SAMP and stores no lock; in LIVE RECORDING (REC + PLAY)
        # turned on step 1, then step 2, to two samples: each step's lock is its sample, the second
        # turn leaves the first; STOP keeps them; PLAY sends each step's voice its locked sample
        # (step 1's differs from the track's SAMP). T11 stored no lock (record flag 0).
        samp_live_json = work / "samp-live-lock.json"
        samp_live_cmd = [a.venv, "-u", "scripts/emu_samp_live_lock.py", "--build", a.build.resolve(),
                         "--stock", a.stock.resolve(), "--snapshot", snap, "--json", samp_live_json,
                         "--jobs", os.environ.get("DNFW_LIVE_RECORD_JOBS", "1")]
        samp_live_name = dict(EMU)["samp-live-lock"]

        def samp_live_body(tdir):
            rc, message = run("samp-live-lock", samp_live_cmd, logs, env=live_env, trace=tdir)
            if rc or not samp_live_json.is_file():
                return False, message[-1200:] or "Missing SAMP live-lock report"
            report = json.loads(samp_live_json.read_text())
            cases = report.get("cases", [])
            good = (report.get("passed") is True and report.get("image_sha256") == sha
                    and report.get("main_sha256") == hashlib.sha256(sec3).hexdigest()
                    and [c.get("machine") for c in cases] == ["ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE"]
                    and all(c.get("passed") is True and len(c.get("recorded", {})) == 2
                            and len(set(c["recorded"].values())) == 2
                            and c.get("track_samp") == 5 and 5 not in c["recorded"].values()
                            and set(c.get("played", {})) == set(c["recorded"]) == {"1", "2"}
                            and all(c["played"][step].get("sample") == value for step, value in c["recorded"].items())
                            and set(c.get("played_after_reload", {})) == {"1", "2"}
                            and all(c["played_after_reload"][step].get("sample") == value
                                    for step, value in c["recorded"].items())
                            and c.get("idle", {}).get("locks") == {} for c in cases))
            return good, ("six sample machines: SAMP turned in LIVE RECORDING locked on its step, two steps, "
                          "both played before and after lock-table reload over a third base sample, no idle lock"
                          if good else message[-1200:])

        later("samp-live-lock", samp_live_name, samp_live_name, [samp_live_cmd, sorted(live_env.items())], samp_live_body)

        slice_dsp_name = "SLICE length and note wrapping through rendered sample output (SHARC)"
        slice_dsp_json = work / "slice-length-dsp.json"
        slice_dsp_cmd = [sys.executable, "-u", "scripts/verify_slice_length.py",
                         "--build", a.build.resolve(), "--json", slice_dsp_json]

        def slice_dsp_body(tdir):
            rc, message = run("slice-length-dsp", slice_dsp_cmd, logs, env=wet_env, trace=tdir)
            if rc or not slice_dsp_json.is_file():
                return False, message[-1600:]
            evidence = json.loads(slice_dsp_json.read_text())
            facts = evidence.get("cases", {})
            required = {"fixed_one", "fixed_three", "fixed_six", "fixed_clamp", "note_first",
                        "note_wrap_one", "note_wrap_three", "note_wrap_six", "note_after_wrap",
                        "note_below_base", "note_wrap_eight_slices", "middle_c_eight_slices",
                        "middle_c_four_slices", "middle_c_nine_slices", "multiple_wraps",
                        "negative_wrap_uneven", "zero_slices_play_whole_sample"}
            valid = (evidence.get("source_section7_sha256") == hashlib.sha256(sec7).hexdigest()
                     and evidence.get("ok") is True and required <= facts.keys()
                     and all(case.get("checks") == {"bounds": True, "ordered_pcm": True, "stops": True}
                             for case in facts.values()))
            return valid, f"{len(facts)} cases of stored slice boundaries, ordered audio and silence after end"

        later("slice-length-dsp", slice_dsp_name, slice_dsp_name,
              [slice_dsp_cmd, [sha, wet_env["DNFW_DIGIKIT_SHARC"]]], slice_dsp_body)

        slice_panel_name = "slice count on manual and sequenced note-on frames (ColdFire)"
        slice_panel_json = work / "slice-length-panel.json"
        slice_panel_cmd = [*isolated_emulator("slice-panel"), "-u", "scripts/verify_slice_length_panel.py",
                           "--build", bdir, "--stock", a.stock.resolve(), "--snapshot", snap,
                           "--layout", ROOT / "src/dnfw/mods/waverider_code.json",
                           "--machine", "SLICE", "--machine", "GRID", "--json", slice_panel_json]

        def slice_panel_body(tdir):
            rc, message = run("slice-length-panel", slice_panel_cmd, logs, env=live_env, trace=tdir)
            if rc or not slice_panel_json.is_file():
                return False, message[-2000:]
            evidence = json.loads(slice_panel_json.read_text())
            cases = evidence.get("cases", {})
            if evidence.get("ok") is not True or set(cases) != {"SLICE", "GRID"}:
                return False, "Required panel playback results are missing"
            for case in cases.values():
                manual = case.get("manual", [])
                sequence = case.get("sequencer", [])
                locks = case.get("locks", [])
                if (case.get("main_sha256") != hashlib.sha256(sec3).hexdigest()
                        or case.get("ok") is not True or case["faults"] or case["halt"]
                        or [row["length"] for row in manual] != [1, 3, 6, 1]
                        or not all(row["hits"] and all(hit["wire"] == (row["length"] - 1) << 9 for hit in row["hits"])
                                   for row in manual)
                        or len(sequence) < 3 or {hit["step"] for hit in sequence} != {0, 1}
                        or [(value >> 9) + 1 for value in locks] != [3, 6]
                        or not all(hit["wire"] == locks[hit["step"]] for hit in sequence)):
                    return False, "Panel or sequencer frame did not carry the chosen slice count"
            return True, "Immediate track trigs and sequenced slice-length locks matched"

        later("slice-length-panel", slice_panel_name, slice_panel_name,
              [slice_panel_cmd, calibration_key, sorted(live_env.items())], slice_panel_body)

        # 0.648-t27 (owner, 2026-12-13: "works exactly like a digitakt 2's slice trig mode"): TRIG MODE SLICES on a
        # GRID and a SLICE track through the panel, the audio ISR's note-on frames and the sequencer: the menu's fifth
        # entry, each key's slice, keys past the last slice silent, PAGE in sixteens with its wrap, a held key, the
        # lights slm_leds writes, an FM track left as TRACKS, and LIVE RECORDING (new trigs early and late, overdub
        # over locked trigs, two keys in a step, the next loop's overdub) storing SLCE locks that play back. Two
        # negative controls (the voice and the recorder hooks made a bare rts) must each be caught.
        from emulib.slice_mode_verify import verify_report as verify_slicemode
        slicemode_name = dict(EMU)["slicemode"]
        slicemode_json = work / "slicemode.json"
        slicemode_cmd = [*isolated_emulator("slicemode"), "-u", "scripts/emu_slice_mode.py", "--build", a.build.resolve(),
                         "--stock", a.stock.resolve(), "--snapshot", snap,
                         "--layout", ROOT / "src/dnfw/mods/waverider_code.json", "--json", slicemode_json,
                         "--control", "voice", "--control", "rec"]

        def slicemode_body(tdir):
            rc, message = run("slicemode", slicemode_cmd, logs, env=live_env, trace=tdir)
            if rc or not slicemode_json.is_file():
                return False, message[-2000:]
            try:
                n = verify_slicemode(json.loads(slicemode_json.read_text()), sha, hashlib.sha256(sec3).hexdigest())
            except (KeyError, TypeError, ValueError) as exc:
                return False, f"SLICES evidence: {exc}"
            return True, f"{n} facts on this image; the voice and recorder controls both caught"

        later("slicemode", slicemode_name, "T28 SLICES trig mode",
              [slicemode_cmd, calibration_key, sorted(live_env.items())], slicemode_body)

        control_audio_name = "DTIM from physical encoder through sequencer and rendered audio"
        control_audio_json = work / "dtim-control-audio.json"
        # 0.648-t13: this script imports numpy (its rendered-audio checks), which the digikit venv the other
        # emulator steps use does not have: on the gatekit bench it stopped at `import numpy` (T13's run, its
        # first on that bench; T6's pass was reused from a run elsewhere). It runs as the T8 FX-frame steps do:
        # the same EMAC-checked wrapper, with the bench's UI interpreter (DNFW_UI_PYTHON, numpy and Pillow) and
        # the UI path (src, scripts, digikit and its emulator packages), plus the SHARC digikit (wet_env).
        # The script, its arguments and its checks are unchanged.
        control_audio_cmd = ["bash", wrapper, "--results", work / "dtim-control-audio-emac", ui_python,
                             "-u", "scripts/verify_dtim_control_audio.py",
                             "--build", a.build.resolve(), "--stock", a.stock.resolve(),
                             "--snapshot", snap, "--layout", ROOT / "src/dnfw/mods/waverider_code.json",
                             "--json", control_audio_json]
        control_audio_env = {**ui_env, **wet_env}

        def control_audio_body(tdir):
            rc, message = run("dtim-control-audio", control_audio_cmd, logs, env=control_audio_env, trace=tdir)
            if rc or not control_audio_json.is_file():
                return False, message[-1800:]
            evidence = json.loads(control_audio_json.read_text())
            cases = evidence.get("cases", [])
            checks = {"panel": ("both_knob_directions", "native_control_interval", "native_quarter_steps"),
                      "dsp": ("original_delay_targets", "wet_signal", "wet_bend_both_ways", "wet_pitch")}
            matches = (evidence.get("ok") is True and evidence.get("build_sha256") == sha
                       and len(cases) == 3 and {row.get("kind") for row in cases} == {12, 13, 14}
                       and all(row.get("ok") is True and (row.get("trig_mask", 0) & (1 << row["voice"]))
                               and all(row.get(domain, {}).get("checks", {}).get(key) is True
                                       for domain, keys in checks.items() for key in keys)
                               for row in cases))
            return matches, message[-1800:]

        later("dtim-control-audio", control_audio_name, control_audio_name,
              [control_audio_cmd, [sha], sorted(control_audio_env.items()), calibration_key], control_audio_body)

        # 0.648-t18 (owner, 2026-12-11: "Ensure encoder detent accuracy when parameter locking as well"; "do that in
        # the final gate"): scripts/emu_plock_detents.py, each knob of its CASES turned one detent at a time with a
        # trig held in GRID RECORDING and again with none held, from the same snapshot (8 up, 16 down, 8 up; slow, then
        # fast): the lock made on the first detent in the knob's own slot, still while the knob rests, then after
        # every slow detent where the knob itself lands (within a detent: the emulator's clock), by the knob's own
        # step sizes only (DTIM's lock excepted: FR-03), the sound's value held while locking, every detent's lock
        # moving only the way the knob turns; stock FM Tone's eight also on the stock OS: the knob lands as on stock,
        # the lock where stock's own knob lands. (0.648-t18 fixed the held-step lock reader's swapped step and id that moved a lock
        # one fine step on every held-back detent.) Through the EMAC-checked wrapper, as the other panel-and-sequencer
        # steps; DNFW_PLOCK_DETENT_JOBS cases at once (default 4)
        import emu_plock_detents as _pld        # noqa: PLC0415  (the setup's: its case list)
        pld_json = work / "plock-detents.json"
        pld_cmd = [*isolated_emulator("plock"), "-u", "scripts/emu_plock_detents.py", "--build", a.build.resolve(),
                   "--stock", a.stock.resolve(), "--snapshot", snap, "--json", pld_json,
                   "--jobs", os.environ.get("DNFW_PLOCK_DETENT_JOBS", "4")]

        def pld_body(tdir):
            rc, out = run("plock-detents", pld_cmd, logs, env=EMU_ENV, trace=tdir)
            if not pld_json.is_file():
                return False, out[-1600:]
            report = json.loads(pld_json.read_text())
            cases = report.get("cases", [])
            good = (rc == 0 and report.get("passed") is True and report.get("build_sha256") == sha
                    and [c.get("spec") for c in cases] == list(_pld.CASES) and all(c.get("passed") is True for c in cases)
                    and all(c.get("slot") == ["43"] and c.get("packets") == [list(_pld.SAMPLE_TURNS)] * 2
                            and c.get("track_values") == c.get("lock_values") == [x << 8 for x in _pld.SAMPLE_SLOTS]
                            and c.get("settled") == c.get("released") == [
                                {"track": 1280, "locks": {}, "other": []},
                                {"track": 1024, "locks": {"43": 1280}, "other": []}]
                            for c in cases if c["spec"] in _pld.SAMPLE_D)
                    and all(c.get("wofs_endpoints") == {mode: [17152, 15616, 16384] * 2 for mode in ("live", "held")}
                            for c in cases if c["spec"] in _pld.WOFS))
            bad = [c.get("spec") for c in cases if c.get("passed") is not True]
            return good, (f"{len(cases)} knobs: each lock still while its knob rests, then where the knob lands, its own "
                          "steps only, in its slot, the sound untouched; FM Tone as on the stock OS"
                          if good else f"failed: {bad} | " + out[-1400:])

        later("plock-detents", dict(EMU)["plock-detents"], "plock detents",
              [pld_cmd, [sha], sorted(EMU_ENV.items()), calibration_key], pld_body)

        import emu_fx_level as _fxlevel
        fxlevel_json = work / "fx-level.json"
        fxlevel_cmd = [*isolated_emulator("fx-level"), "-u", "scripts/emu_fx_level.py", "--build", a.build.resolve(),
                       "--stock", a.stock.resolve(), "--snapshot", snap, "--json", fxlevel_json]

        def fxlevel_body(tdir):
            rc, out = run("fx-level", fxlevel_cmd, logs, env=EMU_ENV, trace=tdir)
            if rc or not fxlevel_json.is_file():
                return False, out[-1300:]
            report = json.loads(fxlevel_json.read_text())
            if report.get("passed") is not True or not _fxlevel.qualifies(report, sha):
                return False, "missing or inconsistent FX LEVEL evidence " + out[-1000:]
            rows = report["levels"]
            endpoints = [(rows[i]["ui"], rows[i]["frame"]) for i in (0, len(rows) // 2, -1)]
            return True, f"FX SRC LEVEL (display, voice) at start, down, up: {endpoints}. A..H inactive"

        later("fx-level", dict(EMU)["fx-level"], "FX level",
              [fxlevel_cmd, [sha], sorted(EMU_ENV.items()), calibration_key], fxlevel_body)

        # the setup is done: from here on, nothing may import a module of ours (cached())
        setup_mods |= repo_modules()

        # 7. unit tests (v0.38: first of the long steps, on both cores: pytest-xdist, test by
        # test (--dist load: test_mnm.py alone is over half the time, so file by file one core
        # would wait on it). No test of TESTS shares a file with another (test_safety's
        # out/safety/waverider.syx is one test's own); module fixtures and lru_caches are built
        # in each worker. Before the SHARC runner starts, so they have both cores)
        tests = [t for t in TESTS if (ROOT / t).exists()]
        if wanted("unit"):
            missing = [t for t in TESTS if t not in tests]
            if missing:
                gate("unit inputs", False, f"missing test files: {missing}")
            tests = gate_parallel.unit_files(tests, ROUTE_CLICK_TESTS, route_ok)
            if route_ok:
                print(f"  (same-run routing coverage: {len(set(TESTS) & set(ROUTE_CLICK_TESTS))} "
                      "test files already passed in the opening step)", flush=True)
        # v0.642 (owner, 2026-11-25: the M4 bench "needs to fully utilize the M4's performance"):
        # DNFW_UNIT_JOBS workers (default 2, this bench's cores); the same tests and pass line
        py_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not slow",
                  "-n", os.environ.get("DNFW_UNIT_JOBS", "2"), "--dist", "load", "--durations=12",
                  *([] if KEEP_GOING else ["-x"]), *tests]

        def py_body(tdir):
            import importlib.util               # noqa: PLC0415
            if importlib.util.find_spec("xdist") is None:
                return False, ("pytest-xdist is not installed for this python (pip install "
                               "--break-system-packages pytest-xdist): unchecked is not passing")
            # v0.40 (owner, 2026-11-05): the Monomachine golden runs were lost with the old
            # workspace. The owner approved ONE exception, for this DSP image only: if they are
            # missing, test_mnm's cases may go unrun when the build's section 7 and the MnM code
            # and its test are byte-identical to v0.39's (source dbbe804), which passed against
            # the real golden runs. The EFM-SD eighth control now has a representable
            # original-chip reference. The exception covers test_mnm alone.
            exc = mnm_exception()
            if isinstance(exc, str):
                return False, exc
            rc, out = run("pytest", py_cmd, logs, env={"PYTHONPATH": "src"}, trace=tdir)
            last = out.strip().splitlines()[-1] if out.strip() else ""
            # "586 passed, 1 skipped in 512.3s (0:08:32)": the counts, as serial pytest prints them
            ok = rc == 0 and re.search(r"\b\d+ passed\b", last) is not None
            if ok and exc is not None:
                m = re.search(r"\b(\d+) skipped\b", last)
                skipped = int(m.group(1)) if m else 0
                if skipped != exc or exc != MNM_EXC_REST:
                    return False, (f"{last} -- under the MnM exception test_mnm must collect exactly "
                                   f"{MNM_EXC_REST} tests (it collected {exc}) and exactly "
                                   f"{MNM_EXC_REST} may be skipped (the archived Monomachine exception), "
                                   f"not {skipped}")
                last += (f" [owner exception 2026-11-05: the Monomachine golden runs are missing, so "
                         f"test_mnm's 366 golden cases are not collected and its {exc} other tests "
                         f"skip; section 7, src/dnfw/mnm and test_mnm.py byte-identical to v0.39's "
                         f"(dbbe804), which passed them all]")
            return ok, last

        def mnm_exception():
            """None: the golden runs are there, nothing excepted. An int: the exception applies,
            that many test_mnm cases go unrun. A str: why it does not apply (a failure)."""
            golden = pathlib.Path(os.environ.get("MNM_GOLDEN",
                                                 str(ROOT.parent / "mnm132" / "research" / "golden")))
            if golden.is_dir():
                return None
            if hashlib.sha256(sec7).hexdigest() != MNM_EXC_SEC7:
                return ("the Monomachine golden runs are missing and this build's DSP image is not "
                        "v0.39's: the owner's exception (2026-11-05) does not cover it")
            for path, want in MNM_EXC_TREES.items():
                got = subprocess.run(["git", "rev-parse", f"HEAD:{path}"], cwd=ROOT,
                                     capture_output=True, text=True).stdout.strip()
                dirty = subprocess.run(["git", "status", "--porcelain", "--", path], cwd=ROOT,
                                       capture_output=True, text=True).stdout.strip()
                if got != want or dirty:
                    return (f"the Monomachine golden runs are missing and {path} differs from "
                            f"v0.39's: the owner's exception (2026-11-05) does not cover it")
            r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q",
                                "-p", "no:cacheprovider", "test/test_mnm.py"], cwd=ROOT,
                               capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "src"})
            m = re.search(r"\b(\d+) tests? collected\b", r.stdout)
            if r.returncode != 0 or not m:
                return "the MnM exception could not count test_mnm's cases: unchecked is not passing"
            return int(m.group(1))
        if wanted("unit"):
            gate("unit tests", *cached("unit tests", [py_cmd], py_body))

        # the SHARC runner (v0.25: beside the ColdFire steps, on its own core)
        if dsp_changed and sharc_want:
            sharc = threading.Thread(target=sharc_thread, daemon=True)
            sharc.start()

        # 5, 5b, 6, 6b..6r. the ColdFire emulator steps, quickest first (EMU); after each, a
        # SHARC part that has failed stops the gate. 0.648-t18: with DNFW_SHARC_STEP_JOBS above 1, EMU's SHARC
        # emulator steps (SIDE_STEPS) run that many at once beside them, each by cached() and its own body as before;
        # their verdicts are recorded in EMU's order after the ColdFire steps (without KEEP_GOING a failed one stops
        # the gate at the next ColdFire step, as a SHARC part does)
        ran = set()
        todo = [sid for sid, _gname in EMU if sid in plan and wanted(sid)]
        side_n = side_jobs()
        side, side_queue = parallel_steps(todo, side_n, os.environ.get("DNFW_CF_PARALLEL") == "1")
        weighted = os.environ.get("DNFW_PARALLEL_GATE") == "1" and os.environ.get("DNFW_CF_PARALLEL") == "1"
        if weighted:
            side_n, budget = gate_parallel.capacity(
                len(os.sched_getaffinity(0)), mem_available_gb(), int(os.environ.get("DNFW_SHARC_STEP_JOBS", "1")))
            side, side_queue, weights = gate_parallel.plan(todo, SIDE_STEPS, side_n, budget)
        pair_stereo = weighted and "stroute" in side
        pair_drive = "drive" in side and nest and side_n >= 2
        side_done: dict[str, tuple] = {}
        side_threads: list = []
        side_cv = threading.Condition()
        side_used = [0]                         # side slots in use (dtim-github: all of them)
        ram_used = [0.]
        if not weighted:
            budget = float("inf")
            weights = {sid: (step_slots(sid, side_n, pair_drive), SIDE_MEM_GB) for sid in side}
        side_paused = [False]                   # a SIDE_ALONE ColdFire step runs: no side step starts

        def side_worker():
            if sharc is not None:               # the SHARC runner's parts first: they sized themselves alone
                sharc.join()
            while True:
                with side_cv:
                    while True:
                        if side_stop.is_set() or not side_queue:
                            return
                        free = mem_available_gb()
                        index = gate_parallel.fitting(side_queue, weights, side_n - side_used[0],
                                                      min(budget - ram_used[0], free)) if weighted else 0
                        if index is not None:
                            need, ram = weights[side_queue[index]]
                        if (index is not None and not side_paused[0] and side_used[0] + need <= side_n
                                and free >= SIDE_MEM_GB):
                            sid = side_queue.pop(index)
                            side_used[0] += need
                            ram_used[0] += ram
                            break
                        side_cv.wait(5)
                _g, cname, cmds, body = plan[sid]
                started = time.monotonic()
                print(f"[WORK] {sid} start {need} {int(time.time())}", flush=True)
                try:
                    res = cached(cname, cmds, body)
                except Exception as e:          # noqa: BLE001  (a step that raises fails alone: never a pass)
                    res = (False, f"the step raised {type(e).__name__}: {e}")
                with side_cv:
                    side_done[sid] = res
                    if not res[0] and not KEEP_GOING:
                        side_stop.set()
                    side_used[0] -= need
                    ram_used[0] -= ram
                    print(f"[WORK] {sid} {'done' if res[0] else 'failed'} {time.monotonic()-started:.1f}", flush=True)
                    side_cv.notify_all()

        def side_alone(on):
            """a SIDE_ALONE ColdFire step: on, no side step starts and the running ones end first; off, they go on"""
            with side_cv:
                side_paused[0] = on
                side_cv.notify_all()
                while on and side_used[0] > 0:
                    side_cv.wait(5)

        def side_failed():
            if KEEP_GOING:
                return
            with side_cv:
                bad = [sid for sid in side if sid in side_done and not side_done[sid][0]]
            if bad:
                side_stop.set()
                gate(plan[bad[0]][0], *side_done[bad[0]])

        if side:
            print(f"  (independent emulator steps: {len(side)}, up to {side_n} at once beside the serial steps, once "
                  "the SHARC runner is done)", flush=True)
            side_threads = [threading.Thread(target=side_worker, daemon=True) for _ in range(side_n)]
            for t in side_threads:
                t.start()
        for sid in todo:
            if sid in side:
                continue
            gname, cname, cmds, body = plan[sid]
            sharc_failed()
            side_failed()
            alone = bool(side) and (sid in SIDE_ALONE or (weighted and sid in SIDE_WIDE))
            if alone:
                print(f"  (independent emulator steps wait while this one runs: it starts its own processes)",
                      flush=True)
                side_alone(True)
            try:
                side_failed()                  # one may have failed while waiting for exclusive use
                gate(gname, *cached(cname, cmds, body))
            finally:
                if alone:
                    side_alone(False)
            ran.add(sid)
            sharc_failed()
            side_failed()
        if side:
            print("  (waiting for independent emulator steps)", flush=True)
            for t in side_threads:
                t.join()
            side_failed()                      # report the cause before any cancelled queue entry
            for sid in side:
                gate(plan[sid][0], *side_done.get(sid, (False, "the step did not run")))
                print(f"[WORK] {sid} recorded 0", flush=True)
                ran.add(sid)

        if sharc is not None:
            print("  (waiting for the SHARC runner)", flush=True)
            sharc.join()
            if only is None:
                good = len(sharc_box) == len(gate_sharc.parts()) and all(ok for ok, _ in sharc_box)
                gate("SHARC runner", good, "; ".join(d for _, d in sharc_box) if sharc_box
                     else "the runner did not finish")
            else:
                for k, steps in enumerate(sharc_want):
                    ok, d = sharc_box[k] if k < len(sharc_box) else (False, "did not run: an earlier part failed")
                    gate(f"SHARC runner: {','.join(steps)}", ok, d)
                    ran.add("sharc:" + "+".join(steps))

    except Stop as s:
        side_stop.set()                         # 0.648-t18: no SHARC emulator step starts after this
        for proc in list(LIVE):                 # the SHARC runner, if it is still going
            proc.kill()
        also = f" (early checks failed too: {', '.join(early_failed)})" if early_failed else ""
        print(f"\nGATE FAILED at: {s}{also}\n\n  DO NOT FLASH {a.build.name}.\n  Logs: {logs}")
        write_results("GATE FAILED (stopped at the first failure)")
        return 1
    except Exception as e:                      # noqa: BLE001
        # 0.648-t13: the gate's own code raised outside any step: what ran so far is still reported, and it is a
        # failure (an unchecked step is not a passing one)
        import traceback                        # noqa: PLC0415
        tb = traceback.format_exc()
        (logs / "crash-ship_gate.log").write_text(tb)
        side_stop.set()
        for proc in list(LIVE):
            proc.kill()
        failed.append(f"the gate itself raised {type(e).__name__}: {e} (the steps after it did not run)")
        print(tb, flush=True)

    every = early_failed + [f for f in failed if f not in early_failed]
    if every:                                   # 0.648-t13: the run went on; it still cannot clear
        print(f"\nGATE FAILED: {len(every)} failed step(s) (every other step ran):\n"
              + "".join(f"  - {f}\n" for f in every)
              + f"\n  DO NOT FLASH {a.build.name}.\n  Logs: {logs}\n  Every step's result: {logs / 'gate-results.json'}")
        write_results("GATE FAILED")
        return 1

    if only is not None:
        # v0.38: --only: the steps asked for, each recorded in the reuse cache as a full run
        # would record it. Never a gate pass: no record beside the build, no clearance
        ran |= {sid for sid, _ in FIRST if sid in only and sid not in ("dsp-identity", "hwrules")}
        ran |= {sid for sid in ("dsp-identity", "hwrules") if sid in only and dsp_changed}
        missing = sorted(only - ran)
        print(f"ONLY {', '.join(sorted(only))}: " + ("each asked-for step passed" if not missing else
              f"passed, but {', '.join(missing)} did not apply to this build (not run)")
              + f"\n  logs: {logs}\n\n  A PARTIAL RUN, NOT A GATE: do not flash on it. Only a full run of "
              f"ship_gate.py on {a.build.name} can clear it.")
        return 0 if not missing else 3

    record = {"build": a.build.name, "sha256": sha, "stock": a.stock.name,
              "date": datetime.datetime.now().isoformat(timespec="seconds"),
              "gates": results, "logs": str(logs),
              "interpreters": {"SHARC runner": a.sharc_py, "coupled (THRES)": a.coupled_py,
                               "ColdFire steps": a.venv},
              "reused": {k: f"the pass of {v}: every file it read is byte-identical" for k, v in reused.items()}}
    out = a.build.with_name(a.build.name + ".gate.json")
    out.write_text(json.dumps(record, indent=2))
    print(f"ALL GATES PASS on sha256 {sha[:16]}…\n  record: {out}\n\n"
          f"  CLEARED TO FLASH: {a.build.name}\n  (only this exact file; any change needs a new gate)")
    write_results("CLEARED TO FLASH")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
