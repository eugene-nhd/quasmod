# FEATURES: what the mod does, and where each part lives

One row a feature, in the current build or not. **since** is the version it first came in (later versions that
changed it follow). **checks** are the gate's steps (GATE.md). **notes** is where the design and the evidence are;
`CHL` is this line's changelog, `docs/CHANGELOG-v0.63-to-v0.637.md` (v0.631 to v0.646), and `FW` is `FIRMWARE.md`
(v0.1 to v0.63). Paths are from the repository's root. The user-facing description of each is the v0.646 manual
(`5-manual` in the release folder).

## Instruments and controls

### Instruments

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-01 | MACHINE SEL: the mod's machines in the SYN column, their order and logos (D-32) | IN | v0.11; order and fx logo v0.645 | `csrc/waverider/page.c`, `csrc/waverider/msel.c` (quasmod 1.0: the sample icon only) | `machines` G-35, `colsw` G-34 | `docs/machine-list.md`, CHL v0.645 |
| F-02 | FUNC + SYN opens MACHINE SEL on the instrument column from any page | IN | v0.636 | | `colsw` G-34 | CHL v0.636 |
| F-03 | VOICES set to 1 when a machine is picked (D-30; quasmod 1.0: no FX machine) | IN | v0.637; all machines v0.640; FX DYN v0.645 | `csrc/sampler/rec.c` | `machines` G-35 | CHL v0.640, v0.645 |
| F-04 | Machinedrum: 34 machines (TRX, EFM, GND, PI), page 1 the machine, page 2 AM, EQ, filter, TYPE | OUT (quasmod 1.0, step 3: loads as ONESHOT) | v0.11 (PERC); the Machinedrum's own algorithms v0.17; PI v0.24; named v0.634 | `src/dnfw/md/`, `src/dnfw/perc/` | `sharc:decode+map+voice+guard` G-67, `sharc:chords` G-64, `machines` G-35 | `docs/md.md`, `docs/perc.md` |
| F-05 | Monomachine machines: SID 6581, DPRO Wave, DPRO Ddrw, DPRO Dens, VO-6 | OUT (quasmod 1.0, step 1: loads as ONESHOT) | MNM-1 and v0.28 | `src/dnfw/mnm/` | `sharc:mnm+frame` G-66, `mnmpages` G-20, `mnmdefaults` G-24 | `docs/mnm.md`, `docs/mnm-recode.md` |
| F-06 | Monomachine FM+ Stat, Par, Dyn | OUT (quasmod 1.0, step 1: loads as ONESHOT) | v0.59 | `src/dnfw/mnm/fm.py` | `sharc:mnm+frame` G-66, `mnmpages` G-20 | FW v0.59, v0.60 |
| F-07 | Digitakt II sample machines: Oneshot, Werp, Stretch, Repitch, Grid, Slice, with the DT2's own engine and pages | IN | v0.13; the DT2's engine v0.18 | `src/dnfw/sampler/`, `src/dnfw/dt2/`, `csrc/sampler/smp_page.c`, `csrc/sampler/fmt.c` | `sharc:smp` G-65, `keepsamp` G-15, `playdet` G-21 | `docs/sampler.md`, `docs/dt2-machine-port.md` |
| F-08 | STRT, LEN, LOOP as the DT2's fine controls | IN | v0.48 | `csrc/sampler/smp_page.c` | `fineswap` G-48, `fineknob` G-49 | FW v0.48 |
| F-09 | The FX machine: no sound of its own, carries routed audio through its FLTR effect; IN and OUT on its page | OUT (quasmod 1.0, step 4: type 21 loads as ONESHOT) | v0.640; held open v0.645 | `src/dnfw/mfx/fxmachine.py`, `csrc/waverider/route.c` | `machines` G-35, `fxload-route` G-11 | CHL v0.640 to v0.645 |
| F-72 | True stereo output on imported pool samples | IN | v0.647 | `src/dnfw/sampler/stereo.py` | `stroute`, `sharc:stereo` | Direct +Drive streaming and recording use mono. See F-28 and O-10. |
| F-28 | Stereo sample import, pool audition and playback | IN | summed to mono in v0.637, stereo pool path in v0.647 | `src/dnfw/sampler/stereo.py` | `stload`, `stroute`, `sharc:stereo` | Four stereo slots. See O-10. |

