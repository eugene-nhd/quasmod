# The Monomachine effects in the filter slot (private v0.632)

Mark, 2026-11-19: "add the mono machines' effects as their own effect machines ... the chorus,
ring mod, phaser, flanger, and reverb ... an option for re-triggering, just a yes/no: is this
affected by trig?"; "act the same way an effects machine does on a Digitone, correlated to the
instrument that is on its track"; "the effects slot for all of the filter machines ... don't
replace or remove any existing filters, but build upon that menu"; "your most important task is
to ensure that the unit does not lag".

## What it is

MACHINE SEL's FLTR list keeps stock's six filters, in their places, and gains five entries after
them: **CHORUS, FLANGER, PHASER, RING MOD, REVERB** (filter types 6..10). A track on one of them
has that effect where its filter would be: after the track's machine (any machine, stock's or
ours), before its amp, overdrive and sends. Its page is the FLTR page, with the effect's names:

                 A    B    C    D   /  E   F   G    H
    CHORUS       DEL  DEP  SPD  MIX /  LP  HP  TRIG FB
    FLANGER      DEL  DEP  SPD  MIX /  LP  HP  TRIG FB
    PHASER       CNTR DEP  SPD  MIX /  LP  HP  TRIG FB
    RING MOD     WAVE PTCH FINE MIX /  LP  HP  TRIG KTRK
    REVERB       DEC  DAMP GATE MIX /  LP  HP  TRIG -

| control | what it does |
|---|---|
| DEL | the delay: 5..30 ms (CHORUS), 0.2..10 ms (FLANGER) |
| CNTR | the phaser's centre: 125 Hz .. 8 kHz |
| DEP | how far the sweep goes: +-5 ms (CHORUS), +-90 % of the delay (FLANGER), +-2 octaves (PHASER) |
| SPD | the sweep's rate: 0.05 .. 10 Hz |
| WAVE | the ring modulator's carrier, from a sine (0) to a square (127) |
| PTCH, FINE | the carrier's pitch: a note number (69 is 440 Hz), and up to a semitone up |
| KTRK | the carrier follows the track's note from C4: none at the centre, full to the right, inverted to the left |
| DEC | the reverb's decay: 0.2 s .. 24 s |
| DAMP | how fast its top dies away |
| GATE | 0: none. Else the reverb is heard that long (0.03 .. 3 s) after each of the track's notes, then cut |
| MIX | dry .. wet. **At 0 the track is not touched at all** |
| LP, HP | a low pass and a high pass on the wet signal (127 and 0: none) |
| FB | the wet signal fed back: none at the centre, up to 90 % to the right, inverted to the left |
| **TRIG** | **OFF / ON: is this affected by trig?** ON (the knob's upper half): each of the track's notes restarts the sweep (CHORUS, FLANGER, PHASER), the carrier (RING MOD), or clears the old tail under the new note (REVERB). OFF: the effect runs on regardless |

Page 2's BASE and WDTH (the page's second, fixed filter) still apply after the effect; the
envelope's delay and key tracking do nothing there and read `-`. Every control is a stock
filter parameter underneath, so parameter locks, LFOs and the mod matrix reach all of them.

Choosing an effect on a track whose FLTR page is as stock leaves it gives a usable sound: half
mix, half depth, the tone filters open, TRIG off, no feedback.

## Rebuilt, not ported

The parameter sets are the Monomachine's (read from the owner's OS 1.32B image, its FX machine
table: CHORUS `DEL DEP SPD MIX FB WID LP`, FLANGER `DEL DEP SPD MIX FB WID`, PHASER `CNTR DEP SPD
MIX FB WID`, RINGMOD `WAVE EXT MIX`, REVERB `DEC DAMP GATE MIX HP LP`). **The signal processing is
written for this DSP from those parameters. It is not the Monomachine's DSP code, and it has not
been compared with a Monomachine.** What differs by design: a track is mono at this point of the
Digitone's chain, so WID has no place; the Monomachine's ring modulator multiplies two inputs
(EXT), this one multiplies the track by its own carrier; LP and HP are on every effect; TRIG and
KTRK are new. DYNAMIX (its compressor) is not here.

