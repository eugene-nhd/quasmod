# v0.636: the Monomachine's effects, ported (plan and state)

Owner, 2026-11-21 05:23: rebuild the effects from the Monomachine's own DSP ("while still maintaining the
same DSP"), chorus feedback to the MnM's range ("100% should sound like 120"), CPU optimised, WDTH 100 %
and TRIG on by default, no TYPE knob, FX page 2 with a one-knob OTT.

## 1. The references (done)

Each effect's render lifted from the MnM OS 1.32B (ext14.lst) into a Python model that reproduces the
DSP56300 emulator's output. Models in `/home/claude/work/mnmfx/` (to be copied into `src/dnfw/mnm/fxref/`):

| effect | id | render | model | vs emulator |
|---|---|---|---|---|
| CHORUS | 15 | P:$14767B | chorus_ref.py | 107..125 dB SNR (line kept in float) |
| FLANGER | 19 | P:$144E9A | flanger_ref.py | bit-exact, 7 sets |
| PHASER | 18 | P:$145045 | phaser_ref.py | bit-exact, 7 sets |
| REVERB | 13 | P:$1453DC | reverb_ref.py | bit-exact, 6 sets |
| RINGMOD | 17 | P:$1478C7 | - | not lifted (EXT input, pitch tracking, two subroutines) |

The emulator ignores SR.SM (48-bit arithmetic saturation): the models follow the chip; `EMU_NO_SM=True`
reproduces the emulator (cmp_nosm.py).

## 2. Where the port runs

Post-sum, per track, stereo: at sw 0x1C2557 (SUM_POST_SITE, stock `I2 = 0x25b768;`), after the voices are
summed into TRACK_BUF (0x259F68, 16 tracks x 64 words: L 32 | R 32; a voice enters x 11.6266) and before
the mixer (pan, level, sends). So: the effect hears the track after its amp (tails ring past the note),
WID is real stereo, and the sends carry the effect. The present v0.632 effects (pre-amp, mono, in the
FLTR slot of the per-track chain) are replaced.

Level: in = TRACK_BUF / 11.6266, out x 11.6266 (a voice's +-1 is the MnM's +-1).

## 3. Rate

The MnM runs 16-sample blocks at 44.1 kHz; the DN2 32 at 48 kHz. The port runs the MnM's 16-sample
block twice a DN2 block, with every time constant rescaled to keep the MnM's times in seconds:
delays and line lengths x 48/44.1, LFO increments x 44.1/48, one-pole and smoothing coefficients
k' = 1 - (1-k)^(44.1/48), per-block counts x 48/44.1. At rate 44.1k the same code is the reference: the
port at 44.1k is held to the models (float32 vs 24-bit: ~100 dB), the 48k build is the same code.

## 4. Pages (FLTR slot, filter types 6..10)

    CHORUS   DEL  DEP  SPD  MIX / FB   WID  LP   TRIG
    FLANGER  DEL  DEP  SPD  MIX / FB   WID  -    TRIG
    PHASER   CNTR DEP  SPD  MIX / FB   WID  -    TRIG
    REVERB   DEC  DAMP GATE MIX / HP   LP   -    TRIG
    page 2   OTT (one knob) ...

TRIG ON by default (restarts the LFO / chokes the reverb on the track's notes); WDTH 127 when an effect
is chosen; no TYPE.

## 5. Order of work

1. DSP plumbing: the post-sum hook (runner proof: TRACK_BUF in == out with no effect; one track
   processed in place).
2. CHORUS in the DSL at 44.1k vs chorus_ref; then FLANGER, PHASER, REVERB.
3. ColdFire pages and defaults; the gate steps; cost on the runner.
