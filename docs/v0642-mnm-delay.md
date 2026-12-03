# v0.642: the MnM delay, from the Monomachine's own code

The owner, 2026-11-25: "The Monomachine's delay does not sound DSP-accurate ... the real chromatic time
interpolation. Don't fake it", with cut-outs on a p-locked low DTIM in F+D, the DTIM ranges, and no
bit-crush. v0.642 replaces the v0.638..v0.641 delay (a tape loop of 8,192 words read at a speed, every
word a CCD's mean) with the Monomachine's kernel A, read from its DSP56300 code (research `chain.lst`,
P:$982..$B4C). The model is `src/dnfw/mfx2/mnmchain.py` (`dly_prepare`, `dly_block`), its tests
`test/test_mnmchain.py`.

## What the Monomachine does (a 16-sample block at 44.1 kHz)

- **The line:** 16,384 words a channel. At 48 kHz the same 0.3715 s is 17,834 words (`LEN`).
- **The time:** the target T is table1[DTIM] times the tempo factor, (DTIM + 1) / 64 of a beat. A
  target at or past $4000 sets the delay D at its longest ($3FF0) and writes and reads the line at the
  rate R = 4 x 0x21D10 x Tick x floor(0x7FFFFF / (DTIM + 1)) / 2^48: long times past the line.
- **The glide** (its "chromatic" sound): D moves toward T at most 4 samples a block. Meanwhile it
  reads at 0.375 or 0.625 x 2R, about 5 semitones down or 4 up, while D is still moving. R itself is
  smoothed 0.1 / 0.9 a block, and only at D's longest.
- **The read:** from W - floor(D), linearly interpolated.
- **The tone:** an HP, state = (1 - c) state + (1 - c/2)(x - x_prev), c from its table by DBAS. Then
  an LP, state += c2 (x - state), c2 by DBAS + DWID. The input has a one-pole of its own, by R.
- **The input to the line:** 2 x DFB x the echo plus send^2 x the filtered input, send = |DSND - 64| / 64.
  The output is the dry signal plus the echo.

## At 48 kHz

The tables' one-pole coefficients are rescaled, k' = 1 - (1 - k)^(44.1/48), so each pole keeps its
time in seconds. The glide's step stays 4 samples a block (the chip's, in samples). Ping-pong (v0.639)
is kept. There is no bit-crush. A p-locked DTIM near zero glides, as the Monomachine's does, where the
tape loop jumped its speed fifty-fold: those jumps were the cut-outs.

Not done: 2x oversampling.

## How it was checked

`test/test_mnmchain.py`:
- the table's times at 120 BPM: DTIM 3 is 1,500 samples, DTIM 0 is 375;
- a clean echo over 60 dB above its error;
- the glide's two speeds, 0.75 and 1.25;
- a p-locked DTIM never silent;
- the long mode's echo at 48,000 samples;
- feedback 64, ping-pong, and the corners.

The SHARC runner holds the DSP's program to this model bit for bit (`step_mfx2`), and the full gate
passed it on 2026-11-26.

## Live DTIM control in the v0.648 source

The v0.647 fine encoder could move a live sound from 7.000 to 7.004 with a
detent. Both values select row 7 in the delay ROM, so there is no new delay
time for the DSP to slide toward. The live DTIM encoder now moves one ROM row
per detent on MnM Dly and both Flt+Dly versions. The active track's held-trig
editor still accepts fractional 8.8 words. FUNC plus the encoder still selects
the next note division. Both live edits and step locks retarget the running
delay without clearing its history.

The SHARC still uses the original kernel's short and long modes. Within the
delay line the wet return of a 400 Hz tone moves to 300 Hz as the time grows,
or 500 Hz as it shrinks. Times longer than the line use the chip's separate
rate smoothing. At 120 BPM the transition is between DTIM 46 and 47.

### Regression check for the owner's live DTIM request

`dtim-wet` runs the assembled Flt+Dly SHARC routine from the candidate image
and measures the wet channel before the dry mix. For a 400 Hz signal in short
mode, the expected source travel per 16 output samples is 12 while lengthening,
16 at rest, and 20 while shortening. This gives 300, 400, and 500 Hz respectively.
The delay distance changes by +4, 0, and −4 samples during those intervals.
Each SHARC call in the fixture produces two such intervals. The long-delay
mode has separate coverage in `test_mnmchain.py`.

The test compares the maximum interpreted instruction count of each fixed
fixture with the v0.648-t2 baseline. The fixture measures one Flt+Dly voice.
The existing load, stereo-routing and on-device checks cover other conditions.
`delayctrl` separately exercises free turns and FUNC note divisions through
the emulated encoder dispatcher. The two checks cover the musical gesture
and the resulting DSP behavior.