The reverb is a small one by today's measure: two all-passes into four delay lines (19..55 ms)
mixed through a Householder matrix. It is dense within about a fifth of a second and rings a
little on long decays of steady tones, as reverbs of its size do. Its wet signal passes a soft
ceiling of +-1, so a held tone at the longest decay cannot run away.

## Where it runs, and what it costs

`dnfw.mfx.program` is the code, written once: emitted as `ping.asm`'s track loop (PING's old
place: entered once a block after every machine of ours has rendered, before the per-track
chain; its end is the shared tail unchanged), and run in Python as the model. `dnfw.mfx.live`
is the same arithmetic written out plainly, for reading and measuring; test_mfx.py holds the two
to each other bit for bit.

- **Code** in L1 (4.1 KB at `0x2e0500`), **state** in L1 (16 x 256 bytes at `0x2e3b00`): an L1
  access costs no more than its instruction. **Delay lines** in DDR, a track's at
  `0x81400000 + 128 KB x track` (GRAN's old room): 2,049 words for CHORUS and FLANGER, 17,408
  for REVERB.
- **A stock filter is never run on an effect's track**: the loop writes the track record's DSP
  filter number 0 each block (the stock unpack gives types 6..8 that number already; 9 and 10
  would get Multi-Mode's and the Equalizer's).
- **Instructions a block** (the DSP's own count in the runner; a frame is 666,667 cycles, of which
  stock uses about 62 % with nothing of ours running, `docs/sharc-load.md`): see the gate's `mfx`
  step for the measured figures. In the model: about 2,100 a track for CHORUS or FLANGER, 1,900
  PHASER, 1,600 RING MOD, 4,900 REVERB; an idle loop (no effect anywhere) about 400.
- **Starting**: an effect's delay lines are cleared before it is heard, 2,176 words a block and
  one track at a time, so no block does more than that however many tracks change at once
  (CHORUS, FLANGER: one block; REVERB: eight, 5 ms; PHASER, RING MOD: none). A waiting track is
  dry.
- **The frame guard** (`dnfw.perc.guard`) measures what follows our voices' end mark, and this
  loop is after it: time the effects take is time PERC's and the Monomachine's voices are not
  given, so a frame that would run over drops voices as before rather than crackle.

**Not measured on a unit.** The emulator counts instructions, not cycles; a DDR access costs
several of them on the unit. The delay lines are read and written in order, a handful of words a
block, which is the pattern that costs least; the reverb touches twelve words a sample.

## The ColdFire

`dnfw.mfx.coldfire` is v0.4..v0.44's PING module with five types in place of one: the FLTR
list's vector gains 6..10 (twelve edits, every one with its stock bytes checked), their names
are added to a copy of the name table, the stored-sound LOAD keeps types up to 10, and the
parameter slots, the FLTR page descriptor and its response curve read Multi-Mode's. `mfx_names`
(csrc/waverider/page.c) points the ten records at the active track's effect's names and back
(`dnfw.mfx.pages`); `wr_cell` draws TRIG's cell as OFF / ON.

A sound saved with an effect loads with it on this build. On stock, or any build without the
effects, its filter type loads as Multi-Mode.

## Checked

- test_mfx.py: the program's run is `dnfw.mfx.live`, bit for bit, on random settings, tracks
  and changes (and when a machine sends NaN or infinity); MIX 0 leaves the track's words alone;
  a track starts clean; the clearing's slices; nothing is written outside the effects' own
  words whatever their state holds; the sweep's rate, the delays' range, the carrier's pitch;
  the reverb's decay, damping, gate, choke and ceiling; what a block costs.
- test_mfx_coldfire.py: the list (stock's six unmoved), the names, the edits and their guards;
  no record renamed here is one our machines rename.
- The SHARC runner, step `mfx`: the assembled code against the model on the DSP's own memory,
  every track, every block, state and all; the chain after it (no stock filter on an effect's
  track); power-on garbage; the DSP's instruction counts.
- The ColdFire emulator, step `mfx`: this build booted, every row of the FLTR list picked
  through MACHINE SEL, the page's names read, the TRIG cell turned; SAVE and LOAD of a sound on
  each type.
