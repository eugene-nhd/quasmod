# DSP speed-ups (test build 0.648-t3, for v0.649)

The DSP does less work for the same output. Nothing you can hear changes, and the controls and screens are untouched. Every change in the first table is bit-exact: each output sample and each memory word comes out as in v0.648. The one exception is the sample-voice rest (below), which changes only signal already under -96 dB. The Monomachine effects code, D-TIM's included, is byte for byte v0.648's.

Status: **not gated.** The full gate (`BUILD RULES 12:4:26`, the gatekit's `run_gate.sh`) has not run on this commit yet, so it must not be flashed.

## The limit that decides what can go in

The DSP image (section 7) may unpack to at most 1,048,575 bytes, and v0.648 used 1,048,572, which leaves 3 bytes. Any speed-up that adds code cannot go in until something else shrinks. Every change in the first table makes the code smaller or keeps its size. Together they free **1,056 bytes**: perc.asm is 952 bytes smaller, smp.asm 88 and stereo.asm 16. The sample-voice rest then uses some of those bytes, and moving the sampler's three per-sample loop counts into registers (rc3) gives some back: the DSP image unpacks to 1,047,756 bytes, **816 bytes** under v0.648's.

## What changed

| Item | Where | What it does now | What it did before |
|---|---|---|---|
| Loop step-down | `dsl.Prog(fast=True)`: `loop`, `loop_r` | `Rn = Rn - 1`, one 16-bit instruction | `R12 = 1; Rn = Rn - R12`, two instructions (8 bytes), on every pass of every loop |
| B4 | `perc.program.out_guard` | Clamp limits, the 0xFF mask and the count live in registers for the block. The largest exponent byte is kept with `MAX`, and the NaN/Inf flag is set once after the loop | It loaded the constants and branched on every sample (32 a slot, 16 slots), and kept the count in an L2 word |
| B3 | `perc.program.mnm_ages`, place() | The rank counts with one conditional increment a compare (`COMP; IF LT R8 = R8 + 1`). `u` and the count stay in registers, and RANK_U/RANK_N are written once at the end with the values the loop used to leave | It branched for each of 256 compares and made 4 L2 accesses a pass |
| B8 | `perc.program.mnm_ages`, listen() | The 32-sample peak loop counts in R10 | It counted in an L2 word: 2 L2 accesses a pass |
| Sampler loops (rc3) | `sampler.program.render`, `render_stretch`, `silence` | The 32-pass loops count in R4, R14 and R1 (checked: no part of each loop's body uses that register) | They counted in an L2 scratch word: 2 L2 accesses a pass |
| A1-lite | `sampler.program.render`, `_decimate` | The decimator's four coefficients are copied from DDR to L1 scratch (`dc0..dc3`, 0x2e00a0..0x2e00b0) once a voice block | It read them from DDR on every sample (8 DDR reads a sample, 10 cycles each in the cost model) |

### Sample voices rest once silent after their AMP (DSP-architectural-ideas item 1)

Since v0.29 and v0.31, Machinedrum and Monomachine voices rest after 64 blocks (43 ms) under -96 dB after the chain. Sample voices never did: a looping sample, any STRETCH voice or a long one-shot kept rendering at full cost after its AMP had closed, until the ColdFire gave that voice to another machine.

PERC's entry (`mnm_ages`) already counted those blocks for sample slots, but nothing read the count. Now:

- **`quiet_gate`.** After each sample voice's block, it writes `GATE[t]`, a word for each slot at MNM scratch + `GATE_OFF`. `GATE[t]` is 1 when the voice's own output (every fourth sample, before the chain) peaked under `QUIET_PRE` (-60 dB), or when a stereo slot plays it. When the gate is 1, `mnm_ages` holds the slot's count at 0. So the count grows only while the voice itself sounds and the chain silences it, and a gap in a loop or a sample's leading silence never rests it. `mnm_ages` clears the word as it reads it, so a slot the sampler did not write this block (another machine's, a voice the guard left out, an ended voice) reads 0, and the Machinedrum and Monomachine counts behave exactly as before. An ended sample voice (`on` and `walive` 0) writes nothing, so it counts toward its rest and the guard frees its time again, as before v0.649.
- **`quiet_retire`.** At the voice's next block, if the count has reached 64, the voice ends the way a played-out ONESHOT ends: `on` = 0, and `walive` = 0 for WERP. It stops rendering, and the guard holds no time for it, until its next note. A note clears the count, so a new note is never ended.

Output changes only after 43 ms of post-chain output under -96 dB with the voice's own signal above -60 dB, which means a closed AMP. Below that point every word is as before. The old-vs-new model comparison (MD/MnM runs, gold set, guard, ranking, sampler render) is unchanged.

The DSL's `fast` flag is off for the effects programs (`mfx2`, `mfx`: prefixes m2, m2z, mj, fx), so `mfx2.asm` and `mfx.asm` stay identical. **D-TIM is not touched.**

## How it was checked (in the cloud, single steps only)

- **The model, old against new.** The v0.648 model and the new one ran the same inputs, and the outputs and every memory word matched. The inputs covered every Machinedrum machine with effects off and on, every Monomachine machine (76 runs), the gold set (102 cases), the guard on buffers holding finite, huge, infinite and NaN samples, the Monomachine ranking, and the sampler render. The only words that differ are the four new `dc` scratch words and the sampler's loop-count word, which the render loops no longer use.
- **The asm against the model.** The SHARC runner checks each step bit for bit. The results are in the hand-over notes.
- **Registers.** `out_guard` now also uses R5-R7, R14 and R15. perc.asm saves R0-R15 on entry and PING's tail restores them. After the voice, `guard.around` and the slot loop load their own registers, so nothing reads the changed ones.
- **mfx2.asm and mfx.asm**, D-TIM included, are byte-identical to v0.648's.

## Deferred, and why

| Item | Why it waits |
|---|---|
| B5, A4, A5, B1 | They are in the effects code (mfx2), and that code stays byte-identical so D-TIM is untouched |
| A1-full, A2, A3 | They need L1 room that has to be confirmed on the unit first, or more room than is free |
| B6 | Unswitching the loop adds code, and there is no room until this batch is in |
| C1-C5 (generator rework) | Bigger projects. Each needs its own test build |
| A stereo voice's rest | A voice holding a stereo slot keeps its gate at 1 and never rests. Its R block isn't the one PERC's entry listens to, so it plays on until its sample ends or the voice is reused |
| Coefficients as immediates | Rejected: it would publish Elektron's numbers in the public asm |

The 816 bytes left free are the room the next speed-ups need.

## Instruction budgets (rc3)

rc2 put the sample-voice rest's checks in the sampler's own time and went over `verify_grid_dsp.py`'s reference budget by about 150 guest steps a block (it measures the sampler alone). rc3 brings it back under: the loop counts in registers (64 steps a voice block), no GATE write for slots that aren't sample machines (90 steps a block), and no gate check for an ended voice. grid-dsp now measures 18462/17758/17788 and 18474/17661/17661/18811/7008 against references 18533/17780/17810 and 18545/17683/17683/18887/7094: the same margins as the speed-ups alone had.

## 0.648-t4: D-TIM

Owner's go-ahead, 2026-12-04. The guideline is `DTIM-optimization-and-FUNC-findings.md`. The delay-time logic was checked line by line against the Monomachine's own delay (chain.lst P:$982..$A53) and already matches it, so none of it moves. That covers the 4-sample glide a block, the fixed 0.75× / 1.25× read for the whole block while gliding, R's gate and smoothing, the read anchor at W − floor(D), and `dly_prepare` twice a call.

| Item | What changed | Sound |
|---|---|---|
| F1 | FUNC + DTIM moves one division every 16 detents of travel, the first after 8. It shares `travel()`'s gesture through the new `fq_gesture`, so another control, a reversal, a 2 s pause or a value changed underneath starts over. Each knob event moves it at most once (`smp_knob_seq`, counted in rec.c). Native tests: `test_v0647_fr03_dtim_snap.py`. Emulator: `delayctrl`'s setter cases and live FUNC turn | None (ColdFire only) |
| D2 | The three per-sample wraps and the read start's wrap are `IF GE/LT F = F ∓ F` (`Prog.if_fop`, `ifz_fop`, `if_iop`) | Identical |
| D3a | `F = FLOAT R` (`Prog.float0`) instead of `R12 = 0; F = FLOAT R BY R12`, 3 a sample | Identical |
| D4 | I3 walks the lanes: set once a call, `MODIFY(I3, M6)` each sample. C t1 is no longer used | Identical |
| D5 | DBAS/DWID's coefficients, the send and the feedback are computed in the first half only (R14 = 1 at the call). `cin` (by R) and the colour filter's coefficients stay every half, because Flt+Dly v2's filter rewrites `gl`, `kl` and `a1l..a3l` before the second half. The findings had missed that | Identical |

**Checked.** The v0.648 model and the t4 model ran 42 scenarios through `run_frame`, covering both halves and every kind: Flt+Dly, Flt+Dly v2 and MnM Dly. They included DTIM p-locks into and out of long mode, DSND 0/40/64/100/127, three tempos, the colour filter, inputs past the clamps, and ±0 blocks. Every output word was identical, and the only memory word that differs is the unused C t1.

**Left out, and why:**
- **D1 and D6.** Unswitched loop bodies would add more code than the DSP image's free 819 bytes.
- **D3b (CLIP).** It is a new instruction form for this tree.
- **D7.** It waits for a load-meter measurement on the unit.
- **B1.** It changes sound below −60 dB.
