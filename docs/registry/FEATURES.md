# FEATURES: what the mod does, and where each part lives

One row a feature, in the current build or not. **since** is the version it first came in (later versions that
changed it follow). **checks** are the gate's steps (GATE.md). **notes** is where the design and the evidence are;
`CHL` is this line's changelog, `docs/CHANGELOG-v0.63-to-v0.637.md` (v0.631 to v0.646), and `FW` is `FIRMWARE.md`
(v0.1 to v0.63). Paths are from the repository's root. The user-facing description of each is the v0.646 manual
(`5-manual` in the release folder).

## In the current build (v0.646)

### Instruments

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-01 | MACHINE SEL: the mod's machines in the SYN column, their order and logos (D-32) | IN | v0.11; order and fx logo v0.645 | `csrc/waverider/page.c`, `csrc/waverider/msel_logos.h` | `machines` G-35, `colsw` G-34 | `docs/machine-list.md`, CHL v0.645 |
| F-02 | FUNC + SYN opens MACHINE SEL on the instrument column from any page | IN | v0.636 | | `colsw` G-34 | CHL v0.636 |
| F-03 | VOICES set to 1 when a machine is picked; the FX machine gets DYN (D-30, D-31) | IN | v0.637; all machines v0.640; FX DYN v0.645 | `csrc/waverider/md_page.c`, `csrc/sampler/rec.c` | `machines` G-35 | CHL v0.640, v0.645 |
| F-04 | Machinedrum: 34 machines (TRX, EFM, GND, PI), page 1 the machine, page 2 AM, EQ, filter, TYPE | IN | v0.11 (PERC); the Machinedrum's own algorithms v0.17; PI v0.24; named v0.634 | `src/dnfw/md/`, `src/dnfw/perc/` | `sharc:decode+map+voice+guard` G-67, `sharc:chords` G-64, `machines` G-35 | `docs/md.md`, `docs/perc.md` |
| F-05 | Monomachine machines: SID 6581, DPRO Wave, DPRO Ddrw, DPRO Dens, VO-6 | IN | MNM-1 and v0.28 | `src/dnfw/mnm/` | `sharc:mnm+frame` G-66, `mnmpages` G-20, `mnmdefaults` G-24 | `docs/mnm.md`, `docs/mnm-recode.md` |
| F-06 | Monomachine FM+ Stat, Par, Dyn | IN | v0.59 | `src/dnfw/mnm/fm.py` | `sharc:mnm+frame` G-66, `mnmpages` G-20 | FW v0.59, v0.60 |
| F-07 | Digitakt II sample machines: Oneshot, Werp, Stretch, Repitch, Grid, Slice, with the DT2's own engine and pages | IN | v0.13; the DT2's engine v0.18 | `src/dnfw/sampler/`, `src/dnfw/dt2/`, `csrc/sampler/smp_page.c`, `csrc/sampler/fmt.c` | `sharc:smp` G-65, `keepsamp` G-15, `playdet` G-21 | `docs/sampler.md`, `docs/dt2-machine-port.md` |
| F-08 | STRT, LEN, LOOP as the DT2's fine controls | IN | v0.48 | `csrc/sampler/smp_page.c` | `fineswap` G-48, `fineknob` G-49 | FW v0.48 |
| F-09 | The FX machine: no sound of its own, carries routed audio through its FLTR effect; IN and OUT on its page | IN | v0.640; held open v0.645 | `src/dnfw/mfx/fxmachine.py`, `csrc/waverider/route.c` | `machines` G-35, `fxload-route` G-11 | CHL v0.640 to v0.645 |
| F-28 | Stereo samples load and play, summed to mono | IN | v0.637 | | `stfmt` G-22 | CHL v0.637; O-10 |

