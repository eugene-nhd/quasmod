# quasmod

**A firmware mod for the Elektron Digitone II (OS 1.11).** It adds the Digitakt II's sample machines, made to work
as close to a Digitakt II as possible: stereo samples, a slice editor and recorder that work like the Digitakt II's, and
fast +Drive loading. On top of that it adds two machines the Digitakt II doesn't have: **TSTRETCH**, a time-stretch
sample machine, and **VA4**, a virtual analog synth modelled on the Analog Four.

**Status: test builds only (1.0-tN), not released.** There is no patcher or download yet. Don't flash a build
you made yourself unless you have proved recovery works on your unit (`docs/SAFETY.md`).

No Elektron firmware is in this repository. A build is made from your own copy of Elektron's OS files.

## What's in it

### Sample machines

Seven sample machines sit beside Elektron's FM machines on any of the 16 tracks: **ONESHOT, WERP, STRETCH, REPITCH,
GRID, SLICE** (from De-Pattern's and kittito's work, reworked here) and **TSTRETCH** (an addition, below). They play from the
Digitone II's sample pools and the +Drive.

### Stereo samples

- A stereo sample plays in stereo: its right channel goes through its own copy of the voice chain (filter, overdrive,
  amp, pan), inside Elektron's own audio loops. Up to **8 stereo voices** sound at once.
- **STEREO / MONO per track:** on a sample machine's SRC page, hold **FUNC** and push **knob D**. Knob C's box shows
  one ring for mono, two for stereo, and a short "MONO" / "STEREO" box confirms the change. It's saved with the sound;
  a new sample track starts in stereo.
- Stereo also works for recording and for +Drive previews.
- **When the DSP runs short, stereo gives way first.** A stereo note that can't get DSP time plays its mono mix
  instead, with a short fade, before any note is cut. A note never switches to stereo halfway through.
- With the right channel set equal to the left, the output matches the mono machine bit for bit (checked on the
  DSP emulator).

### The voice guard

The Digitone II has 16 voices shared by all tracks. When too much plays at once, the guard decides what gives way,
in this order:

1. stereo notes fold to mono,
2. then the oldest released notes are cut,
3. then the oldest held notes.

A cut sample voice fades to silence over 32 samples instead of clicking; a cut VA4 voice is ended cleanly. Notes the
guard leaves out for one block keep their note-on and note-off, so none are lost. Each machine's cost comes from a
table of measured figures, so a new machine adds one row.

### TSTRETCH: time-stretch

An addition: the Digitakt II has no machine like it. A sample machine that plays a sample at the pattern's tempo without changing its pitch. Page 1 is like STRETCH's
(TUNE, PLAY, SIZE, SAMP / STRT, LEN, BARS, LEV). Page 2 picks the **MODE** and its settings:

| Mode | For | How it works |
|---|---|---|
| **BEAT** | drums, loops | Cuts the sample at its hits (**CUT HITS**) or on a 1/16, 1/8 or 1/4 grid, and starts each cut on time. **SENS** sets how quiet a hit can be and still count. **DCAY** fades each cut out (10 ms to about 2.4 s), for a tighter, gated sound. |
| **TONE** | general material | heavylight industries' keyframe time-stretch engine. **SIZE** sets how far the play head may drift from the beat before it is pulled back. |
| **TEXT** | pads, textures | A granular player: grains of 5 to 170 ms (**SIZE**), each starting up to ±200 ms from where it should (**SPRD**) and up to 75% shorter (**FLUX**), at random. |
| **MLDY** | melodies, vocals | WSOLA (waveform-similarity overlap-add): 1024-sample windows that each start where they best match the last one, so pitched sound stays smooth when stretched. |

