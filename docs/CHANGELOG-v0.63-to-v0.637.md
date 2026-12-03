# 0.648 T2 RC7 · December 2, 2026

[Changes since 0.646](CHANGELOG-0.648-t2-rc7.md) · [Validation and hardware checks](../FIRMWARE.md#v0648-t2-rc7)

# v0.647 — MNM-FX-ROUTING (2026-11-30)

The M4 full gate cleared RC2, SHA-256 `45da2611c63c1ee296402886cc57fd2bd46446789bc1b4595bac0120d1a6f85e`. Preview preserves processor state across the stock audio-output routine. The corrected preview test checks the saved register values and writes around the reserved memory. See `docs/v0647-items.json` for the full list of 15 changes and `FIRMWARE.md` for the file, source revision, known limits and hardware checks.

## Historical source preparation (2026-11-29)

No build or test run. Changes and remaining gaps are indexed in `docs/v0647-items.json`; per-ID notes accompany the handoff. The generated code is still v0.646, no file is cleared, and this entry is not a release. New source addresses, arithmetic ports, stereo paths and UI behavior require M4 validation and an eventual exact-file full gate.

# Changelog, v0.63 FLEXLEVEL to v0.646

v0.63 FLEXLEVEL (CLEARED TO FLASH 2026-11-19, b73f2179) is the last build gated on this line before
v0.637. The builds below are private. Of them v0.637 (3d4fb3c1), v0.638 (68837769) and v0.639
(e384da67) were cleared to flash, v0.638 and v0.639 each by the full gate's 59 steps on 2026-11-24,
and v0.640 (6a648ede) on 2026-11-25, and v0.642 (bbdbdd23) on 2026-11-26 by the full gate on the owner's
M4 (the bench, below);
v0.644 (de026e06) on 2026-11-27 and v0.646 (7b9f0297) on 2026-11-28, both by the full gate on the M4; v0.643 and
v0.645 went to the owner before the gate, at his word (`-pregate`);
v0.637a..c were sent untested at the owner's word. The git log (`git log v0.63..v0637`) has every
step; this is the summary, newest first.

## v0.646 (2026-11-28): DSP OVERLOAD only for voices that play; a sample voice's floor its own; the bench's QUICK run

CLEARED TO FLASH on the owner's M4 bench, 2026-11-28 06:19 (all 69 steps, 1,153 unit tests, all 12 SHARC runner
parts on this build's section 7, 0a822dfd...; 99 minutes on 10 cores, seven of the quick run's passes reused). The quick
run went first: 17 of 17 in 15 minutes, 04:09. Released as `DN2mod-v0646.syx` in `~/Desktop/sharq/DN2mod-v0646/`
(the build, the changelog since v0.1, the manual, every dependency, and docs/registry), the same file as
`DN2mod-v0646-rc3.syx` (sha256 7b9f0297cc40bec531df6cf256ef45fbc4355024ffb64e285283ad52485ee0d2), which was built
for the owner's M4 bench and read NOT CLEARED until that run. rc1 (b1029f02) and rc2 (b24b172d) were this session's steps, never sent: they also held
the Machinedrum's and the Monomachine's voices to their own cost once they had played, and rc2 failed the runner's
stress step (below). The DSP code is the only change besides the version.

The owner (2026-11-28): "DSP Overload is a persistent error I get"; then "Apply fixes. Voices tend to drop out quite
often but thats probably just me pushing it". From "DSP OVERLOAD, evaluated" (v0.645, below), causes 1 and 3, and the
sample voices' part of 2:

