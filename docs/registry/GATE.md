# GATE: the ship gate's steps

The 69 steps of `scripts/ship_gate.py` as the M4 bench ran them for v0.646 (2026-11-28, 99 minutes on 10 cores,
longest step first). Times are that run's; a step marked *reused* had passed in the quick run just before
with the same inputs, so its time here is only the check. `ship_gate.py --list` prints the order of a plain run.

## How to run it

- **Full gate (the only thing that clears a build):** on the Mac, `bash ~/Desktop/sharq/DN2bench/run_m4.command`. On Linux,
  `DT2_SECTIONS=../sec111 python scripts/ship_gate.py ../Digitone_II_OS1.11.syx BUILD.syx` (about an hour and a half or
  more on one machine; it stops at the first failure).
- **Quick run (a check, never a pass):** `bash ~/Desktop/sharq/DN2bench/run_m4_quick.command`, about 15 minutes: the 17 steps
  marked **Q** below, the ones a DSP change reaches.
- **Step by step (D-04):** `ship_gate.py STOCK BUILD.syx --only STEP[,STEP...]`; begin with the eight fast steps G-01 to G-08.
  In the cloud, only such targeted runs (D-03).
- A step's pass is reused only if nothing it read changed (D-05). The verdict and the build's sha256 go to `BUILD.syx.gate.json`.

## Collecting failures on the M4

Run `bash scripts/run_checker.sh` from this checkout on the M4. By default it checks the candidate selected by
`6-continuing-work/restart-v0647/ship-m4-preview-recheck/approved-recovery.json`, which includes the corrected
SHARC preview test for the RC2 firmware. To check a subsequent build, pass its
staged overlay directory as the argument. The runner verifies the bench manifest, reads the candidate's gate
inventory, schedules the eight preflight checks, and then schedules every remaining check even after a failure.
The bench keeps its per-step retry and timeout behavior.

The command prints its new directory under `6-continuing-work/checker-runs/`. Open `REPORT.txt` for the candidate
hash, every check's outcome, and the logs for failures and retries. `bench.log` records live progress. To rebuild
the report from saved results, run `bash scripts/run_checker.sh --report RUN_DIRECTORY`. Exit 0 means all
diagnostic checks passed on the first attempt, 1 means findings, and 2 means the run or its evidence is
incomplete. Only the separate full shipping gate can issue flash clearance.

## The steps