- **Algorithms:** TONE and BEAT use heavylight industries' keyframe engine, and BEAT's hit finding uses their
  transient detector (Teager-Kaiser energy). Both are from [keyframer-lab](https://github.com/heavylight-industries/keyframer-lab),
  AGPL-3.0, changed only to take stereo. TEXT's grains and MLDY's WSOLA are our own.
- The hot loops are hand-written for the Digitone II's DSP (a SHARC) and checked bit for bit against the C versions.
  MLDY costs about half what its first version did.
- Mono and stereo samples both work.

### VA4: a virtual analog synth modelled on the Analog Four

A synth machine (type 18) of our own design, tuned against Analog Four recordings.

- **Oscillators:** two, with saw, pulse (with PWM), transitional pulse and triangle waves (and feedback on
  oscillator 1), sub-oscillators, hard sync (2>1, 1>2, metallic), AM, oscillator drift and noise. Tunes go from -60 to +60 semitones; FUNC + turn steps
  whole octaves, as on stock machines.
- **Filter 1:** a 4-pole transistor-ladder low-pass, with saturation in every stage, run at twice the sample rate.
- **Filter 2:** Analog Four-style multimode: LP2, LP1, BP, HP1, HP2, band-stop and peak.
- **Envelopes:** Analog Four-style filter envelope and ENV2, with timing fitted to the Analog Four's.
- **LFOs:** Analog Four-style, two destinations each, plus the **tuning fork**: an LFO locked to an oscillator's
  pitch, so it can modulate at audio rate.
- The knob you just turned shows its value for a second.
- **Sounds:** load Analog Four patches converted with the patch converter (below), as Digitone II sound files.
- Fixes for pops when a note starts or ends. Notes start one DSP block (0.67 ms) after their trig: a known, accepted
  trade-off.

### Analog Four patch converter

A computer-side tool that turns Analog Four sounds into VA4 sounds you can load on the Digitone II:

    python scripts/va4_dn2pst.py TEMPLATE.dn2pst OUTDIR A4.syx [A4.syx ...] [--bank N] [--start S]

- **In:** Analog Four sounds as SysEx (`.syx`, one or more sounds each, OS 1.4x and 1.5x) or `.afsnd` files.
- **Out:** one Digitone II sound file (`.dn2pst`) for each, to send to the unit with Elektron Transfer. TEMPLATE is
  an untouched FM Tone sound exported from your unit; `--bank` and `--start` choose the +Drive slots.
- **What it maps:** both oscillators (waves, tunes, subs, sync, pulse width and PWM), noise, the ladder filter and
  filter 2, the filter and amp envelopes, ENV2, the sends, and the LFOs. That includes their Analog Four destinations,
  envelope stages and LFO1's own settings, where a Digitone II LFO can reach them. Envelope times are converted from
  the Analog Four's to the Digitone II's.
- **What it can't map** is listed in `OUTDIR/lost.txt` for each sound, so you know what will sound different.
- The SysEx layout comes from [kimasendorf/elektron-analog-four-sound-sysex](https://github.com/kimasendorf/elektron-analog-four-sound-sysex)
  (used as a reference only).
- No Elektron sounds are included, and none should be committed: convert your own.
- For now the tool also needs our `synth-model` package, which is not in this repository yet.

### Slice editor

Fixes that make the inherited slice editor work like the Digitakt II's:

- Recordings zoom all the way in, with no zoom or pan glide.
- The view follows START, END and LOOP, and the position bar follows the knob.
- The Digitakt II's vertical zoom and playhead.
- Slice edits are heard at once, while you turn.
- The SLICES trig mode, as on the Digitakt II (kittito's, from our write-up).

### +Drive loading

- Samples load from the +Drive over the fast link, in a task of their own, the way the Digitakt II does it, with
  checked chunks.
- Previews start at once; the active track's sample loads first.
- Recordings are copied to the +Drive while they record, and saved over a second link.

### Recorder

- The live waveform is scaled as on the Digitakt II.
- TRIM shows bars and a waveform, using the slice editor's code.
- Previews are 6 dB lower.

### Removed from kittito's tree

The Monomachine and Machinedrum machines, the Monomachine effects and routing, and the FX machine, to make room for
the above. The boot screen is Elektron's own.

The full dated list of changes is in [`docs/CHANGES-QUASMOD.md`](docs/CHANGES-QUASMOD.md).

## Credits

quasmod is the fourth in a line of forks, each AGPL-3.0:

1. **[dn2_firmware_explore](https://github.com/xrcstrecords/dn2_firmware_explore)** by Ángel Linares: the
   firmware map, the build tooling and the first new machine. Its README: [`docs/UPSTREAM-README.md`](docs/UPSTREAM-README.md).
2. **[DN2mod](https://github.com/De-Pattern/dn2mk2-firmware)** by De-Pattern: the Digitakt sample machines,
   the +Drive sample pools, the recorder, the slice editor, the test gate and most of the machines, to v0.648.
3. **[DN2MK2-MNMFX](https://github.com/marky1389/mnm-fx-and-routing-fork)** by kittito: the Monomachine and
   Machinedrum work (removed here), his rework of the sample machines, and the SLICES trig mode (t27), built
   from our write-up of it. His README, with De-Pattern's: [`docs/README-kittito-t29.md`](docs/README-kittito-t29.md).
4. **quasmod** by Eugene Park, with Claude: everything in [`docs/CHANGES-QUASMOD.md`](docs/CHANGES-QUASMOD.md).

TSTRETCH's keyframe engine and transient detector are heavylight industries'
([keyframer-lab](https://github.com/heavylight-industries/keyframer-lab), AGPL-3.0).

Also: the projects in [`THIRD-PARTY.md`](THIRD-PARTY.md), and digikit (GPL-2.0-or-later) and selache
(GPL-3.0), used as external tools.

Not affiliated with Elektron. *Digitone*, *Digitakt*, *Analog Four*, *Machinedrum* and *Monomachine* are
Elektron's; names are used only to say what a machine is modelled on.