- **DSP OVERLOAD only for a voice that is playing** (cause 1; dnfw.perc.guard ACTIVE). Once a frame, at PERC's
  entry, the guard marks the slots whose voice is sounding or noted this block: a sample machine's ON word or its
  trigger; a Machinedrum or Monomachine voice not resting (its sound under -96 dB for 64 blocks, no note), or its
  trigger. Only those are counted and flagged when they do not fit (the SKIPMASK the unit's DSP OVERLOAD reads),
  struck, stopped or stolen. Any other slot of our types that does not fit is left out quietly, its buffer zeroed
  as before: it is silent anyway. v0.27..v0.645 counted every such slot every block, playing or not, so a slot
  that started late in the frame kept the message up with nothing audibly wrong. The runner's stress step, the
  same scenarios as v0.645's: voices counted left out A 178 -> 68, C 228 -> 74, D 189 -> 70, E 130 -> 31, F 137 ->
  55, G 52 -> 28 (B 4 -> 5: the marking itself takes a little of the frame); our voices' end in the frame later by
  0.004 of it at most.
- **A sample voice is held to its own cost, not the Machinedrum's** (cause 3, and 2's floor; FLOOR_SMP). The guard
  expects each voice to cost 1.5 x its last block, at least a floor: 60,000 cycles (FLOOR) for every voice before.
  A sample voice costs about 20,000 (17,500 on the cost estimate, docs/dsp-cost.md; 20,129 measured in a note's
  first block), so it was cut for 40,000 cycles it never needed, and every sample voice playing held 60,000 back
  from the Machinedrum's and Monomachine's voices (RESERVE). Now 30,000 (x 1.5 of what it costs) in both. The
  Machinedrum's and Monomachine's voices keep FLOOR: rc1 and rc2 held them to their own cost x 1.5 once they had
  played in their note, and in the runner's stress step G (twelve P-I voices whose machine a p-lock changes every
  step, a SID, an ONESHOT) a P-I voice whose machine got dearer between blocks ran past PERC's share of the frame,
  into the ONESHOT's, and the ONESHOT was left out: the guard's v0.49 promise (a sample voice is never starved by
  PERC's) broken. With FLOOR kept for them, G passes as on v0.645.
- **Not changed: the limit** (cause 2's main part: TAIL held at its peak, P/8 kept spare, the floor P/4). The MnM
  effects keep their own deadline because the voices' TAIL includes them (dnfw.mfx2.program); taking them out of it
  would let our voices spend the effects' time, and an overrun is the loud click the owner said must never happen
  (v0.637). A dropped voice is the guard working; an overrun is not.
- Found here (scripts/emu_fx_load.py, 24 blocks, the unit's frame timing modelled), v0.645 -> v0.646: **C2+6FM**
  (ONESHOT -> MnM Filter -> an FX track's Reverb, six FM Tone tracks): the ONESHOT left out from its second block,
  stopped at its third, and counted every block after -> none left out. **C2+8FM**: left out and counted every
  block -> left out in its second and third blocks (stopped), then nothing counted: with eight FM tracks the frame
  is 85 % full before our voices finish, the limit at its floor, and the guard keeps an eighth of the frame spare.
  C4+4FM (0.905 peak) and C2v (0.722): none left out. No frame overrun anywhere.
- Gate (scripts/sharc_waverider_m5.py, step 3g): the skips counted while a voice is in its note, two (then it is
  stolen, and resting, left out quietly; v0.645 counted every block after); an ONESHOT with 45,000 cycles of the
  frame left (under FLOOR, over FLOOR_SMP) plays on, block for block as with the clock still, none left out; with
  20,000 (under FLOOR_SMP): left out, stopped at its second, two skips, silent after. Run here on rc3: guard PASS,
  stress PASS; the fast steps (preflight, code-fresh, rebuild, dsp-identity, hwrules, symbols, coldfire,
  overbridge) PASS; the unit tests that touch the DSP's voices (below).
- **The bench's QUICK run** (owner: "apply a QUICK run for me to do"): `run_m4_quick.command` (or `run_m4.command
  quick`) runs 17 of the gate's steps, the ones a DSP-only change reaches (bench/inside.sh QUICK_STEPS: the fast
  steps, unit, meter, the SHARC runner's guard, stress, chords, smp, stock and mfx2 parts, fxload-load), about 20
  minutes on the M4, and never the full gate: SUMMARY.txt says QUICK RUN PASSED or FAILED and clears nothing
  (summary.json "cleared": false). Its passes are kept, so the full run of the same build afterwards skips them.
  bench/sharc_guard.py checks the SHARC parts it ran (and only those) against the build's DSP image.

## v0.645 (2026-11-27): routed audio at its own level; FX page marks; FX its own section; MnM F+D's INP; seqload

NOT CLEARED: built as `DN2mod-v0645-rc4.syx` (sha256 e6792bbf2dc13cbf64112440fd6be9ced2f88659a58433766b1ab1379d38478e;
rc1 and rc2 were this session's steps, never sent; rc3, 1312172c, was sent to the bench and never run: rc4 is rc3
without the YES:ROUTING text, the DSP section the same) for the owner's M4 bench. The
owner allowed targeted runs here (2026-11-27: "As long as they are not full SHARQ and cold fire test runs that
evaluate every single component"); what ran here is named with each item.

The owner's spec (2026-11-27, "Digitone II FX integration and DSP validation") and his notes, each as built or
found:

- **"A bitcrushing-like artifact appears when I route it through the Monomachine filter ... Record when the
  artifact first appears, the peak CPU load, and the overrun count for each configuration"**:
  `scripts/emu_fx_load.py` plays the passage (an ONESHOT on the BEAT sample) on the SHARC emulator with the
  unit's frame timing modelled (the guard and the effects' deadline decide as on the instrument), alone, into an
  FX track with MNM FILT, then on into REVERB, MNM F+D, a five-effect chain, and with FM Tone tracks playing.
  Found: no frame overrun, no voice left out and no effect block left dry up to the five-effect chain (84 % peak);
  MNM FILT open equals an exact float filter on the DSP's own coefficients to -123 dB, float32 rounding (no crush in the filter);
  the routed copy is exact (one gain, no lag, no doubled or missing block); every DDR write of the effects is in
  their rooms or in the tracks' own blocks (where an FX machine's own sound is silenced; by the program counter,
  our code only). And: **routed audio came out about 24 dB under its own direct sound**. Every voice's chain has a
  fixed gain besides its VOL (+4 dB, then the DC blocker's -24 dB: x 0.0991, the headroom for sixteen voices);
  a source's audio had been through its own chain and went into the target's before that one's chain: twice.
  The hop now undoes it (dnfw.mfx2.program CHAIN_GAIN): a routed sound plays at its own level, less the FX
  track's amp. The artifact itself was not reproduced in the emulator.
- **"When a track is routed to FX, mute its direct output immediately and pass its audio to the destination ...
  before another trig occurs"**: measured (R1: the route put in and taken out mid-note): the source is silent
  from the block the record arrives, the FX track carries it from the next block (0.67 ms), the source is back
  in the block the route goes. The FX machine's amp gated what came in: silent once its note was let go, back
  to its attack at each of its trigs (the voice a new note goes to starts from nothing). It is now held open, at
  full, while routed audio comes in (dnfw.mfx2.program _amp_hold, from ping's inject; the amp's state read in
  the runner); any other machine receiving routed audio keeps its own envelope.
- **"Keep the Yes: Routing cue readable when an encoder displays its parameter name and value. Add a page
  indicator on the right"**, then (rc4) **"please remove the yes: routing text as it's just visible in page 2"**:
  two page marks at the right edge, the FX page 1 of 2, TRACK ROUTING 2 of 2, kept while a knob shows its
  value; the YES:ROUTING text (v0.643) is gone, and with it rc3's keeper of the bar's MASTER FX (it was there for
  the text: stock's bar as before). YES and [FX] on the FX page still open TRACK ROUTING. Checked here on rc4's
  power-on: `scripts/emu_fx_cue.py` (the marks, no text in the bar: PASS, a part of the gate's machines step)
  and `scripts/emu_route_screen.py` (PASS, its v0.643 fact now: MASTER FX and nothing right of it).
- **"Swarmer -> spacer -> FX -> spacer -> Machinedrum -> SID"**, and a new FX logo ("I need the FX icon to look
  like this. Scaled properly": his picture of an italic fx, box-filtered to 30 x 28, its proportions kept,
  centred above SYN): FX after Swarmer, a section of its own (the group function moved to the machines chunk:
  its 34 bytes had no room for a test). Checked here: MACHINE SEL picked Swarmer, FX, Machinedrum, SID one DOWN
  apart (PASS).
- **"add a spacer between Equalizer and Chorus"**; "MnM Chorus" etc.; "keep filter plus delay and remove the
  other two": the FLTR list has stock's six, a divider, then MnM Chorus, MnM Flanger, MnM Phaser, MnM Ring
  Mod, MnM Reverb, MnM Flt+Dly. MnM Filter and MnM Delay stay types (loaded, played, named), only not offered.
- **"Filter does + delay needs an input knob as well ... use one of the free spots on page 2"**: page 2's E is
  INP (0 as before, 127 x4, +12 dB), F the delay's send DSND (127 as before, 0 none: the filter alone). They are
  the records stock's band filter reads as BASE and WIDTH; ping holds that filter open on an MNM F+D voice.
- **"test the Mono Machine reverb with the routings on Digitakt instruments within (Sampler instruments)"**: S1 a
  ONESHOT into an FX track with REVERB, S2 a ONESHOT and a REPITCH both into it, S3 REVERB in the ONESHOT's own
  filter slot, S4 S1's route put in and taken out mid-note. Run here on this build's section 7 (120 blocks
  each), all PASS: no frame overrun (peak load S1 0.731, S2 0.797, S3 0.718, S4 0.700); the sample machines
  silent on their own and heard through the reverb; S1's route one gain (124.72, the hop's), no lag; S2's two
  sources summed into the reverb's input, each at that same gain (124.72), nothing else in it (-148.5 dB);
  the reverb's wet there (S1 -23.8, S2 -23.9, S3 -24.6, S4 -21.3 dB of its output no short filter of its input
  makes; its start-up fade, 93 ms, is set as passed, as on a unit playing for a while); S4 switched in and out
  mid-note as R1. The harness's REVERB was silent before that (the fade outlasted 120 blocks): a harness fix.
- **Gate**: four new steps, `fxload-route`, `fxload-chain`, `fxload-sampler`, `fxload-load` (scripts/emu_fx_load.py
  --check): no frame overrun anywhere; no voice left out or effect left dry on the light configurations; R1's
  and S4's switch; MNM FILT exact (-123 dB here: float32's rounding); an FX track's notes moving voice to voice
  with no silent block (0 here); the sample machines heard only through the reverb, each route one gain (S2:
  both at once); the reverb's wet there; every DDR write of our pass in its rooms or the tracks' own blocks. Run
  here on the final DSP code: R1, C5, C1o PASS; S1..S4 PASS (fxload-sampler as the gate runs it). rc4: a fifth,
  `seqload` (below).
- **"sequencer checks under load"**, then (rc4) **"Just do a sequence test and get the run ready"**: a new gate
  step, `seqload` (scripts/emu_seq_load.py), one fixed scenario with the audio interrupt at its real rate (the fuzz
  step's): track 1 (a ONESHOT, its arp on) routed to an FX machine on track 9 through TRACK ROUTING; PLAY;
  KEYBOARD and [TRIG] 1 held while it ticks (the arp ran); the FX page, the ARP page and KEYBOARD's setup up
  while it plays; A02 cued with PTN + [TRIG] 2, playing at A01's end; A01 cued through stock's cue routine (as
  songs and chains cue); SONG pressed and held (SELECT SONG). Found: the sequencer switches the pattern in its
  ISR, and what points the live kit at the new pattern's kit does not run in this emulator (A02 played on A01's
  kit, with or without a kit in the cue's entry). Our routes follow the pattern by the pair (route.c
  rt_pattern): while the two disagree the routes stay A01's (no half switch), and with the live kit set to A02's
  as the unit sets it, the audio interrupt's rt_follow took A02's routes up and sent them (none), and A01's back.
  Run here on rc4: PASS; 3,978 audio frames, the ISR at most 57,131 of its 75,000 instructions (mean 41,579),
  none over.
- **Eight FM tracks** (owner: "make one of the tests loading eight FM tracks and inspect what causes the load"):
  C2+8FM ran its FM tracks past track 16 (9..16); now on the tracks the chain leaves free (1, 2, 3, 6, 9..12),
  C2+4FM and C4+4FM unchanged. Run here (24 blocks): peak 0.873, mean 0.854, no frame overrun, but our guard
  left one of our voices out in every block: its limit fell to its floor (a quarter of the frame), stock's work
  after our voices (the FM voices, the mixer, the send effects) leaving it no more. **Corrected 2026-11-28:**
  this said the voice left out was silent. It was the routed ONESHOT itself (voice 1; the guard's SKIPMASK,
  recorded since): played in its first block, left out in its second, stopped for the rest of its note in its
  third (STRUCK), and still counted left out every block after, stopped. The harness's timed-versus-still
  comparison could not see it: in the load-only configurations (C2, C4 and their +FM forms) the downstream FX
  voice is one the snapshot leaves silent. See "DSP OVERLOAD, evaluated" below. Where a frame goes (medians, of the frame, by the
  harness's landmarks): stock's mixing stage (its mixer to the mix's end) 0.35, the same in every
  configuration; the voices about 0.28 with no FM track, each FM track about 0.02 more; our effects pass 0.007
  empty, MnM Filter 0.017, MnM Flt+Dly 0.030, MnM Reverb 0.060, chorus, flanger and phaser about 0.028 each; a
  route's hop about 0.004.
- **rc4's M4 run** (2026-11-27 20:50, 150 min; results zip DN2-results-DN2mod-v0645-rc4-20261127-2050): the FX
  load steps at full length, peak (mean), no frame overrun, no voice left out, no effect left dry anywhere: C0
  0.667, C2v 0.748, C3 0.701, C4v 0.780; R1 0.657, C1 0.688, C1o 0.688, C5 0.687; S1 0.731, S2 0.797, S3 0.718,
  S4 0.700 (as here, to the digit); C4 0.841, C2+4FM 0.840, C4+4FM 0.930 (0.897), 48 blocks. seqload: 3,978
  frames, the ISR at most 57,131 of 75,000 instructions, as here. Between C4+4FM (none left out) and C2+8FM here
  (one left out a block) is where the guard starts leaving voices out.
  68 of 69 steps passed; the machines step failed on one fact, the FX machine
  (21) picked on track 1 from its new place in MACHINE SEL left VOICE SETUP's VOICES at DYN (v0.640 set it to 1,
  and v0.644's run saw 1). The owner: "i wouldnt consider that a fail. i think that has no effect. thats a
  change that can be made without a check". The sweep no longer checks the FX machine's VOICES
  (emu_machine_sweep.py VOICES_ANY); the firmware is unchanged (rc4, the same sha256), and the next run reuses
  every pass whose inputs did not change, so only the machines step runs again.
- **Delivered without CLEARED TO FLASH, on the owner's call** (2026-11-27 23:03: "I want a build to be made from an
  output from THIS run, I would consider it Passing"): `~/Desktop/sharq/DN2mod-v0645-pregate.syx`, rc4 byte for
  byte (e6792bbf...), with `DN2mod-v0645-pregate-README.md`, as v0.643's pre-gate build was. A rerun with the FX
  machine's VOICES not checked would clear this exact file.
- **Not yet**: Monomachine Dynamix; a p-lock check and the heaviest set-up test (the owner, rc4: not needed).
- **DSP OVERLOAD, evaluated** (owner, 2026-11-28: "DSP Overload is a persistent error I get"). The message
  (csrc/sampler/link.c smp_load_warn) says DSP OVERLOAD whenever the DSP's voice guard (dnfw.perc.guard) left any
  of our voices out in the last half second, whatever the load; the number after it is the meter's (a frame's
  busy share). DSP LOAD HIGH is the meter at 90 or more with nothing left out. What makes the guard leave voices
  out, by `emu_fx_load.py` (the guard's words recorded each block since; `DNFW_FXLOAD_LIMIT` a diagnostic):
  1. **Every slot of our machine types is checked every block, playing or not, against at least 60,000 cycles**
     (FLOOR, 9 % of a frame; a playing ONESHOT measured 20,000). A slot that starts late
     fails every block and is counted every block: C2+6FM's ONESHOT, stopped after its second miss, was still
     counted left out in each of the next eight blocks. So the warning persists with nothing audibly wrong, and a
     voice that is playing really is cut: one silent block (0.67 ms), then stopped for the rest of its note
     (sample machines, STRUCK) or stolen (Machinedrum and Monomachine machines, two strikes).
  2. **The limit is pessimistic.** LIMIT = min(0.6 P, max(P - TAIL - P/8, P/4)); TAIL, everything after our
     voices, includes our own MnM effects pass (which keeps its own deadline) and is held at its peak for
     seconds. With MnM Filter into Reverb it sits at its floor, P/4 (166,666 cycles), in every harness
     configuration (C2v, C4v, C4, +FM): a sample voice must then start within 106,666 cycles of the frame's
     start. With the limit at 0.6 P instead (C2+8FM, `DNFW_FXLOAD_LIMIT=400000`): nothing left out, the frame
     ending at 0.90 of its time, no overrun. The voice did not need to be cut.
  3. **Our voices start late**, after stock's render work (on the unit about a third of the frame, the split
     timer of 2026-09-30, docs/sharc-load.md; in the harness each sounding FM voice moves them about 14,500
     cycles: 6 FM tracks and the ONESHOT is left out, 4 and it is not). Machinedrum and Monomachine voices have
     less again: LIMIT less 60,000 for every sample voice playing or triggered (RESERVE, at most 3/4 of LIMIT);
     with two sample voices and the limit at its floor that leaves them 46,666 cycles (three or more: 41,666),
     under their own 60,000: they are left out every block.
  4. **The load itself:** stock's DSP is busy about 63 % of every frame whatever plays (docs/sharc-load.md);
     MnM Reverb adds about 6 %, Chorus, Flanger, Phaser, Flt+Dly about 3 % each, MnM Filter about 2 % (harness).
  On the unit: DSP OVERLOAD with a number well under 90, or showing with the sequencer stopped, is 1 and 2, not
  the DSP's time running out. Not fixed in this build.

## v0.644 (2026-11-27): the routing screen follows the pattern; a hop's level by its voice; INP works; the bench

CLEARED TO FLASH on the owner's M4 bench, 2026-11-27 14:51 (all 64 steps, 1,149 unit tests, every SHARC part on
this build's section 7, 68e5dd70...; the first rc2 run's clearance was withheld: four SHARC parts had been reused
from older DSP code, see bench/sharc_guard.py). Released as `DN2mod-v0644.syx`, the same file. Built as `DN2mod-v0644-rc2.syx` (sha256 de026e06793be71a8b7411283af6067e75e92dbafeb4ebb208b4f98253841895),
for the owner's M4 bench (rc1, 289f6906, without INP on MNM DLY, ran first). Here: built with the bench's own toolchain (the same GCC 13.3.0 and selas; v0.643 rc3
rebuilt here byte for byte first), the ColdFire C through GCC's analyzer and strict bounds warnings as errors
(clean), pyflakes over the Python (nothing real). No test was run here (the owner: "strictly on the M4").

The owner's list (2026-11-27), each item as built or as found:

- **"Track routing visual doesn't update for each pattern ... make sure if this is either a visual error or a
  DSP routing error"**: a visual error. Each pattern's routes were taken up when the pattern changed (the audio
  interrupt, rt_follow) and sent to the DSP, but nothing asked TRACK ROUTING to draw again: left open across a
  pattern change it showed the last pattern's routes (and [TRIG] lights) until a key was pressed. The UI loop
  (rt_watch) now re-plans and redraws it as soon as the pattern changes, and redraws it when the route record
  changes from anywhere. Its title names the pattern whose routes it shows (TRACK ROUTING A01); no name means
  the pattern playing is not known (then the routes are not being kept per pattern: tell Claude). Gate: the
  route check opens TRACK ROUTING, changes A01 > A02 > A01 under it, and requires a redraw each time with that
  pattern's routes (rt_pat_redraws).
- **"Whatever changes you've made to the FX instrument channel has broken it (or routing), now the audio is way
  too quiet"**: v0.643's hop gain undid the VOL of the record at the target TRACK's number. The DSP's records
  are per voice slot, so on the unit, where a track's voice need not be the one with its number, each hop undid
  another voice's VOL (louder or quieter, by whatever that voice held). It now undoes the VOL of the voice the
  routed block goes into (the one whose chain applies it). Every model test had each track on the voice of its
  own number and could not see it; a new one puts track 1 on voice 6.
- **"Ensure the input knobs work on each of the Monomachine effects ... the INP knob is supposed to also just be
  another gain control"**: INP (H) on CHORUS, FLANGER, PHASER and REVERB was named and read since v0.640 but no
  effect used it: it did nothing. Now the track's audio (and what is routed into it) is multiplied by
  (INP / 64)^2 before the effect: 64 unity (untouched, so every older project sounds as before), 127 about x3.94
  (+11.9 dB), 0 silence. v0.644 rc2: MNM DLY too, on its H (unused until now). MNM FILT and MNM F+D keep H as WOFS
  (the Monomachine's FILT page has no INP). It never worked before: v0.640's notes and comments claimed it, but no
  effect read the knob (checked against the v0.640 source in the owner's sharq folder).
- **"Ensure that decibel levels aren't lost once routing occurs, just because a saturator was put on it"** (the
  owner: the master DRIVE on the [FX] page; only the last track of a chain heard, as v0.643): the master drive
  acts on the mix, after the chain, so it sees what the last track gives it; with the hop gain above each hop
  gives back what came in again. Not measured here.
- **"Ensure that sample bank A is protected ... it was bit crushing a lot. Might just be overruns"**: every DDR
  region our DSP code writes while it runs, checked against the sample pool: the effects' rooms (v0.642 doubled
  them to 4 MB) end at 0x81800000, the Machinedrum's lines at 0x82220000, the pool starts at 0x84000000; the
  effects' tables and the route record sit in rooms the pool keeps for them. Nothing overlaps. The build now
  refuses any change that would (dnfw.waverider.dsp.check_runtime_ddr). Overruns (the DSP past its frame) are
  what DSP LOAD HIGH / OVERLOAD says (v0.643): if the sampler sounds crushed while it shows, that is the cause.
- **The level/data knob on an FX track "does nothing"**: not found in the code (LEVEL reaches the FX machine's
  voice through the scatter as any track's). Open: which track, routed or not, and what plays into it.

The bench (`~/Desktop/sharq/DN2bench`, owner: "utilize all 10 cores in parallel ... If a parameter fails, that
should not entail a full run redo ... If any one run is slower than the other, you need to reevaluate how to
inspect that criteria"):
- `bench/sched.py`: every step (each SHARC part its own) as many at once as the cores and memory allow, longest
  first, from what the last run measured (each step's time and peak memory, kept in `results/costs.json`); a
  failed step runs once more at the end (a pass then is FLAKY, said, never hidden); a hung one is stopped at its
  time limit (TIMEOUT). Checked here with stand-in steps (DN2_DRYRUN), never the firmware.
- the machines step (96 min of the last run, every other step done by minute 54): its parts at once from one
  power-on: our tracks' pages, MACHINE SEL in five shards, the FLTR list in five, ROUTE AUDIO TO; each runs
  whatever another found (rc3's ROUTE AUDIO TO never ran: it waited on the FLTR sweep). Each shard picks the row
  before its first again, so every change from one row to the next is still made.
- SUMMARY.txt names each failure with the lines that say why (the gate's [FAIL], every FAIL row of its checks and
  of its sub-runs), its logs and screens; FAILURES.txt has each one's full context.

## v0.643 (2026-11-26): serial routing's level; the master FX from the last track; YES on the FX page; each pattern its own routes

NOT YET GATED: the full gate runs on the owner's M4 bench (`DN2mod-v0643-rc3.syx`; rc1 without the load
warning; rc2 failed FLEX out and the FLTR sweep's RING MOD knobs there; rc3 passed every step but that
one: RING MOD's TRIG stayed ON after its turn, every screen before it byte for byte v0.642 rc3's, the
pick alone passing here. The machines check now makes a turn that changed nothing once more and says so;
the firmware under test is rc3's, unchanged). Here, on rc1's code (rc2's warning: the meter step and the tuning record again): the gate's quick checks (preflight, code-fresh, rebuild, DSP identity and hardware rules, symbols,
ColdFire, Overbridge), the unit tests nearest the changes (128), the DSP's models (bit-exact), and the
ColdFire emulator's route screen, tuning record, slides (build and stock, compared as the gate does) and
UI fuzz with the real-rate audio interrupt (3 of 3); no SHARC run (the owner: "No, models only").

The owner's list (2026-11-26), each item as built or as found:

- **"track volume inconsistent when serial routing"** (asked: quieter each hop). Each hop went through
  the receiving track's AMP, whose VOL gain ((VOL / 32768)^2: 0.7385, -2.6 dB, at the init sound's
  VOL 110) took its share again at every hop. What goes into a receiving track is now divided by that
  track's VOL gain, so its AMP gives back what came in: 1 > 2 > 3 is as loud at 3 as at 2, whatever
  their VOLs. The receiving track's filter, envelope and LEVEL still act on it; only below VOL 32
  (-24 dB, the floor) does its VOL turn the routed audio down with it. The division is a guess on the
  float's bits and three Newton steps (`dnfw.mfx2.program._hop_gain`), in the model to the bit.
- **"master fx should affect the last track in the routing chain"** (asked: only the last track). A
  track that routes into another sends nothing to the master FX (DEL, REV, CHR) itself: its audio
  reaches them through the last track of its chain, with that track's sends. The source's lanes are
  cleared in our pass, before stock's sends read them.
- **"verify if too many p-locks freeze the unit"**: not reproduced. The slides check now fills the
  pattern's whole lock pool (80 records, every one locking all 128 steps; on the build two of them
  SLIDE and SLEN, on at every step), runs every step's trig as the note block does (the builder and
  the applier, ours hooked in) with a real frame after each, then SAVE and LOAD, and a new lock with
  the pool full: everything returns, the lists' spare tail (the arp's and ours) is never reached by
  stock's entries, the pool comes back whole, and the new lock is refused at once. One cost found and
  cut: a SLIDE trig searched the slots it had taken for every locked entry (74 locked slots: 2,700
  compares in the frame interrupt; the busiest trig 4,555 blocks against stock's 718). A bit per slot
  now: the same slots in the same order, so the same sound.
- **"holding down ptn brings up A??, no message menus for pattern clear etc"**: nothing removed. On the
  emulator, with the keys held together as fingers would (PTN, FUNC and the transport keys share one
  key channel: the earlier probe pressed them one at a time), stock and the build show the same
  screens: A?? while PTN is held (stock's own), "Cleared 1 sequence!" (PTN + FUNC + PLAY), "Copy
  Pattern A01" (+ REC), "Pasted 1 Pattern" (+ STOP), the BANK / SELECT PTN box after the release, on
  stock's pages, the FX page and our machines' pages alike. One screen said nothing: TRACK ROUTING,
  which is drawn whole, over stock's title bar (the operation itself still happened). Its bar now says
  a message stock says while it is up, for as long as stock shows it (stock's title object, 0x446478c8:
  the text at +72, its countdown at +76). Nothing redrew this screen when stock spoke with PTN held, so
  the UI loop watches that object and asks for the redraw. A page's name said just before it opened
  (MASTER FX) is not shown. The other difference is PTN + YES / NO, which is DIRECT JUMP (v0.39):
  DIRECT JUMP ON / OFF and the box stays, where stock closes PTN mode.
- **"in FX menu, if (YES) is pressed, should bring up the pattern routing menu. FX menu should state
  YES = Track Routing somewhere, where it wont conflict with other ui elements, must be small"**: YES
  on the FX page opens TRACK ROUTING ([FX] again still does), NO goes back. The page's title bar says
  YES:ROUTING in the small font, right of MASTER FX, where the bar is empty; it is drawn only while the
  bar shows the page's own title (a message, a value or the pattern's name there is left alone). YES with
  FUNC or a [TRIG] held stays what it was.
- **"Track routing should be remembered when patterns change. each pattern should remember what has
  been assigned"**: each of the 128 patterns has its own routes. TRACK ROUTING edits the playing
  pattern's; when the playing pattern changes, its routes are taken up within one audio period (the
  audio interrupt, and the UI loop as well), so its first step plays with them. A pattern whose routes
  are the ones playing (most: none) builds nothing and sends the DSP nothing (rc3: rc2 rebuilt and
  re-sent them at every change, and the gate's FLEX-out check, nothing sent while a track plays,
  failed on the M4 bench). Kept with the project
  in a block of its own on the +Drive (0x6E0800 + 18 p, two copies of 9 sectors, written in turn two
  seconds after a change, beside the tuning record; docs/memory-map.md), read on LOAD and at power-on,
  carried by SAVE AS, cleared by NEW; a copy that does not check out is refused and the other used. A
  project saved before v0.643 plays the routes it had in every pattern. ERASE MOD DATA does not clear
  these blocks yet, as it does not clear the tunings.
- **"inspect and find out potential areas for overruns, remedy (must not affect dsp)"**: the ColdFire
  C (21,500 lines) compiled again with GCC 13's static analyzer and its strictest bounds warnings
  (`-fanalyzer -Warray-bounds=2 -Wstringop-overflow=4 -Wformat-overflow=2`): no warning in any file.
  The new block's reads and writes check their sectors as every other writer does (`rp_in`), and a
  read that does not come back the same is not applied. Nothing on the DSP changed for this.
- **"conflicts between assigned digitakt samples and new additions ... bitcrushed when assigning samples
  to oneshot"** (the owner: samples already on the +Drive, slots A01..A06, the BBox samples): not
  reproduced. The BBox sounds are the Monomachine's own 12-bit drums; the ONESHOT reads a sample through
  the DT2's 6-tap interpolator at 96 kHz, so a low rate alone does not crush it. Open: whether the
  browser's preview (FUNC + YES) of the same slot sounds clean, and what the track's BR and SRR are.
- **The DSP near its limit, said** (the owner: "if too many are assigned, the machine starts to tweak
  out ... Warn if getting close to what is going to cause lag (temp warning screen)"): when the DSP's
  load meter (v0.32: the last half second's busiest) reaches 90 %, or its guard leaves voices out for
  time (the lag itself), stock's title bar says DSP LOAD HIGH (93) or DSP OVERLOAD (100) for its two
  seconds, at most every five seconds, on any page (TRACK ROUTING too). Nothing changes on the DSP:
  the reading was already there (FUNC held on the PERC and Monomachine pages shows it). Only the DSP is
  watched; the ColdFire's own time is not measured on the unit.
- **"P locks dont range up and down when knob is adjusted after p lock is set"**: on the emulator the
  build does what stock does. With the trig held, the lock moves up and down with the knob (ONESHOT's
  STRT and its FLTR FREQ on the build; FM's on stock); with no trig held the knob moves the track's
  own value and every locked step keeps its lock (Elektron's locks are absolute).

Also: the emulator probe's direct calls run (they ran nothing: the fast stepper's spent budget stopped
them at once); the tuning check's facts 10..15 (the routes' blocks), the route check's v0.643 facts.

## v0.642 (2026-11-26): routing into the chain; the crashes; STOP twice; MASTER FX; the MnM delay

CLEARED TO FLASH (2026-11-26 14:44, the full gate on the owner's M4 bench): `DN2mod-v0642.syx`
(built as `DN2mod-v0642-rc3.syx`, the same bytes), sha256
bbdbdd23e77f6f21ec556346cc6ae57c3c9036dc8f87198e2580f88cee82909c. All 59 steps, 1,141 unit tests.

The owner's list (2026-11-25 17:16..19:42), each item as built:

- **The crashes** (a VOICES change with ONE SHOT and banks on track 2; two-hop routing; no audio
  after). An effect forgotten and started again could leave its room's clearing with a count of
  0, and the DSP's loop on that count ran forever. The start now clears its room again unless its
  own clearing is under way, and every loop on a register count skips itself at 0 or less.
- **Routing joins the chain** ("The routed audio needs to join before the chain. That way, it shares
  the effects on the track it's routed to. Pre"). What a track sends (its own effect included: "the
  routed track's effects are on top") goes into the receiving track's newest voice before that
  voice's chain: its filter, BASE/WDTH, AMP, overdrive, pan, level and sends, then the track's own
  effect. So BASE/WDTH and AMP work on the FX machine's track, and the FX machine takes regular
  instruments.
  - The receiving track's AMP gates it: it is heard while that track's amp is open (a trig, with
    HOLD or SUS for a held sound), as its own voice would be.
  - It goes in mono, one block (0.67 ms) later per hop.
  - The source is silent itself; its own sends still sound.
  - A voice moved to the receiving track by a VOICES change takes routed audio only once it has
    played for that track. Before, it kept its old track's pan, which lost the right channel.
- **SETUP:** ROUTE AUDIO TO is the TRACK section's first row.
- **TRACK ROUTING:** its title bar is drawn as stock's: TRACK ROUTING, and ROUTE 1 TO 2 3 while a
  [TRIG] is held. [FX] pressed again on the FX page opens it; NO goes back.
- **MASTER FX:** the [FX] page's title.
- **STOP twice** within a second is a hard stop: every effect's tail is cut.
- **FUNC + turn:** our controls move in quarters of their range as the knob travels (PERC's first
  control keeps stock's octave jumps).
- **The MnM delay** is the Monomachine's own (its kernel A; `docs/v0642-mnm-delay.md`): DTIM from
  its table, long times past its line, its time glide when DTIM moves, its HP and LP, no
  bit-crush. A p-locked low DTIM no longer cuts out. Not done: 2x oversampling.
- **OUT boxes:** the gate checks five on the FX machine's page.
- **The M4 bench** (`~/Desktop/sharq/DN2bench`): the gate itself, run on the owner's Mac in the Linux
  this gate has always passed on, every step side by side. Its first runs found a stale `perc.asm`
  (rc2) and three checks that read the screen before it redrew or relied on a passing pop-up (rc3).

## v0.641 (2026-11-25): the FX machine's IN and OUT numbers centred

The owner, 2026-11-25: "center the numbers of the tracks ins and outs on the FX instrument to its
bounding box".

- **The FX machine's page** draws its IN and OUT boxes 11 x 11 (v0.640: 12 x 12). The font's numbers
  are 5 rows high and 3 or 7 columns wide, so a 9 x 9 inside centres them exactly: 2 rows above and
  below, 3 columns each side of a one-digit number, 1 each side of two digits. In a 12 x 12 box they
  sat half a pixel low and right. Six boxes still fit (x 50..126).
- **The gate's routing check** (`scripts/emu_route_screen.py`) now opens track 1's FX machine page
  after the routing. It reads the OUT box that 1 > 2 puts there off the screen and requires its
  number equally far from either side and from the top and bottom.
- Nothing else changed: the DSP program (section 7) is byte for byte v0.640's.

## v0.640 (2026-11-25): one effect a track; ROUTE AUDIO TO; the FX machine; the CPU

CLEARED TO FLASH (2026-11-25 12:15): `DN2mod-v0640.syx`, sha256
6a648edec5683f105dd6e2fccae940881a96ab561b41bf2ca7e614a644cd17e5. The owner asked for it at 07:53, while the gate was
still running (as `DN2mod-v0640-pregate.syx`, the same bytes); the full gate passed on it at 12:15.

The owner's v0.640 list (2026-11-24/25), each item as built:

- **CPU.** The load came from the effects running once per *voice*. A track with VOICES above 1
  (DYN, chords, unison) ran its CHORUS 4, 8 or 16 times. The DSP model's instructions a block,
  effects only, for one track:

  | effect | voices | v0.639 | v0.640 |
  |---|---|---|---|
  | CHORUS | 1 | 10,000 | 11,200 |
  | CHORUS | 4 | 40,000 | 12,400 |
  | CHORUS | 16 | 160,000 | 17,200 |
  | PHASER | 16 | 170,200 | 17,800 |
  | MNM DLY | 16 | 87,100 | 12,700 |

  The frame is 666,667 cycles, and stock's own silent frame uses about 416,000 of them (62 %).
  - Each Monomachine voice costs 34,000 to 78,000 cycles. It is the other big share, and VOICES
    now starts at 1, so a machine no longer takes several voices unless asked.
  - An effect with silent input, no note, and its own output under -138 dB for 1,024 blocks
    rests. It then costs a scan of its input until the next sound or note wakes it with its state
    intact.
  - The per-track bookkeeping costs about 3,300 instructions a block with no effect anywhere.
  - Nothing in an effect's arithmetic changed: the GOLD hashes at 48 kHz are unchanged.
- **One effect a track.** The track's voices are summed onto one voice (its carrier) and the
  effect runs there once. A track's old effect is forgotten as soon as a new one starts clearing
  its room, so turning the slot back starts it clean.
- **SETUP > ROUTE AUDIO TO** (the TRACK section's last row, on TRACK LAYERING's screen):
  - To route a track, hold its [TRIG] and press its targets' [TRIG]s; press a target again to
    remove it.
  - A source goes into each target's effect and is silent itself. Up to five targets a track;
    a loop is refused ("LOOP"), and so is a sixth target ("MAX 5").
  - Routes are dotted lines, and the held track's are solid with its box filled. Each starts at
    a foot under its source and ends at a tip by its target. The layout engine
    (`csrc/waverider/route_layout.h`) keeps paths from crossing or touching.
  - The [TRIG] lights show the held track and its targets.
  - The routes are kept in the project's tuning record and go to the DSP over the sample link,
    in order: every source before its targets.
- **The FX machine** (MACHINE SEL, after the Monomachine's; M icon): it makes no sound of its own,
  has its own trigs and p-locks, and carries what is routed into it through its FLTR effect. Its
  page shows the tracks routed in.
- **VOICES 1** for every machine picked.
- **FUNC + turn** snaps to 0, 25, 50, 75 and 100 % of the parameter's range (a range of 8 steps
  or fewer moves by one). On an effect's FLTR page, FUNC + A moves A, not the unused envelope
  delay.
- **The pattern transpose** pending under FUNC shows its value live, blinking until it applies.
- **INP** (H) on CHORUS, FLANGER, PHASER and REVERB: the Monomachine's input level (64 unity,
  127 about x4). The chorus was quiet without it.
- **SPD 0** holds the sweep still (CHORUS, FLANGER, PHASER), checked by a new test.
- **Boot:** the effects' tables left section 7 and now travel with the Machinedrum's in the table
  chunk the ColdFire sends at power-on. No effect runs until that chunk's READY word is set, so an
  effect saved in the kit cannot run on missing tables at boot.
- Build fix found on the way: this GCC reads a pointer result from a0, and the firmware returns
  in d0. `operator new` typed as returning a pointer gave every functor of the SETUP row the same
  bogus pointer. Freeing it raised the firmware's EXCEPTION screen. Firmware routines are now
  typed as returning `u32`, and `cbuild` refuses the other typing.

Tests:
- A new gate check, `scripts/emu_route_screen.py`, in the machines step on the build's own
  power-on. It enters the owner's mockup with his keys (1>2, 4>5 6, 11>10 12 13 16, 13>15) and
  checks:
  - the loop and the sixth target are refused;
  - the DSP's record is right;
  - the routes are kept through NO and YES;
  - there is no EXCEPTION.
- New unit tests:
  - every effect's eight knobs moved every block at once (random, 0/127 square, sine) on a hot
    input: finite and bounded, the LFO stress;
  - instruments and effects switched while a sequence plays: 8 tracks for 72 frames, every
    effect kind, the FX machine, the routes changing;
  - the routing model (carriers, fan-out, cap, bad records, the FX machine, rest and wake);
  - the layout engine natively (clean cases and 300 random sets).

- **REVERB's output array (found by the SHARC runner's mfx2 step):**
  - The effects' per-block words sat under REVERB's 48-word output array. Every REVERB block zeroed
    the track loop's counter, and the loop ran past track 16.
  - They now sit in PING's old state room (0x2e1d00, zeros at boot, unused since v0.45).
  - `dnfw.mfx2.program.Layout` refuses any overlap.
  - The runner's deadline check now keys on the track.

Known:
- Overbridge's per-track streams stay dry; the main stereo stream carries the effects.
- Overdrive always comes before the effect (the effect hooks after the voice chain); the DN2's
  sends come after it.

## v0.639 (2026-11-24): ping-pong bounces a centred voice

CLEARED TO FLASH: `DN2mod-v0639.syx`, sha256 e384da67b99703da4caaf7b84fb9fc2f452e00383ccfbbd72d329e51ced6c639.

The owner had asked that "Width and ping pong need to be stereo, no exceptions". Rendering the
showcase video's audio through the effects' own code showed that MNM DLY (DSND above 64) and MNM F+D
(PING ON) gave left and right bit-identical from a centre-panned voice. The ported delay swapped left
and right on the way into the loop, and swapping two equal sides changes nothing.

Ping-pong now sends the voice's (L + R) / 2 into the left loop alone, and the echoes cross in the
feedback. They go left, right, left, whatever the voice's pan. The stereo send (DSND below 64, PING
OFF) is unchanged.

- New unit test: a centred impulse comes back left alone, then right, then left.
- MNM F+D's test and the SHARC runner's effects step now send a *centred* burst. The left must answer
  one DTIM later with the right quiet, and the right at the second DTIM.

Only the DSP program changed: the ColdFire code is byte-identical to v0.638's, so the unit's version
label still reads 0.638.

## v0.638 (2026-11-24): the effects on each voice's stereo lanes; MNM F+D; the runner faster

CLEARED TO FLASH: `DN2mod-v0638.syx`, sha256 688377697c5ce2fd89f1f419b18c8fb1c0de3b0801472f6943b85f66c5be28fb.

The owner's unit on v0.637a..c showed three things:
- the effects were dry on the outputs;
- with Overbridge's USB connected there was no sound, and it came back once the USB was unplugged;
- "it sounds like a sample rate mismatch".

Cause, found in the stock code: since v0.636 the effects ran on `TRACK_BUF`, which the stock fills
*after* the main mix, for Overbridge's per-track streams and the sends' next block. The effects never
reached the outputs, and they rewrote what Overbridge was sending. `docs/v0638-lanes.md` has the order
of the per-block function and the emulator fault that hid it.

- **Effects:** CHORUS, FLANGER, PHASER, REVERB, MNM FILT, MNM DLY and the new MNM F+D now run on each
  voice's two stereo lanes. They hook between the voices and the mixer (sw 0x1C304F), so what they
  write is what the mixer takes to the main outputs and the sends. WID and ping-pong are stereo.
  `TRACK_BUF` is untouched, so Overbridge's buffers are the stock's own again.
- **MNM F+D** (FLTR type 13, after MNM DLY in MACHINE SEL) is the Monomachine filter, then its delay, on
  the same voice:
  - Page 1 is MNM FILT's (BASE WDTH HPQ LPQ / ATK DEC BOFS WOFS).
  - Page 2: DTIM (A), DFB (D, 64 holds the echoes) and PING (G, OFF / ON).
  - Start values: FILT's, DTIM 64, DFB 28, PING OFF.
- **The SHARC runner's effects step is rewritten for the lanes** (97 s). It checks:
  - the scatter's lane table holds our lanes;
  - every voice's lanes and the effects' state match the model bit for bit, for all seven effect kinds;
  - each effect is heard, and stock-filter voices pass through bit-identical;
  - stereo ping-pong: a burst on the left alone comes back on the right one DTIM later (MNM DLY,
    MNM F+D);
  - from cold, MNM DLY stays dry while its room is cleared and keeps the image after;
  - the deadline;
  - a tone in a lane after the effects reaches the main mix in that block.
- **The emulator's scatter:** it scaled the lane addresses, so its lanes and main mix were silent. The
  runner now unscales them (`lane_fix_hooks`).
- **The runner is faster (the owner: "they take way too long").** Steps that read only the voices
  (voice, chords, garbage, wipe, smp, stock, mnm, frame, ...) step over the stock mixer, effects and
  limiter, about 45 % of a block's emulation. The steps that read the mix, the recorder, the link or
  the lanes, and those that time the frame, still run every instruction.
- **Code size:** the delay's setup code is shared by MNM DLY and MNM F+D. mfx2.asm is 16.2 KB, in a
  16.25 KB L2 span; the DSP program is 1,048,472 of 1,048,575 bytes.
- The mod's version reads 0.638.

## v0.637c (2026-11-24, 05:40): I12 and M14 kept for stock. NOT gated in full (the owner's call)

The owner's unit on v0.637b (Overbridge on, a blank project, a DDRW track): still a beep as soon as
an effect ran. The effects' subroutines return through I12 (`JUMP (M14, I12)`), and their entry never
saved I12: PERC's entry does (`DM(0x2dde58) = I12`), the effects' did not. Every effect that ran
gave stock back a wrong I12 in the middle of its mix code (v0.637 never showed it: its deadline left
every effect out, so no subroutine ran). Now I12 and M14 are saved with the other registers, M14 is
set to 1 for the subroutines (it is the C ABI's 1 only at a C call; this entry is inside stock's
own code), and both go back at the exit. Every save, restore and status-stack instruction decoded
back with digikit's SHARC decoder to the register meant. Static gate steps PASS; effect tests 97 passed.

## v0.637b (2026-11-24, 05:20): the effects give stock its state back. NOT gated in full (the owner's call)

The owner's unit on v0.637a: an effect switched on gave a high, repeating beep (the DSP's output
replaying), with a DDRW track. Two faults at the effects' entry, both invisible to the emulator:
- **ASTAT was never restored.** The assembler encodes `DM(a) = ASTAT` / `ASTAT = DM(a)` with MMASK's
  register code (0x73; ASTATx is 0x76; digikit's decoder and selache's own disassembler agree), so
  since v0.636 the effects saved and restored MMASK and handed stock back their own flags. Stock's
  code after the hook ran on the wrong condition flags.
- **Stock's core modes at the hook.** The effects hook in the middle of stock's mix code, where
  SIMD (PEYEN), broadcast loads (BDCST1/9), circular buffering (CBUFEN) and bit reversal may be
  on; the runner enters with MODE1 = 0.
- Now: `PUSH STS` first (stock's ASTATx, ASTATy, MODE1 onto the status stack), `BIT CLR MODE1`
  for PEYEN, BDCST1, BDCST9, CBUFEN, BR0, BR8, our registers saved and restored, `POP STS` last.
  Each of those instructions decoded back with digikit's SHARC decoder to the registers meant.
- The effects' budget is now 3/16 of a frame (the stock's silent frame alone is 62 %), and a
  picked effect clears its DDR room 1,024 words a block (was 4,096: ~40,000 cycles in one block).
- Checked as v0.637a: static gate steps PASS; effect tests 97 passed; ColdFire code unchanged.

## v0.637a (2026-11-24, 04:50): the effects' timing fix. NOT gated in full (the owner: no SHARC runner this time)

The owner's unit on v0.637: every Monomachine effect (CHORUS .. REVERB, MNM FILT, MNM DLY) played dry.
The likely cause, and the fix:
- The effects' overrun deadline counted their time from MARK0, the frame mark the voices use. Where
  the effects run on the instrument, MARK0 is a frame old, so every effect track looked late and
  was left dry; the emulator's clock stands still, so the gate never saw it. Now the effects' time
  is counted from their own start (MFX_ENTRY, guard word 0x2DE0F8) and they may take 3/8 of a
  frame between them (dnfw.mfx2.program.deadline).
- MNM FILT and MNM DLY hold every table index inside its table (no wild address whatever a value
  holds), and check a word at the end of their tables first: tables not there, track dry.
- Checked: the gate's static steps (preflight, code current, rebuild, DSP identity, DSP hardware
  rules, symbols, ColdFire instruction set, Overbridge) PASS; test_mfx2, test_mnmchain,
  test_waverider_dsp, test_mfx 97 passed. The ColdFire code is byte for byte the cleared v0.637's.
  The SHARC runner was not run (the owner's call for this build).

## v0.637 (2026-11-24, branch v0637): CLEARED TO FLASH, sha256 3d4fb3c1e23cb7c6db774f18f87b1fdf8f7ae70872e5ae038cd2815ccfb0c45a

The full ship gate (59 checks, PyPy for the SHARC runner) cleared this exact file on 2026-11-24 at
04:10 MST (`ship-gate-v0637.log`). After it, only `ship_gate.py`'s default for `--sharc-jobs`
changed (cap 4 -> 8); the build does not read that file.

What changes on the instrument:

- **The Monomachine effects (FLTR column: CHORUS, FLANGER, PHASER, REVERB; RING MOD as v0.632)**
  - Page 1 is the Monomachine's own FX page: DEL DEP SPD MIX / FB WID LP (CHORUS), no LP on FLANGER
    and PHASER, DEC DAMP GATE MIX / HP LP on REVERB. **No TYPE knob** anywhere.
  - Page 2: BASE, WDTH, TRIG.
  - Choosing an effect sets the Monomachine's start values, with **WID 127** and **TRIG ON**, and the
    band filter open (BASE 0, WDTH 127). Stock had left FB at 127, WID and LP at 0, TRIG off.
  - **Chorus feedback** goes the Monomachine's whole way: FB 127 is its gain of about -1.0. v0.632
    stopped at 0.9.
  - **CPU:** CHORUS -8 %, REVERB -7 % of their instructions, every output sample the same.
- **MNM FILT and MNM DLY** (FLTR column, types 11 and 12; MACHINE SEL shows MFLT and MDLY): the
  Monomachine's FILTER and DELAY pages, run after the voices' sum like the other effects, at 1x.
  - MNM FILT: BASE WDTH HPQ LPQ / ATK DEC BOFS WOFS, the Monomachine's names and order. A high pass at
    BASE and a low pass WDTH above it, each 12 dB resonant; the envelope moves the base (BOFS) and the
    width (WOFS) both ways from the centre, and restarts on each note. The cutoffs come from the
    Monomachine's own frequency table (its cos/sin pair at 88.2 kHz, 1/128 octave a step, here 1/64)
    and its envelope's attack and decay steps. The resonance is an approximation (damping
    2 - 1.85 (Q/127)^0.75), not the Monomachine's own curve (its table at $142F06 is not used yet).
  - MNM DLY: DTIM DSND DFB DBAS DWID. A tape-style loop whose speed follows the tempo (DTIM 64 = a
    beat, 256th notes); DSND sends the dry in, negative keeps the stereo image, positive ping-pongs;
    DFB 64 holds the echoes, above it they grow and are held at the clip; DBAS (high pass) and DWID
    (low pass above it) sit in the loop. Moving DTIM bends the pitch of what is in the loop, as the
    Monomachine's does.
  - Their tables (6.5 KB) sit in DDR where GRAN's were (unused since v0.28).
- **The overrun click:** the post-sum effects ran outside the overrun guard. They now keep a frame
  deadline: a track that would not fit in time is left dry for that block and counted, and does not
  overrun the frame.
- **DDRW TIME works** and glides between the two waves:
  - DDRW's own parameter code (TIME, BR1, BR2) had been replaced on the DSP by SID's, so TIME and BR
    never reached it.
  - TIME now uses the Monomachine's own reciprocal table and its tempo-dependent glide, per voice.
- **Stereo samples** (the site's "keep stereo"):
  - Stereo files (int16 L R) load, show ST in the browser, trim, and play everywhere as (L + R) / 2.
  - FUNC + YES previews them from +DRIVE.
  - Not yet: true stereo output, and the slice editor's deep zoom and transient finder on a stereo
    slot (they decline it).
- **Trig held + D:** the sample list now closes when the trig is let go (it had stayed until the next
  redraw).
- **Voices for new instruments** (the owner, 2026-11-23): picking one of the mod's instruments in
  MACHINE SEL sets the track's VOICE SETUP → VOICES to **1** (the Monomachine machines and the sample
  machines, mono as on their own instruments) or **2** (MACHINEDRUM), not DYN (all 16). Done through
  the firmware's own VOICES setter, as the menu's knob does; a stock machine's pick leaves it alone.
  Fewer voices to render, so less DSP load.
- **The recorder's TRIM screen** with no waveform read yet still draws START, END and the zoom window
  (they had vanished behind NO WAVEFORM since the Digitakt II TRIM view came in).

What the gate checks now:

- **New unit tests:**
  - test_mfx2: each effect held to the Monomachine's DSP models, the 48 kHz build pinned bit for bit,
    bounded at every knob corner, chorus FB's full range, costs.
  - test_lfo_stress: an LFO at full depth on every knob of every new machine and effect costs no more
    than its settings held still.
  - test_ddrw_dispatch.
  - test_mnmchain: MNM FILT's tables from the Monomachine's; a low band stops a high tone and passes
    a low one; the envelope opens it; MNM DLY's time in 256th notes at two tempos; ping-pong against
    stereo; DFB 64 holding; every corner bounded; costs within the deadline's estimate.
- **New ColdFire steps:**
  - `lpq`: 40 samples to LOAD TO PROJECT at once.
  - `trigsamp`.
  - `stfmt`.
  - The FLTR sweep's start values and knobs, and MACHINE SEL opening on SYN from the FLTR page.
  - The machine sweep reads VOICES after every pick (1 for ours, 2 for MACHINEDRUM, untouched by
    stock's).
- **New SHARC runner part `mfx2`:** bit for bit with four effect tracks at once, and the deadline fed
  late; MNM DLY silent until its first echo (block 19, as 375 samples predict) and heard after; MNM
  FILT changing its track.
- **SHARC parts at once:** `ship_gate.py --sharc-jobs N` runs N parts of the SHARC runner side by side
  (default: the cores less one, 2.5 GB of free memory a part, at most 8; `1` is the old one-by-one).
- **PyPy:** the SHARC runner runs under PyPy 3.9 (`ship_gate.py --pypy`); digikit's SHARC tools needed
  `from __future__ import annotations` and four `X | Y` aliases written with `typing` (the package's
  `bench/pypy39_compat.py` makes those edits to a digikit tree).
- **Gate fixes for the owner's bench:**
  - selmap found off /root.
  - The FLTR sweep, +DRIVE preview and the old effects' checks follow v0.636's behaviour.

## v0.636 (2026-11-21; never gated)

- **Start-up:** every key's light pulses with the logo, not only the [TRIG] keys.
- **FUNC + SYN** opens MACHINE SEL on the SYN (instrument) column from any page; RIGHT reaches FLTR.
- **LOAD TO PROJECT** takes a whole selection (a 256-entry queue; it stopped at 16).
- **+DRIVE preview** (FUNC + YES) plays on after the keys are let go, as the Digitakt II's; the next
  key stops it.
- **A trig held + D (SAMP)** opens the sample list for that trig's lock.
- **Indicators:**
  - The track's transpose (`+2`) and keyboard octave (`KB+1`) on the Monomachine, Machinedrum and
    effect pages.
  - The page line names the FLTR page (`>FLT1` / `>FLT2`), and stock's page marker is drawn.
- **The Monomachine effects rebuilt from its own DSP code:**
  - CHORUS, FLANGER, PHASER and REVERB, each held to models of the Monomachine OS 1.32B DSP running
    in dsp56kEmu.
  - Moved after the voices' sum (stereo, per track, before the sends).
- Upstream v0.65's packer: 88 KB more room in the upgrade file.

## v0.635 (2026-11-20; never gated)

- The owner's Elektron logo start-up animation (60 frames, 30 fps), the [TRIG] keys' lights with it.
- FLEX removed whole (an old FLEX track loads as ONESHOT).

## v0.634, v0.633, v0.632, v0.631 (2026-11-19..20; private)

- **v0.634:** PERC renamed MACHINEDRUM, with its logo in MACHINE SEL.
- **v0.633:** the effects' FLTR pages drawn as the Monomachine's screen; MACHINE SEL's Monomachine
  logos; a slower slice glide.
- **v0.632:** the Monomachine effects in the filter slot (types 6..10); TRIG; the effects' overload
  valve.
- **v0.631:** FLEX out of the ColdFire code; the slice glide halves its distance a step.

## Still open after v0.637

1. **DPRO-BBOX**: dropped by the owner (2026-11-23, 19:49: "don't even worry about BBox"). Its RTRG and
   RTIM on ONESHOT, which the owner offered instead, are not in: they need two new sound parameters,
   and the only free records carry WaveTone's defaults (50), so every ONESHOT saved before would
   start retriggering. A clean way needs records of their own (default 0); not attempted tonight.
2. **True stereo output** (stereo samples play as (L + R) / 2); the slice editor's deep zoom and
   transient finder on a stereo slot.
3. **MNM FILT's resonance** uses an approximate curve, not the Monomachine's own table ($142F06).
4. The handoff's other Digitakt II UI items (the preset pool, bank tabs) are not merged; the TRIM
   view, SRC miniature, octave overlay, picker pane and waveform analysis are.
