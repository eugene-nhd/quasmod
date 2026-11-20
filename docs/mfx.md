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

                 A    B    C    D   /  E    F    G    H
    CHORUS       DEL  DEP  SPD  MIX /  FREQ RESO TYPE FB
    FLANGER      DEL  DEP  SPD  MIX /  FREQ RESO TYPE FB
    PHASER       CNTR DEP  SPD  MIX /  FREQ RESO TYPE FB
    RING MOD     WAVE PTCH FINE MIX /  FREQ RESO TYPE KTRK
    REVERB       DEC  DAMP GATE MIX /  FREQ RESO TYPE -
    page 2       -    .    .    -   /  BASE WDTH BW.RT TRIG

| control | what it does |
|---|---|
| DEL | the delay: 5..30 ms (CHORUS), 0.2..10 ms (FLANGER) |
| CNTR | the phaser's centre: 125 Hz .. 8 kHz |
| DEP | how far the sweep goes: +-5 ms (CHORUS), +-90 % of the delay (FLANGER), +-2 octaves (PHASER) |
| SPD | the sweep's rate: 0.05 .. 10 Hz |
| WAVE | the ring modulator's carrier, from a sine (0) to a square (127) |
| PTCH, FINE | the carrier's pitch: a note number (69 is 440 Hz), and up to a semitone up |
| KTRK | the carrier follows the track's note from C4: none at the centre, full to the right, inverted to the left |
| DEC | the reverb's decay, its time to fall 60 dB: about 0.3 s at 0, up to about 24 s at 127 in the lows. DAMP shortens the top: at DEC 127 and DAMP 64 (stock's default) about 8 s at 1 kHz and 1.5 s at 4 kHz (measured on the model, sine bursts) |
| DAMP | how fast its top dies away |
| GATE | 0: none. Else the reverb is heard that long (0.03 .. 3 s) after each of the track's notes, then cut |
| MIX | dry .. wet. **At 0 the track is not touched at all** |
| FREQ, RESO, TYPE | a filter on the wet signal, Multi-Mode's in kind, drawn by the page's own response curve: cutoff 20 Hz .. 20.5 kHz, resonance none .. +23 dB, low pass .. band pass .. high pass. At stock's defaults (127, 0, 0) it is open: the wet signal within 0.1 dB to 15 kHz |
| FB | the wet signal fed back: none at the centre, up to 90 % to the right, inverted to the left |
| **TRIG** (page 2) | **OFF / ON: is this affected by trig?** It is the stock filter envelope's RESET switch. ON: each of the track's notes restarts the sweep (CHORUS, FLANGER, PHASER), the carrier (RING MOD), or chokes the old tail under the new note (REVERB). OFF (stock's default): the effect runs on regardless |

Page 2's BASE and WDTH (the page's second, fixed filter) still apply after the effect; the
envelope's delay and key tracking do nothing there and read `-`. Every control is a stock
filter parameter underneath, so parameter locks, LFOs and the mod matrix reach all of them.

Choosing an effect on a track whose FLTR page is as stock leaves it gives a usable sound: half
mix, half depth, the wet filter open, TRIG off, no feedback.

**What the page draws.** E F G are drawn by stock's own Multi-Mode curve, which is right: they are
that filter. The top row (A..D) is drawn by stock's envelope picture, the shape of the four
values, as it was for PING (v0.4..v0.44); its labels are the effect's.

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
to each other bit for bit, and the SHARC runner (step `mfx`) holds the assembled code to the model.