### Effects and routing

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-10 | MnM Chorus, Flanger, Phaser, Ring Mod, Reverb in the FLTR column; page 2 BASE, WDTH, TRIG; INP | IN | v0.632 (first given out in v0.635); rebuilt from the Monomachine's DSP v0.636; one effect a track v0.640; INP works v0.644 | `src/dnfw/mfx2/`, `src/dnfw/mfx/`, `csrc/waverider/mfx_hooks.S` | `sharc:mfx` G-60, `sharc:mfx2` G-61, `fxload-chain` G-12 | `docs/mfx.md`, `docs/v0636-mnm-fx-port.md` |
| F-11 | MnM Flt+Dly: the Monomachine's filter, then its delay; INP and DSND on page 2 | IN | v0.638; the Monomachine's own delay v0.642; INP, DSND v0.645 | `src/dnfw/mfx2/mnmchain.py` | `sharc:mfx2` G-61 | `docs/v0642-mnm-delay.md` |
| F-12 | MnM Filter and MnM Delay (FLTR types 11, 12): still load and play, no longer offered (D-33) | IN, not listed | v0.637; unlisted v0.645 | `src/dnfw/mfx2/mnmchain.py` | `sharc:mfx2` G-61 | CHL v0.637, v0.645 |
| F-13 | Track routing: SETUP > ROUTE AUDIO TO / TRACK ROUTING; up to five targets, no loops; routes per pattern; into the target's chain before its filter; only the chain's last track feeds the master FX | IN | v0.640; into the chain v0.642; master FX from the last track v0.643; per pattern v0.644; own level and at once v0.645 | `csrc/waverider/route.c`, `route_layout.h`, `route_hooks.S`, `src/dnfw/mfx2/program.py` | `machines` G-35 (`scripts/emu_route_screen.py`), `fxload-route` G-11, `fxload-chain` G-12, `seqload` G-56 | CHL v0.640 to v0.645 |
| F-14 | MASTER FX: the [FX] page's title, page marks; YES or [FX] again opens TRACK ROUTING | IN | v0.642; marks v0.645 | `csrc/waverider/page.c` | | CHL v0.642, v0.645 |
| F-15 | STOP twice within a second: hard stop, every effect's tail cut | IN | v0.642 | `csrc/waverider/route.c`, `csrc/sampler/rec.c` | | CHL v0.642 |

### Samples

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-16 | +DRIVE library: 16,384 samples, folders six deep; LOAD TO PROJ, LOAD TRK, SELECT ALL, MOVE SELECT, DELETE, NEW FOLDER; preview | IN | v0.31; folders in folders v0.40; 16,384 v0.45 | `csrc/sampler/lib.c`, `csrc/sampler/smp_page.c` | `drive` G-36, `drivenav` G-38, `lpq` G-37 | `docs/drive-library-plan.md`, `docs/sampler.md` |
| F-17 | The sample list and PROJECT RAM: RENAME, UNLOAD, SELECT ALL, SEL UNUSED, multi-select; a trig held + D opens it for that lock | IN | v0.25; SEL UNUSED v0.45; trig + D v0.636 | `csrc/sampler/smp_page.c`, `csrc/sampler/rec.c` | `samplist` G-32, `multisel` G-26, `unused` G-27, `trigsamp` G-33 | `docs/sampler.md` |
| F-18 | A sample pool per project | IN | v0.38 | `csrc/sampler/pools.c` | `pools` G-51 | `docs/project-pools.md` |
| F-19 | The sample link: sending samples from the computer (web tool, `tools/dn2samples.py`); the kit's samples load first at power-on | IN | v0.14; library v0.31 | `csrc/sampler/link.c`, `tools/web/index.html`, `tools/dn2samples.py` | `link16` G-50, `link16-dead` G-57 | `docs/sampler.md` |
| F-20 | The RECORDER (FUNC + VOICE): SRC, MON, THRES, INTO, R.LEN, R.STRT, ARM; TRIM; ASSIGN | IN | v0.15; its own screen v0.22; MON v0.59 | `csrc/sampler/rec.c` | `recorder` G-19, `recflow` G-29, `rectext` G-42, `thres` G-47, `sharc:link+rec+mainrec+pvmix+tdm` G-68, `sharc:recwhole` G-69 | `docs/sampler.md` |
| F-21 | Recordings kept in +DRIVE > RECORDED; names on the Digitone's own NAME screen | IN | v0.46; NAME v0.54 | `csrc/sampler/rec.c`, `csrc/sampler/lib.c` | `recflow` G-29, `stockname` G-30 | `docs/name-screen.md` |
| F-22 | SLICE: its menu, CREATE SLICE GRID (transients, FUNC + E jumps), EDIT SLICE POINTS (live, zero crossings, deep zoom), locks | IN | v0.19; menus and editor v0.23; editor's requests v0.62 | `csrc/sampler/slice.c`, `csrc/sampler/slice_view.h` | `slice` G-31, `slicefine` G-46, `alloc` G-25 | `docs/sampler.md` |

### Playing

| label | feature | status | since | code | checks | notes |
|---|---|---|---|---|---|---|
| F-23 | Microtuning: KB SETUP's TUNE, TUNING and EDIT; 11 factory tunings, USER 1..8; one tuning a project, per track | IN | v0.61 | `csrc/sampler/tune.c`, `src/dnfw/waverider/tunings.py` | `tune` G-44, `tunerec` G-45 | `docs/microtuning.md` |
| F-24 | Parameter slides: SLD and SLEN on TRIG page 2 | IN | v0.39; on our machines v0.41 | `csrc/slides/`, `src/dnfw/slides.py` | `slides` G-40 | `docs/slides.md` |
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
| F-72 | True stereo output | NOT STARTED | O-10 |