| label | step | Q | what it checks | minutes | cores |
|---|---|---|---|---|---|
| G-01 | `preflight` | Q | preflight | 0.3 | 1 |
| G-02 | `code-fresh` | Q | ColdFire code current | 0.6 | 1 |
| G-03 | `rebuild` | Q | the build is this tree's | 1.2 | 1 |
| G-04 | `dsp-identity` | Q | DSP identity | 0.2 | 1 |
| G-05 | `hwrules` | Q | DSP hardware rules | 0.3 | 1 |
| G-06 | `symbols` | Q | every C-keyed check has its symbol in the layout | 0.2 | 1 |
| G-07 | `coldfire` | Q | ColdFire instruction set, each code chunk and MAIN OS | 0.3 | 1 |
| G-08 | `overbridge` | Q | Overbridge's code untouched | 0.4 | 1 |
| G-09 | `unit` | Q | unit tests, both cores (pytest-xdist) | 13.0 | 6 |
| G-10 | `meter` | Q | DSP load meter (ColdFire) | 1.8 | 1 |
| G-11 | `fxload-route` |  | routing switched mid-note; MnM Filter exact; an FX track's notes on new voices (SHARC) | 41.5 | 1 |
| G-12 | `fxload-chain` |  | routed FX chains: the guard and the effects' deadline, no overrun (SHARC) | 41.4 | 1 |
| G-13 | `fxload-sampler` |  | the Digitakt's sample machines into MnM Reverb, routed and in their own slot (SHARC) | 44.3 | 1 |
| G-14 | `fxload-load` | Q | routed FX chains in a fuller project: no frame overrun (SHARC) | 0.3 *reused* | 1 |
| G-15 | `keepsamp` |  | SAMP kept across sample machines (ColdFire) | 2.7 | 1 |
| G-16 | `functurn` |  | FUNC + turn (ColdFire) | 0.8 | 1 |
| G-17 | `aniz` |  | start-up animation, every frame | 2.6 | 1 |
| G-18 | `depack` |  | the instrument's own depacker on every repacked section | 11.3 | 1 |
| G-19 | `recorder` |  | recorder screen (ColdFire) | 4.0 | 1 |
| G-20 | `mnmpages` |  | Monomachine pages and detents (ColdFire) | 4.5 | 1 |
| G-21 | `playdet` |  | PLAY two detents a choice (ColdFire) | 0.9 | 1 |
| G-22 | `stfmt` |  | stereo format 2 (ColdFire) | 0.6 | 1 |
| G-23 | `question` |  | stock questions and held keys (ColdFire) | 6.0 | 1 |
| G-24 | `mnmdefaults` |  | Monomachine start values (ColdFire) | 2.9 | 1 |
| G-25 | `alloc` |  | GRID allocate slice locks (ColdFire) | 11.0 | 1 |
| G-26 | `multisel` |  | multi-select delete (ColdFire) | 6.8 | 1 |
| G-27 | `unused` |  | SELECT UNUSED (ColdFire) | 0.8 | 1 |
| G-28 | `hooks` |  | overlays let go (ColdFire) | 4.6 | 1 |
| G-29 | `recflow` |  | recorder flow (ColdFire) | 5.3 | 1 |
| G-30 | `stockname` |  | stock NAME screen: NO, and its fallback (ColdFire) | 3.6 | 1 |
| G-31 | `slice` |  | SLICE menus and SLICES keys (ColdFire) | 19.3 | 1 |
| G-32 | `samplist` |  | sample list, browser, playhead (ColdFire) | 13.1 | 1 |
| G-33 | `trigsamp` |  | trig held + D: the sample list (ColdFire) | 2.0 | 1 |
| G-34 | `colsw` |  | MACHINE SEL columns, SYN held (ColdFire) | 7.9 | 1 |
| G-35 | `machines` |  | every machine through MACHINE SEL's own list; a power-on with ours on the tracks (ColdFire) | 98.7 | 6 |
| G-36 | `drive` |  | +DRIVE browser (ColdFire) | 43.4 | 1 |
| G-37 | `lpq` |  | LOAD TO PROJECT takes a whole selection (ColdFire) | 1.9 | 1 |
| G-38 | `drivenav` |  | +DRIVE keys and long names (ColdFire) | 12.0 | 1 |
| G-39 | `jump` |  | DIRECT JUMP (ColdFire) | 32.1 | 1 |
| G-40 | `slides` |  | parameter slides (ColdFire) | 28.3 | 1 |
| G-41 | `flexgone` |  | FLEX out: an older project's FLEX track and recorder trigs (ColdFire) | 4.6 | 1 |
| G-42 | `rectext` |  | RECORDER text inside its places, every state and R.LEN value (ColdFire) | 9.2 | 1 |
| G-43 | `kbrec` |  | KEYBOARD kept through grid recording (ColdFire) | 4.3 | 1 |
| G-44 | `tune` |  | microtuning: KB SETUP's TUNE, the TUNING page, the frame's retune (ColdFire) | 5.1 | 1 |
| G-45 | `tunerec` |  | microtuning: each project's tuning record (ColdFire) | 0.8 | 1 |
| G-46 | `slicefine` |  | SLICE editor: live edits, zero-crossing snap, deep zoom, a played slice picked (ColdFire) | 1.3 | 1 |
| G-47 | `thres` |  | THRES on both processors (coupled) | 5.1 | 1 |
| G-48 | `fineswap` |  | STRT/LEN/LOOP fine records swapped in and out (ColdFire) | 2.6 | 1 |
| G-49 | `fineknob` |  | STRT's knob against stock's fine FREQ (ColdFire) | 30.3 | 1 |
| G-50 | `link16` |  | sample link (ColdFire) | 7.4 | 1 |
| G-51 | `pools` |  | per-project pools (ColdFire) | 5.5 | 1 |
| G-52 | `erase` |  | ERASE MOD DATA (ColdFire) | 24.1 | 1 |
| G-53 | `engine` |  | engine + LOAD/SAVE | 8.4 | 1 |
| G-54 | `boot` |  | boot from reset | 29.3 | 1 |
| G-55 | `fuzz` |  | UI fuzz, two seeds, the audio interrupt at its real rate (ColdFire) | 55.4 | 1 |
| G-56 | `seqload` |  | the sequencer under load with an FX route: pattern mode, a song's cue, the arp, pages (ColdFire) | 31.5 | 1 |
| G-57 | `link16-dead` |  | sample link, dead link (ColdFire) | 5.8 | 1 |
| G-58 | `sharc:wipe` |  | SHARC runner: wipe | 1.2 | 1 |
| G-59 | `sharc:stock` | Q | SHARC runner: stock | 0.3 *reused* | 1 |
| G-60 | `sharc:mfx` |  | SHARC runner: mfx | 4.0 | 1 |
| G-61 | `sharc:mfx2` | Q | SHARC runner: mfx2 | 0.3 *reused* | 1 |
| G-62 | `sharc:garbage` |  | SHARC runner: garbage | 4.2 | 1 |
| G-63 | `sharc:stress` | Q | SHARC runner: stress | 0.3 *reused* | 1 |
| G-64 | `sharc:chords` | Q | SHARC runner: chords | 0.3 *reused* | 1 |
| G-65 | `sharc:smp` | Q | SHARC runner: smp | 0.3 *reused* | 1 |
| G-66 | `sharc:mnm+frame` |  | SHARC runner: mnm,frame | 5.2 | 1 |
| G-67 | `sharc:decode+map+voice+guard` | Q | SHARC runner: decode,map,voice,guard | 0.3 *reused* | 1 |
| G-68 | `sharc:link+rec+mainrec+pvmix+tdm` |  | SHARC runner: link,rec,mainrec,pvmix,tdm | 15.1 | 1 |
| G-69 | `sharc:recwhole` |  | SHARC runner: recwhole | 18.2 | 1 |