### Effects and routing

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-10 | MnM Chorus, Flanger, Phaser, Ring Mod, Reverb in the FLTR column; page 2 BASE, WDTH, TRIG; INP | OUT (quasmod 1.0, step 4: an old effect loads as Multi-Mode) | v0.632 (first given out in v0.635); rebuilt from the Monomachine's DSP v0.636; one effect a track v0.640; INP works v0.644 | `src/dnfw/mfx2/`, `src/dnfw/mfx/`, `csrc/waverider/mfx_hooks.S` | `sharc:mfx` G-60, `sharc:mfx2` G-61, `fxload-chain` G-12 | `docs/mfx.md`, `docs/v0636-mnm-fx-port.md` |
| F-11 | MnM Flt+Dly: the Monomachine's filter, then its delay; INP and DSND on page 2 | OUT (quasmod 1.0, step 4) | v0.638; the Monomachine's own delay v0.642; INP, DSND v0.645 | `src/dnfw/mfx2/mnmchain.py` | `sharc:mfx2` G-61 | `docs/v0642-mnm-delay.md` |
| F-12 | MnM Filter and MnM Delay (FLTR types 11, 12): still load and play, no longer offered (D-33) | OUT (quasmod 1.0, step 4) | v0.637; unlisted v0.645 | `src/dnfw/mfx2/mnmchain.py` | `sharc:mfx2` G-61 | CHL v0.637, v0.645 |
| F-13 | Track routing: SETUP > ROUTE AUDIO TO / TRACK ROUTING; up to five targets, no loops; routes per pattern; into the target's chain before its filter; only the chain's last track feeds the master FX | OUT (quasmod 1.0, step 4: saved routes ignored) | v0.640; into the chain v0.642; master FX from the last track v0.643; per pattern v0.644; own level and at once v0.645 | `csrc/waverider/route.c`, `route_layout.h`, `route_hooks.S`, `src/dnfw/mfx2/program.py` | `machines` G-35 (`scripts/emu_route_screen.py`), `fxload-route` G-11, `fxload-chain` G-12, `seqload` G-56 | CHL v0.640 to v0.645 |
| F-14 | MASTER FX: the [FX] page's title, page marks; YES or [FX] again opens TRACK ROUTING | OUT (quasmod 1.0, step 4: the [FX] page is stock's) | v0.642; marks v0.645 | `csrc/waverider/page.c` | | CHL v0.642, v0.645 |
| F-15 | STOP twice within a second: hard stop, every effect's tail cut | OUT (quasmod 1.0, step 4) | v0.642 | `csrc/waverider/route.c`, `csrc/sampler/rec.c` | | CHL v0.642 |

