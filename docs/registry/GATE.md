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
