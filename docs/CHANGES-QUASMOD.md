# Changes in quasmod

As the AGPL requires, a dated record of what quasmod changes from its base: kittito's DN2MK2-MNMFX
v0.648-t29 (github.com/marky1389/mnm-fx-and-routing-fork, commit d043d27e here, 2026-12-14). The commits
themselves, by "Eugene Park (agent: …)", are the full record. Earlier changes, by kittito, De-Pattern and
Ángel Linares, are in `FIRMWARE.md`, the `docs/CHANGELOG-*.md` files and `docs/CHANGES-FROM-UPSTREAM.md`.

- **2026-12-13** — on kittito's t14: the SLICES trig mode, as the Digitakt II's, written up for kittito
  (he built his own in t27). Not in this tree as our code; t27's is.
- **2026-12-14 to 2026-12-16** — slice editor (`csrc/sampler/slice.c`, `link.c`): recordings zoom all the
  way in; no zoom/pan glide; the view follows START, END and LOOP; the position bar follows the knob; a close
  view waiting for its pages; the active track's sample loads first; gate checks for each.
- **2026-12-14 to 2026-12-16** — +Drive loading over the fast link (`csrc/sampler/fastload.c`, link port 0):
  test builds proving the wire, the link and the +Drive's reading speed; loading in a task of its own, in the
  Digitakt II's shape; checked chunks; previews that start at once.
- **2026-12-17** — the fork, quasmod 1.0: the Monomachine machines and their tables, the Machinedrum, the
  Monomachine effects, routing and the FX machine taken out (steps 1 to 4b); our own DSP front door in
  PERC's place.
- **2026-12-17 to 2026-12-18** — slice editor: the DT2's vertical zoom and playhead; slice edits heard at once
  (to the DSP while turning, the +Drive after a rest); the SRC page's ends and centre line; a take copied to the
  +Drive while it records.