## Adding a step

A feature that adds a check adds it to `ship_gate.py` in the same commit (`CLAUDE.md`), gets the next G- label here,
and names it in its F- row. A step that grows past a quarter of the run should be split (O-07).

## v0.647 development checks

| Label | Step | Coverage |
|---|---|---|
| G-70 | `delayctrl` | Fine DTIM parameter descriptors, restoration after track changes and FUNC musical detents. |
| G-71 | `stload` | Stereo loader, analysis and sample-editor frames. |
| G-72 | `stroute` | Channel identity through the stereo playback and mixing paths. |
| G-73 | `sharc:stereo` | Assembled stereo slots, distinct channel processing, mix hooks and register-level comparisons at stock stereo hook boundaries. |
| G-74 | `dtimplay` | Held step insertion, unquantized sequencer timing and the actual outbound DTIM frame. |
| G-75 | `trigsamp` | A placed step, physical picker arrows, and readback of the SAMP lock and highlighted OLED row. Checks multiple held steps, both limits and repeat. |

Per-ID regression and replay commands are in the handoff. Emulator evidence refers to the source and binaries identified in the associated report. Any future flash candidate requires the existing exact-file shipping gate.

FR-02 extends G-67 to decode the linked stereo and preview instructions and verify the stock preview call and delay slots. G-68 compares the preview return state for scalar and SIMD callers with audition off, a mono audition and a stereo audition. G-73 checks the original stock call against each instrumented stage entrance and the stereo mix hooks.

## v0.648 sampler checks

| ID | Step | Evidence |
| --- | --- | --- |
| G-76 | `sample-ui` | Compare stock and sample-track transpose badge blink phases. Enter the selected file’s action menu and operate both preview choices. |
| G-77 | `samplerdisplay` | Capture the six sampler SRC pages and exercise stereo waveforms, markers and the slice editor through the emulated panel. |
| G-78 | `sample-picker` | Turn D from the SRC page, read the highlighted slot and first visible row, cancel and confirm, reopen the file source and check Quick Assign against the destination track and pool. Exercise seven-row RAM paging, OFF and vacant slots, marked-file deselection and the RAM unload confirmation. |

The existing `machines` sweep compares the sampler selector icon against the measured OS 1.17 pixels. `trigsamp` starts with an empty lock lane. `delayctrl` checks pitch-sweep control with ordinary turns and tempo divisions with FUNC. `meter` checks that warning conditions cause no automatic title messages.

## 0.648 T2 RC7

The December 2 M4 run passed 89 checks. The added matrix suites covered 55 effects and routing cases, 2,970 machine and menu cases, and 307 mixer and effect-control cases. The gate also checked live notes and knob moves, sample length on pads and sequencer trigs, and the Monomachine DTIM pitch bend. The exact RC7 bench source is in `bench/rc7/`. [Build and validation instructions](../BUILD-0.648-t2-rc7.md)

## 0.648-t27

| ID | Step | Evidence |
| --- | --- | --- |
| G-79 | `slicemode` | `scripts/emu_slice_mode.py`: TRIG MODE SLICES through the panel, the audio ISR's note-on frames and the sequencer. The menu's fifth entry on GRID and SLICE tracks only; each key's SLCE on the note-on frame (GRID 16, 8 and 64 over four pages, SLICE 20 and 5, SAMP OFF); keys past the last slice silent; PAGE and its wrap; a held key and a second key; the LED writes; an FM track left as TRACKS; seven LIVE RECORDING cases (new trigs early and late, overdubs over locked trigs, two keys in a step, the next loop) storing SLCE locks that play back, SLEN and the sound's SLCE kept. T28 adds six same-frame and event ownership checks using guest parameter writes. Two negative controls (the voice hook and the recorder hook each made a bare `rts`) must fail their facts. Judged by `scripts/emulib/slice_mode_verify.py`. |

## 0.648-t29

| ID | Step | Evidence |
| --- | --- | --- |
| G-80 | `slicefine`, `link16`, `unit` | The emulated OLED follows a fresh voice and hides stale and foreign positions. The long editor opens before analysis completes. A +Drive load survives preview cancellation and replacement with every byte intact. Native PCM and dense position controls cover the arithmetic. |
| G-81 | Parallel dispatch | `scripts/gate_parallel.py` assigns resources to isolated jobs. `test/test_t29_gate.py` checks membership, accounting, same-run routing coverage and nested failures. Fresh full verdict and exact image required. |
| G-82 | `l2save` | `scripts/emu_l1.py` (the sound chip's request task in the SHARC emulator) and `scripts/emu_l2_save.py` (both chips): a take saved over the second link, every byte; copied while it records; a wrong bit, no ready edge, a dead link: that window the old way, given up after three. |
