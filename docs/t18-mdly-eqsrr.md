# 0.648-t18: MnM Delay's EQ and SRR

The owner, 2026-12-11: "I want you in the delay machine. I want you to add EQF, EQG, and SRR for the delay
parameters, as it's missing those. They should be present in the monomachine firmware studies." Of the three
placements offered, the owner picked the second: **MnM Delay back in the FX list, its knobs where they were, EQF on
F, EQG on G, SRR on page 2's A.**

## The page

| Cell | Before | 0.648-t18 | Start value |
|---|---|---|---|
| A | DTIM | DTIM | 64 (as before) |
| B | DSND | DSND | 32 |
| C | DFB | DFB | 28 |
| D | DBAS | DBAS | 0 |
| E | DWID | DWID | 127 |
| **F** | - | **EQF** (EQ Frequency) | **64** |
| **G** | - | **EQG** (EQ Gain) | **64** |
| H | INP | INP | 64 |
| **page 2 A** | - | **SRR** (Sample Rate Red) | **0** |

The start values are the Monomachine's own (its DELAY machine's EQF 64, EQG 64, SRR 0). EQG 64 is the Monomachine's
+0.9 dB at the band; 63 is flat. MnM Delay (type 12) is offered again in the FX list, in its type's place after MnM
Reverb (`dnfw.mfx.coldfire.LISTED`); MnM Filter and MnM Flt+Dly v1 stay off the list as before. EQF and EQG are the
FLTR page's RESO and TYPE records (the effect's P5 and P6), SRR the EDEL record (the frame word MnM F+D's DTIM is
on), so parameter locks, LFOs and the mod matrix reach all three.

## What runs

`dnfw.mfx2.mnmeqsrr`, before MnM Delay's delay, on every MnM Delay track. In order: INP (as before), the EQ, the
SRR, then the delay, whose code is byte for byte as it was (DTIM, its sound and its code untouched).

- **EQ** (the Monomachine's P:$56D..$5BC): a second-order allpass whose centre is EQF (cos w0 from the table at
  x:$141CA7, the width from x:$143F95, the index EQF x 1199 / 128) and whose two gains are EQG's (x:$144446,
  x:$1444C6, x:$144546): out = G2 x + G3 ap. EQG 63 is G2 1, G3 0: the input, exactly.
- **SRR** (P:$8FA..$97B): the Monomachine's two-stage linear resample: the input read down at its step (inc, the
  table at x:$144946), then back up to the block (S, x:$1448C6). SRR 0 is a step of one sample: the input, two
  samples late (the Monomachine's own latency, kept).

The tables are read from the owner's Monomachine OS at build time (`dnfw.mnm.rom`; never in the repository) and ride
the power-on table chunk at `dsp.EQS_TABLES_DDR` (after SWAVE's; nothing before them moves), their last word a magic
word. At 48 kHz the centres, the widths and the SRR's rate are kept in Hz (cos w0 and the width re-mapped by
44.1 / 48, inc by 48 / 44.1). Without the magic word (the table chunk not in) the EQ and SRR are left out and the
delay runs as before.

**Limits.** The EQ's input, its allpass state and its output are held to +-8 x a voice's full scale, MnM Delay's own
headroom (its mixer holds the dry and the echo there). A state that is not finite (NaN, an infinity) starts its
channel over at the next block; the SRR's phase is put back in range whatever it holds; the SRR never reads outside
its block's buffers. Where the Monomachine itself reads stale words (an SRR turned down while its phase is past the
new step), this port holds its oldest value for that one block and is the Monomachine's again from the next.

**Code.** mfx2.asm had 1,182 bytes free; the EQ and SRR are about 1.6 KB. They are their own object, `mfx2e.asm`, in
L2 right after PERC's span (0x200E6000, 4 KB), a leaf subroutine mfx2.asm calls only on an MnM Delay track
(`program._eqsrr`). The hardware-rule gate covers it (`scripts/gate_hwrules.py`).

## Against the Monomachine

`scripts/t18_eqsrr_ref.py` (gate step `mdly-eqsrr-ref`) runs the DSP code's DSL at 44.1 kHz on the Monomachine's
own tables against golden runs of its OS 1.32B DSP code (made in its emulator; kept outside the repository, required
by their SHA-256): MDLYSRR, 160 cases (every SRR value held, jumps, steps, full scale), and MDLYEQ, 227 cases (an
EQF x EQG grid, jumps, quiet and loud inputs, impulses).

- SRR: every block the chip's within 1e-5 of full scale (measured 1.2e-6), but the blocks where the chip reads
  outside its streams (above), where every output is within the values read.
- EQ, up to where the chip's allpass word clips (the port's headroom is wider by design), the difference above 7 Hz:
  at EQF 32 and up at most -47.5 dB rms (measured -48.8), below EQF 32 at most -27 dB rms (measured -29.5: the
  chip truncates its allpass word each sample, a DC drift its lowest bands amplify; the float port has none).
- Negative controls it must catch: EQF 64's cos w0 1e-3 off, SRR 64's step 1e-4 long.

## Cost

Measured as every effect's was (`scripts/emu_fx_load.py`, chains of 2 and 6, M2 and M6, SRR 0: the most first-stage
steps): 16,555..16,631 cycles a track a frame, against the delay's 12,000 alone. MnM Delay's estimate (`EST`, the
DSP's own admission, and `RC_EST_MDLY`, TRACK ROUTING's "CPU" limit) is 21,000 (x 1.25, with room for the dozen
instructions that put I4 back after them), up from 15,000: about 9
MnM Delay tracks fit the effects' budget in routes, where 13 did. No other effect's estimate changed.

## Checked

- `test/test_t18_mdly_eqsrr.py`: the tables (44.1 kHz every word the chip's; 48 kHz the Hz kept), EQG 63 at SRR 0
  the input two samples late exactly, every corner of EQF, EQG and SRR on inputs up to 1e30 bounded and finite,
  garbage state and phase, an SRR turned down, the program reading F, G and page 2's A, MnM Delay without its tables
  the delay as it was, every other effect as it was with them, the page, the layout.
- The SHARC runner's mfx2 step (`_mfx2_mdly_eqsrr`): the assembled code held to the model bit for bit on MnM Delay
  tracks at their start values, every knob at its top on a full-scale tone, and EQF, EQG and SRR jumping every
  block; the magic word cleared mid-run. Its other MnM Delay checks set EQ flat and SRR 0.
- The gate: `mdly-eqsrr-ref`; `fxload-mdly` (M2, M6, KM8: none left dry, the estimate held to its cost; CM: MnM
  Filter -> MnM Delay -> Reverb); `fxload-xmdly` (XM8F: 8 MnM Delays with 4 FM Tone tracks, no overrun, every
  block at most 0.97 of the frame).