### Samples

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-16 | +DRIVE library: 16,384 samples, folders six deep; LOAD TO PROJ, LOAD TRK, SELECT ALL, MOVE SELECT, DELETE, NEW FOLDER; PREVIEW and AUTO PREVIEW on the selected file | IN | v0.31; folders in folders v0.40; 16,384 v0.45 | `csrc/sampler/lib.c`, `csrc/sampler/smp_page.c` | `drive` G-36, `drivenav` G-38, `lpq` G-37 | `docs/drive-library-plan.md`, `docs/sampler.md` |
| F-17 | The sample list and PROJECT RAM: RENAME, UNLOAD, SELECT ALL, SEL UNUSED, PREVIEW, AUTO PREVIEW, multi-select; a trig held + D opens it for that lock | IN | v0.25; SEL UNUSED v0.45; trig + D v0.636 | `csrc/sampler/smp_page.c`, `csrc/sampler/rec.c` | `samplist` G-32, `multisel` G-26, `unused` G-27, `trigsamp` G-33, `sample-picker` G-78 | `docs/sampler.md` |
| F-18 | A sample pool per project | IN | v0.38 | `csrc/sampler/pools.c` | `pools` G-51 | `docs/project-pools.md` |
| F-19 | The sample link: sending samples from the computer (web tool, `tools/dn2samples.py`); the kit's samples load first at power-on | IN | v0.14; library v0.31 | `csrc/sampler/link.c`, `tools/web/index.html`, `tools/dn2samples.py` | `link16` G-50, `link16-dead` G-57 | `docs/sampler.md` |
| F-20 | The RECORDER (FUNC + VOICE): SRC, MON, THRES, INTO, R.LEN, R.STRT, ARM; TRIM; ASSIGN | IN | v0.15; its own screen v0.22; MON v0.59; ep/rec (2026-12-18): RECORDING waveform scaled to the loudest column (DT2 1.17), TRIM's bars at the DT2's places, TRIM's waveform by the slice editor's code (slice.c slc_trim_poll, slc_trim_wave); previews 6 dB lower | `csrc/sampler/rec.c`, `csrc/sampler/smp_page.c` (recording_draw, trim_draw), `csrc/sampler/slice.c` (wave_draw, slc_trim_*), `src/dnfw/sampler/program.py` (pvmix) | `recorder` G-19, `recflow` G-29, `rectext` G-42, `thres` G-47, `sharc:link+rec+mainrec+pvmix+tdm` G-68, `sharc:recwhole` G-69; `scripts/emu_trimwave.py` (link16 trimwave, not yet a gate step) | `docs/sampler.md`, notes/RECORDER.md |
| F-21 | Recordings kept in +DRIVE > RECORDED; names on the Digitone's own NAME screen | IN | v0.46; NAME v0.54 | `csrc/sampler/rec.c`, `csrc/sampler/lib.c` | `recflow` G-29, `stockname` G-30 | `docs/name-screen.md` |
| F-22 | SLICE: its menu, CREATE SLICE GRID (transients, FUNC + E jumps), EDIT SLICE POINTS (live, zero crossings, deep zoom), locks | IN | v0.19; menus and editor v0.23; editor's requests v0.62 | `csrc/sampler/slice.c`, `csrc/sampler/slice_view.h` | `slice` G-31, `slicefine` G-46, `alloc` G-25 | `docs/sampler.md` |

### Playing

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-23 | Microtuning: KB SETUP's TUNE, TUNING and EDIT; 11 factory tunings, USER 1..8; one tuning a project, per track | IN | v0.61 | `csrc/sampler/tune.c`, `src/dnfw/waverider/tunings.py` | `tune` G-44, `tunerec` G-45 | `docs/microtuning.md` |
| F-24 | Relative parameter locks. Legacy slide records load, play and save. SLD and SLEN controls removed in v0.648 | IN | v0.39; on our machines v0.41 | `csrc/slides/`, `src/dnfw/slides.py` | `slides` G-40 | `docs/slides.md` |
| F-25 | DIRECT JUMP: PTN + YES / NO | IN | v0.38 | `csrc/jump/` | `jump` G-39 | `docs/jump.md` |
| F-26 | FUNC + turn: the mod's controls in quarters of their range | IN | v0.640; v0.642 | | `functurn` G-16 | CHL v0.640, v0.642 |
| F-27 | KEYBOARD kept through grid recording | IN | v0.48 | | `kbrec` G-43 | FW v0.48 |