- **Code** in L1 (5.1 KB at `0x2e0500`), **state** in L1 (16 x 256 bytes at `0x2e3b00`): an L1
  access costs no more than its instruction. **Delay lines** in DDR, a track's at
  `0x81400000 + 128 KB x track` (GRAN's old room): 2,049 words for CHORUS and FLANGER, 17,408
  for REVERB.
- **No stock filter on an effect's track.** The frame's filter type indexes a stock map to the
  DSP's filter number (sw `0x1c2c43`, after `I5 = 0x25d728` at sw `0x1c2c37`): 0..5 stock's
  filters, 6 and 7 none, and from 8 on whatever follows the map -- stock's machine lookup, so 9
  and 10 read Multi-Mode and the Equalizer, and the dispatch sets that filter up before our loop
  runs. Found by the runner (a RING MOD track at MIX 0 came out of the chain exactly as Multi-Mode
  leaves it). The map's base now points at a 16-entry copy in our region, stock's for every type
  but the effects', which read 0 (none) -- what v0.13 did for the machine lookup beside it.
- **Instructions a block** (the model; a frame is 666,667 cycles at 1 GHz): about 2,500 a track for
  CHORUS or FLANGER, 2,400 PHASER, 2,100 RING MOD, 5,700 REVERB; an idle loop (no effect anywhere)
  about 500. With the calibrated memory cost (`docs/timing-model.md` 3.2: an L2 access about 4, a
  DDR one about 10), sixteen tracks of CHORUS are about 8 % of a frame, sixteen REVERBs about 22 %;
  a stock FM engine costs about 15,000 by the same measure, so a REVERB is about 60 % of one.
- **Starting**: an effect's delay lines are cleared before it is heard, 2,176 words a block and
  one track at a time (CHORUS, FLANGER: one block; REVERB: eight, 5 ms; PHASER, RING MOD: none).
  A waiting track is dry.

### Not lagging: the frame guard and the valve

The DSP must finish each block inside its frame or the audio breaks up. Two mechanisms keep it:

1. **The frame guard** (`dnfw.perc.guard`, upstream, on units since v0.27) measures what the frame
   spends after our voices' end mark -- and this loop is after it -- and gives our voices (PERC,
   the Monomachine's, the sample machines') only what is left: voices give way to the effects
   first, and are left out (counted) when time is short.
2. **The overload valve** (new): before each effect track, and each slice of clearing, the loop
   reads the DSP's clock; a track whose last cost would end past `MARK0 + P - (the stock's tail
   after this loop) - P/8` is left dry for that block, its state kept, and counted. The stock's
   tail after the loop is measured the way the guard measures its own (idle_load's AFTER, peak
   held, eased over 3 s, and held to 0..0.7 of a frame). Each track's cost is measured as it
   runs, held to 40,000 cycles, and halved whenever the track is left out, so a reading that an
   interrupt inflated is tried again within a few blocks. So the effects can never push a block
   past its frame, however many tracks carry them. The model has no clock (in the runner the clock stands still, so every
   track fits and the program and its run agree); step `mfx` feeds the clock late to make tracks
   skip and checks that they are left dry, their state kept, counted, and every other track
   still the model's.

**Not measured on a unit.** The emulator counts instructions, not cycles. The unit's load meter
(hold FUNC on a PERC or Monomachine page) is the measure; the delay lines are read and written
in order, a handful of words a sample, which is the pattern that costs least.

## The ColdFire

`dnfw.mfx.coldfire` is v0.4..v0.44's PING module with five types in place of one: the FLTR
list's vector gains 6..10 (twelve edits, every one with its stock bytes checked), their names
are added to a copy of the name table, the stored-sound LOAD keeps types up to 10, and the
parameter slots, the FLTR page descriptor and its response curve read Multi-Mode's. `mfx_names`
(csrc/waverider/page.c) points eight records at the active track's effect's names and back
(`dnfw.mfx.pages`).

A sound saved with an effect loads with it on this build. On stock, or any build without the
effects, its filter type loads as Multi-Mode.

## Checked

- test_mfx.py: the program's run is `dnfw.mfx.live`, bit for bit, on random settings, tracks
  and changes (and when a machine sends NaN or infinity); MIX 0 leaves the track's words alone;
  a track starts clean; the clearing's slices; nothing is written outside the effects' own
  words whatever their state holds; the sweep's rate, the delays' range, the carrier's pitch;
  the wet filter (open at stock's defaults; low, band, high; the resonance's peak); the
  reverb's decay, damping, gate, choke and ceiling; what a block costs.
- test_waverider_dsp.py: the filter map's copy and its patch, and nothing else in the stock blocks.
- test_mfx_coldfire.py: the list (stock's six unmoved), the names, the edits and their guards;
  no record renamed here is one our machines rename.
- The SHARC runner, step `mfx`: the assembled code against the model on the DSP's own memory,
  every track, every block, state and all; the chain after it (no stock filter on an effect's
  track: a RING MOD track at MIX 0 leaves it as a CHORUS track does); the valve, fed a late
  clock, at a render and at a clearing; power-on garbage; the DSP's instruction counts.
- The ColdFire emulator (gate step `machines`): this build booted, every row of the FLTR list
  picked through MACHINE SEL, the page's names read, TYPE and page 2's TRIG turned; gate step
  `engine`: SAVE and LOAD of a sound on each type, 6..10 kept, 11 as Multi-Mode.