- **2026-12-18** — recorder: the live waveform scaled as the DT2's; TRIM's bars and waveform (the slice
  editor's code); previews 6 dB lower.
- **2026-12-18 to 2026-12-19** — recordings saved over the second link (DSPI1 to SPI1, the Digitakt II's
  request 4).
- **2026-12-19** — stereo: stereo sample voices by spare DSP time (8 slots, the guard's owed notes, ported
  from De-Pattern's v0.76), stereo recording, per-track STEREO / MONO (FUNC + D), stereo +Drive preview, full
  sample names in pools without a long-name table.
- **2026-12-19** — kittito's `handover/*.syx` (firmware images holding Elektron's OS) removed from the
  history; this file and the README's credits added.
- **2026-12-19** — 1.0-t4: the mod's start-up animation off (`START_ANIMATION = False`, as v0.634): the
  Digitone II's own intro plays.
- **2026-12-19** — 1.0-t5: the VA synth (ep/va, merged onto quasmod by the va lane): the VA ladder filter on the
  Digitone II's FLTR envelope, ENV2 on its tables, the guard reserving the VA voice cost, presets stepped with
  SYN + LEFT/RIGHT (removed in 1.0-t12). Type 18 is the VA's again (no longer retired with the Monomachine types).
- **2026-12-19** — 1.0-t6: stereo lane's sample reader speed-ups (ep/stereo b758b980, registry F-78): the frames'
  cache off, stereo CLAIM_COST 6,000, a retriggered note takes its track's older note's slot when none is free,
  the R reserve back to 12,000.
- **2026-12-20** — 1.0-t7: owed notes for the VA (a VA voice the guard leaves out keeps its note and its note-off
  for the next block; an owed note clears its voice's rest and strike counts); VA presets as Digitone II sound
  files (.dn2pst, computer-side tool, no firmware change).
- **2026-12-20** — 1.0-t8: the VA: the knob just turned shows its value for a second, oscillator tunes -60..+60,
  FUNC + turn steps whole octaves as stock, LFO destinations for the A4 ports (ep/va 1b9186a0). Stereo phase 1 and
  2: the right channel's stages run inside Elektron's own audio loops instead of wrapped around them (lighter
  wrappers, hardware loops); R = L is bit-exact mono (ep/stereo bbf24b5e).
- **2026-12-21** — 1.0-t9: the voice guard rewritten for quasmod (ep/stereo ba4578d6). When the DSP runs short,
  stereo notes first fold to mono (a short fade), then the oldest released notes are cut, then the oldest held
  ones; a cut sample voice ramps to silence in 32 samples, a cut VA voice is ended cleanly. The Machinedrum and
  Monomachine guard code, its scripts, gate steps and tests are gone.
- **2026-12-22** — 1.0-t10: TSTRETCH, a time-stretch sample machine (type 14) on heavylight industries' keyframe
  engine and transient detector (AGPL-3.0, `csrc/tstretch/`): BEAT, TONE, TEXT and MLDY modes, two SYN pages; it
  replaces SMEAR (ep/stretch e4e41657). The build regenerates TSTRETCH's hand-written DSP files.
- **2026-12-22** — 1.0-t11: VA4 replaces the plain VA (type 18; Eugene, 2026-12-22): an A4-style filter 2 (LP2 LP1
  BP HP1 HP2 BS PK), A4 envelopes, A4-style LFOs with two destinations each and the tuning-fork LFO, up to 4 voices a
  track, its own pages and value popup; fixes for pops at note start and end; the readouts compiled out
  (ep/va4 280b25cc). Notes start one block (0.67 ms) after their trig (O-25, accepted).
- **2026-12-22** — 1.0-t12: the old plain-VA preset stepping (SYN + LEFT/RIGHT) removed: on a VA4 track it
  overwrote VA4's settings (ep/va4 b60e21f9). VA4's sounds are converted A4 patches, loaded as sound files.
- **2026-12-22** — 1.0-t13: VA4's list knobs (shapes, filter 2's types: 4 clicks a value; destinations, FORK: 2)
  need a few clicks to move, as stock's choice lists do; a trig held to play a note no longer swallows VA4's knobs
  (ep/va4 67f5964e). gate_hwrules' windows round stock patches start on an instruction (ep/stereo aeb1ee35).
- **2026-12-22** — 1.0-t14: a track leaving VA4 for another machine gets stock's defaults back in the FLTR, AMP,
  FX and LFO3 settings VA4 borrows (bit reduction, overdrive, hold, width, delays...); the sends stay, as on stock
  (ep/va4 ca0d723f).
- **2026-12-23** — 1.0-t15: the synth is named VA4 in MACHINE SEL and on its SYN page titles (was VA);
  saved sounds unchanged (ep/va4 a12bca8e).
- **2026-12-24** — 1.0-t16: a stereo sample's right channel stops at the note's release (it got no note-off,
  and its amp read the wrong byte) (ep/stereo d521654a).
- **2026-12-24** — 1.0-t17: TSTRETCH's hit scan stops for the block after 25,000 DSP cycles by the DSP's clock,
  not a frame count, so its first plays after power-on no longer blip (ep/stretch 54cf6b17).
- **2026-12-24** — 1.0-t18: VA4's FX key shows stock's FX page (BR, OVER, SRR, SR.RT, DEL, REV, CHR, OD.RT, LEV);
  saved-sound layout 2 (VIB, ENV2 LEN/DST B and AMP SHP move into LFO3's low bytes, marker 0x5A); old sounds
  convert once when first seen; the guard's VA FLUSH 28,500 -> 30,800 for stock's FX (ep/va4 bd9001fa).
- **2026-12-24** — 1.0-t19: `dn2diag guard` also shows DEMOTES (stereo notes folded to mono), STEALS and the
  VA plan (the readout has 9 windows); tests for SWAVE and GND, which quasmod doesn't have, removed (ep/stereo 6a3f99f8).
- **2026-12-24** — 1.0-t20: TSTRETCH's hit scan runs after the voice's render, in the guard's spare time, and the
  guard no longer counts it as the voice's cost (the struck notes, so the blips, on t17); dn2diag guard shows each
  voice's highest cost (ep/stretch ad1c1b44).