### The DSP's time, the system

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-30 | The voice guard: a voice that will not fit in the frame is left out cleanly; sample voices first; only playing voices counted | IN | v0.27; sample voices first v0.49; playing voices only, FLOOR_SMP v0.646 | `src/dnfw/perc/guard.py` | `sharc:decode+map+voice+guard` G-67, `sharc:stress` G-63, `fxload-load` G-14 | `docs/sharc-load.md`, `docs/dsp-time.md`, CHL v0.645, v0.646 |
| F-31 | The DSP load meter (FUNC held) and the title bar's DSP LOAD HIGH / DSP OVERLOAD | IN | meter v0.32; warnings v0.644; OVERLOAD only for playing voices v0.646 | `csrc/sampler/link.c` | `meter` G-10 | `docs/dsp-time.md`, CHL v0.645 |
| F-32 | Our DSP memory kept clear of the sample pool; the build refuses an overlap | IN | v0.644 | `src/dnfw/waverider/dsp.py` (`check_runtime_ddr`) | at build time | CHL v0.644 |
| F-33 | ERASE MOD DATA | IN | v0.39 | `csrc/sampler/erase.c` | `erase` G-52 | `docs/erase-mod-data.md` |
| F-34 | Start-up: the Elektron logo animation with the keys' lights | IN | v0.37 (s!Rwa²'s); Elektron logo v0.635; lights v0.636 | `src/dnfw/bootanim.py`, `src/dnfw/bootanim_elektron.json`, `src/dnfw/mods/waverider.py` | `aniz` G-17 | CHL v0.635, v0.636 |
| F-35 | The mod's version on screen (the browser's top level) | IN | v0.39 | `src/dnfw/modversion.py`, `csrc/sampler/smp_page.c` | | FW v0.39 |
| F-36 | The upgrade file packed tighter (the published line's packer) | IN | v0.636 | | `depack` G-18 | CHL v0.636, `docs/packer.md` |

## Removed

| label | feature | status | was in | notes |
|---|---|---|---|---|
| F-50 | Waverider, the wavetable machine (the mod's internal name is still `waverider`) | REMOVED v0.11 | v0.1 to v0.10 | `docs/waverider-*.md` |
| F-51 | PING filter | REMOVED v0.45, to make room | from v0.4 | `docs/ping.md`, FW v0.4, v0.45 |
| F-52 | SHIFT and GRAN filter types | REMOVED v0.28 | v0.5, v0.10 | `docs/shft.md`, `docs/gran.md` |
| F-53 | CZ PHASE and RESONATOR | REMOVED v0.27 | v0.6, v0.7 | `docs/cz.md`, `docs/rings.md` |
| F-54 | BOUNCE, the seventh sample machine | REMOVED v0.47 (code out v0.48) | v0.44 | `docs/bounce-removal-plan.md` |
| F-55 | FLEX, the live-buffer machine, and its REC trigs (D-34) | REMOVED v0.635 | v0.41 (REC trigs), v0.49 (FLEX) | `docs/flex-removal.md`; `flexgone` G-41 checks an older project |
| F-56 | Microtonal scales in KB SETUP | PULLED the day it came (v0.58) | v0.58 | FW v0.58; replaced by F-23 |

## Not in this line, not started, dropped

| label | feature | status | notes |
|---|---|---|---|
| F-60 | KEYBOARD HOLD (PTN + KEYBOARD) | NOT IN THIS LINE (published v0.64) | `docs/kbhold.md`; O-08 |
| F-61 | PROJECT RAM banks | NOT IN THIS LINE (published v0.65) | O-08 |
| F-62 | NXT slides | NOT IN THIS LINE (published v0.66) | O-08 |
| F-63 | The MIDI-track arpeggiator (MIDIARP, a separate mod) | NOT IN THIS LINE (published v0.67) | O-08 |
| F-70 | Monomachine Dynamix | NOT STARTED | O-09 |
| F-71 | DPRO-BBOX | DROPPED (D-35) | |

## v0.647 source changes

| Features | Change and item |
|---|---|
| F-07, F-08, F-22 | Live eased slice zoom, sample-selection arrow keys and ONESHOT loop/decimator optimization (BUG-01, BUG-02, BUG-06). |
| F-24 | Relative parameter-lock editing within the selected parameter's range. Held locks retain their individual values (BUG-03). |
| F-30, F-31 | Separate indications for a missed audio deadline, a voice cut and high load (BUG-04). |
| F-11, F-26 | Unquantized DTIM lock input with original ROM half-up delay selection, bipolar send and wet polarity, wet cutoff/resonance and FUNC musical detents (BUG-05, BUG-08, FR-03). |
| F-13 | Pattern routing clears and restores through stock clear/undo (BUG-07). |
| F-01, F-05 | Live MnM track-transpose display and cheaper DENS execution (BUG-09, BUG-10). |
| F-16, F-17 | Optional browser audition follows selection after a debounce (FR-01). |
| F-28, F-72 | Upstream stereo sample import, pool audition and playback, including the high-voice pan mapping and this fork's stereo signal path (FR-02). G-67, G-68 and G-73 verify the SHARC register and status handling in playback and preview. |
| F-03 | New sounds start with zero amplitude attack (FR-04). |
| F-04, F-05 | Upstream machine optimizations with original DSP56300 and SHARC comparisons (FR-05). |

See `docs/v0647-items.json` for test mappings and each item's NOTES in the handoff for provenance and compatibility.

On both SRC pages, holding a grid-recording trig and turning D creates a SAMP lock on the first detent. The held-trig sample picker moves each held SAMP lock by its own encoder delta or by one displayed row for each Up or Down press. OFF and empty slots keep their positions in the list. The first held step supplies the highlighted row.

## v0.648-t1 candidate

| Feature | Change in the candidate |
| --- | --- |
| F-07, F-08, F-28 | Six sample machines use the Digitakt II selector illustration. SRC waveform and slice editor represent the two channels of imported stereo samples independently. |
| F-11 | An ordinary live DTIM turn moves across Monomachine delay-table rows. Held-trig edits retain fine values and FUNC selects note divisions. |
| Sampler TRACK and TRIG editing | Digitakt sample tracks use the stock transpose badge while transposing. The first held-trig SAMP detent inserts a sample lock. TRIG page 2 shows the stock slots. Existing relative parameter locks follow the unheld track encoder. |
| Sample browser | Selected sample actions end with Preview and Auto Preview in both project RAM and +Drive. |
| FX routing | Temporary receiver envelope changes are scoped to the render block. Automatic DSP warnings are removed. The manual load meter and DSP scheduling guards remain available. |

## v0.648-t2 candidate

On both SRC pages of each Digitakt machine, holding a grid trig and turning D opens the sample list on its current SAMP value. The first detent immediately writes the inherited track sample to previously unlocked steps. Existing locks retain their original raw values. Later detents and arrow presses move each held step from its own value. The held drawer keeps the pattern and transport header. NO keeps its step edits and dismisses the list. Pressing D clears the held lock and dismisses it. In the ordinary track selector, NO restores the track's sample.

YES on an occupied held slot confirms it. YES on an empty slot and FUNC+YES on any nonzero slot open Quick Assign. The targets are the steps held when the file menu opened, so the musician can release the trigs while choosing a sample. The file assignment and its cancellation check the original pattern, track and step values. A selected empty bank A slot receives its file without replacing audio in another slot.

## 0.648 T2 RC7

- **F-22, slice editing and playback.** Create Slice Grid keeps the waveform visible, transient detection preserves the requested grid count where possible, and zoom and pan follow both stereo channels. FUNC + RIGHT adds or splits to the right. FUNC + LEFT deletes the selection. SLICE LEN counts from the selected slice. GRID plays adjacent cells through cell 64.
- **F-24, sequencer.** PAGE + TRIG toggles page loops. Held-trig locks retain per-step values. A live knob overdub preserves previously recorded steps.
- **F-11, Monomachine delay.** DTIM bends repeats when the delay time changes, including when a sweep reverses direction. Standalone Delay and both Flt+Dly variants use the corrected timing.
- **Samples.** Marking a file advances to the next entry. Hold encoder A to continue marking files. FUNC + YES opens the SAMPLES manager. The ordinary sampler SRC encoders use a finer response.

## 0.648-t26 test build

- **FX SRC.** One LEV bar follows the LEVEL encoder. The FX track number, page marker and THRU badge remain visible while turning it. A placed FX note shapes the routed input with the receiving track's AMP envelope.
- **Sample selection.** Folder indexing and the extra encoder D scan improve response on DT2 machines. [Changes and remaining hardware checks](../../FIRMWARE.md#v0648-t26)

## 0.648-t28 test build

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-73 | TRIG MODE SLICES on SLICE and GRID tracks, as the Digitakt II's: [TRIG 1..16] play slice page x 16 + k at the track's pitch, keys past the last slice play nothing, PAGE steps 16 slices and wraps, slice keys blue (49) and PAGE 33/10/2, LIVE RECORDING stores an explicit SLCE lock on the recorder's step (overdub replaces it, other locks stay). A manual slice stays with its key when an unlocked sequencer step starts on the same track. Other tracks use TRACKS. | IN (T28 gate passed) | 0.648-t27 | `csrc/sampler/slice_mode.c`, `csrc/sampler/slice_mode.S`, `src/dnfw/waverider/coldfire.py` (block 0.648-t27) | `slicemode` G-79, `slicekeys`, `live-record`, `kbrec` | `docs/t27-slices.md` and T28 `docs/t28-slice-ownership.md`. The mode is not saved as SLICES (O-17) |

## 0.648-t29 test build

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-74 | Voice playhead in EDIT SLICE POINTS and accepted SLICES key selection | IN (T29 gate passed) | 0.648-t29 | csrc/sampler/slice.c, link.c, slice_view.h | G-80 | Current viewport, no other-track fallback |
| F-75 | +Drive audition priority and background editing of long recordings | IN (T29 gate passed) | 0.648-t29 | csrc/sampler/link.c, rec.c, slice_scan.h | G-80 | Preserve project and DSP checksums |
| F-76 | Recordings saved over the second link (DSPI1 <- SPI1, the Digitakt II's request 4): 2 KB pieces by eDMA, each checked by its sum; the old way for a window that fails | PROPOSED (drive lane; drive-l2j on Eugene's unit: 1.08 MB/s, save under 3 s) | 1.0-t990 | csrc/sampler/l2save.c, csrc/l1/l1.asm, link.c (save_window, save_poll, SysEx 33) | G-82 | Differences from the DT2: ARM at the first save, each piece's sum, a 100 ms limit a piece |
| F-77 | Stereo samples on 8 slots with the guard's time: a stereo note claims a slot only with room in the block and no voice left out for half a second (never a note cut for width); stereo recording; per-track STEREO / MONO (FUNC + push D on a sample machine's SRC page, M / S beside the SAMP box); +Drive and TRIM previews in stereo | PROPOSED (stereo lane; 1.0-t961 on Eugene's unit pending) | 1.0-t954..t961 (ep/stereo) | src/dnfw/sampler/stereo.py, program.py, csrc/sampler/rec.c, smp_page.c, link.c, csrc/waverider/page.c (the M / S draw hook) | sttoggle, sharc:stereo, sharc:link+rec+mainrec+pvmix+tdm (3d_rec), test_stereo_budget, test_stereo_toggle_preview | Each sample voice ~20-22k cycles; 8 stereo tracks cost ~10 % of a frame more than mono (t960). Encoder C left free (DT2 OS 1.17's hidden Crossfade). Load-as-mono not done (Eugene: later). |
| F-78 | Sample reader speed-ups, same output bit for bit: the 64 ticks, then a block-wide 2:1 decimator with its state in registers, then level and fades; stereo voices rest when L and R are both quiet after the chain (RLOUD); why each stereo note played mono, counted (REFWHY); a retriggered stereo note takes its own track's older note's slot when none is free (1.0-t964) | PROPOSED (stereo lane; 1.0-t964 on Eugene's unit pending) | 1.0-t962..t964 (ep/stereo 75f3ce03..36cfaf7d) | src/dnfw/sampler/program.py (ticks, decim_block, rloud, quiet_gate, _claim_at_start), stereo.py, tools/dn2diag.py | test_stereo_speedups, test_stereo_budget, sharc:smp, sharc:stereo | t962 on the unit: a voice in stereo 22.2-25.8k -> 20.2-21.5k cycles, the same as its mix; 53 stereo notes in stereo in 30 s (16 on t957). The frames' cache (FRAME_CACHE) is off from t963: the unit's data cache serves those reads. t963 tried a 6,000 reserve for the R pass: the stock chain after the voices costs ~11k a stereo voice, the guard left out 229 notes in 30 s; back to 12,000 in t964. t963: voices 18.3-19.9k. Model, a block: stereo in a slot 15,336 -> 12,588 instructions, mix 12,610 -> 10,397, mono 9,534 -> 8,729. |
| F-79 | TSTRETCH, a sample machine (type 14): heavylight's keyframe stretch (Capicola's engine, keyframer-lab, AGPL-3.0), stereo; SIZE (the leash, K 2^(SIZE/10)); page 2 MODE (2026-12-20): BEAT (CUT OFF/HITS/1/16/1/8/1/4, DCAY, SENS), TONE, TEXT (granular, wsol.c: SIZE, FLUX, SPRD), MLDY (WSOLA, wsol.c, its scorer ws_fast.s); STRETCH's BARS, PLAY, STRT, LEN | PROPOSED (stretch lane; not on a unit) | ep/stretch | csrc/tstretch/, src/dnfw/sampler/program.py render_tstretch, src/dnfw/tstretch/host.py | sharc tstretch, tstretch, hwrules | notes/STRETCH.md (workspace); differs from the DT2: a machine the DT2 does not have |
