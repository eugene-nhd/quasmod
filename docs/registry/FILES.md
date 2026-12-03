# FILES: where everything is

## This repository

| path | what |
|---|---|
| `START-HERE.md` | the way in |
| `docs/BUILD-0.648-t2-rc7.md` | build stable v0.648 from stock inputs and verify its hash |
| `docs/CHANGELOG-0.648-t2-rc7.md` | changes since 0.646 |
| `bench/rc7/` | source for the full RC7 M4 validator, including its test roster |
| `CLAUDE.md` | the rules: shipping (D-01) and publishing (D-20) |
| `VERSION` | the version compiled into the build (bump it, then `scripts/gen_waverider_code.py`) |
| `FIRMWARE.md` | the release record from v0.1 to v0.63 |
| `docs/CHANGELOG-v0.63-to-v0.637.md` | this line's changelog, v0.631 to v0.646 (the file kept its first name) |
| `docs/registry/` | the registries: FEATURES, BUILDS, OPEN, DECISIONS, GATE, FILES, GLOSSARY |
| `docs/` | one note a subject. `docs/STATUS.md`, `docs/HANDOVER.md` and `docs/ROADMAP.md` are older overviews (from 2026-09); `docs/FEATURE-PLAYBOOK.md` is how a feature is added, layer by layer |
| `src/dnfw/` | the build tool, in Python: reads and rebuilds the OS file, composes the mod, makes the DSP programs. `dnfw.cli.main` is its command line |
| `src/dnfw/waverider/` | the mod's composer: the ColdFire code, the DSP image, the tunings (the mod is still called `waverider` inside, after v0.1) |
| `src/dnfw/perc/`, `md/`, `mnm/`, `sampler/`, `mfx/`, `mfx2/` | the DSP side: the voice guard and drum program, the Machinedrum's machines, the Monomachine's, the sample machines, the effects (their pages, and their DSP code) |
| `csrc/` | the ColdFire C code: `waverider/` (pages, MACHINE SEL, routing, MASTER FX), `sampler/` (sample pages, +DRIVE, recorder, slice, tuning, erase, the sample link and the load warnings), `slides/`, `jump/` |
| `csrc/waverider/sharc/` | the generated DSP assembly (`perc.asm`, `smp.asm`, `mfx2.asm`) |
| `scripts/` | `ship_gate.py` (the gate), `gen_waverider_code.py`, the ColdFire emulator checks (`emu_*.py`), the SHARC runner checks (`sharc_*.py`) |
| `scripts/run_checker.sh` | M4 diagnostic launcher. Runs the preflight checks and all remaining scheduled checks, then writes a repair report. See `docs/registry/GATE.md`. |
| `test/` | the unit tests (`unit`, G-09) |
| `tools/` | `dn2samples.py` (samples to the instrument), `web/` (the sample tool and the patcher pages) |
| `releases/` | the Discord announcements |

Building and gating (from the repository, with the stock file and its sections beside it, as on the bench):

    export DT2_SECTIONS=../sec111
    PYTHONPATH=src python -c "from dnfw.cli.main import main; main()" mods apply ../Digitone_II_OS1.11.syx --mod waverider -o ../out/build.syx
    python -u scripts/ship_gate.py ../Digitone_II_OS1.11.syx ../out/build.syx

The toolchain (the m68k compiler, Python 3.13 and its packages, PyPy, node, the SHARC tools, the emulators) is in
the M4 bench's image; the release folder's `3-dependencies` has every part of it.

## On the owner's Mac (`~/Desktop/sharq`)

| path | what |
|---|---|
| `DN2mod-v0646/` | the v0.646 release: `1-build`, `2-changelog`, `3-dependencies`, `4-versions`, `5-manual`, `6-continuing-work` (this repository with its whole history is in `6-continuing-work/source/DN2mod`) |
| `DN2bench/` | the working M4 bench: `run_m4.command`, `run_m4_quick.command`, `overlay/` (the updates since its parts), `results/` |
| `DN2-results-*.zip` | every gate run's results |
| `DN2mod-v0646-package/`, `DN2mod-v0645-package/` | the bench packages: nine parts each, with a README |
| `DN2mod-v0642/` | the v0.642 release folder: outputs, dependencies, and the source with its history up to v0.642 |
| `DN2mod-v06NN.syx`, `-pregate.syx`, their READMEs | the earlier builds (BUILDS.md) |
| other folders and files | the owner's own; leave them alone (D-13) |

Files reach the Mac through the Claude desktop app's connected folder `~/Desktop/sharq`. A file sent that way is at
most 25 MB, which is why the bench travels as 24,000,000-byte `.part` files. From Claude's side git cannot run
inside the shared folder (deleting there is not permitted), so git work happens in a copy and is copied in.

## On GitHub

The fork `marky1389/mnm-fx-and-routing-fork` (forked from `De-Pattern/dn2mk2-firmware`): this line on branch
`mnm-fx-routing`, its default; the upstream's own history on `main`. `patcher/` holds each cleared build's
patcher bundle (`builds.json` and `dnfw-vX.Y.zip`), never firmware (D-38).

## The claude.ai project

Its context note may hold no firmware addresses (D-11).

## v0.647 handoff

`v0647-astra62/` contains one directory per request, the combined source patch, a source-only DN2bench overlay, quick/full launchers, the video and the results referenced by HANDOFF.md. The installer creates a new destination exclusively. The launchers operate on a disposable copy and write results to a fresh directory with a per-run zip.

`scripts/emu_v0647_picker.py` exercises the stock sequencer lock table and the selected OLED row through the restored panel. It runs in the `trigsamp` gate step.

`scripts/emu_sample_picker_flow.py` drives the ordinary bank A picker from the SRC page. The `sample-picker` gate checks the captured display, track assignment and sample pool during the same panel sequence. The emulib helpers picker_pixels.py and sample_manager.py verify the compact drawer artwork and the deeper RAM and +Drive states.

`scripts/sharc_stereo_hook_abi.py` compares the stock and linked SHARC stereo hook states. `scripts/sharc_preview_status.py` checks the recorder preview boundary. The release SHARC runner invokes both from `scripts/sharc_waverider_m5.py`.
