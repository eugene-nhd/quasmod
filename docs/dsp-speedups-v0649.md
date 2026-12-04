# DSP speed-ups (test build 0.648-t3, for v0.649)

The DSP does less work for the same output. Nothing you can hear changes, and the controls and screens are untouched. Every change in the first table is bit-exact: each output sample and each memory word comes out as in v0.648. The one exception is the sample-voice rest (below), which changes only signal already under -96 dB. The Monomachine effects code, D-TIM's included, is byte for byte v0.648's.

Status: **not gated.** The full gate (`BUILD RULES 12:4:26`, the gatekit's `run_gate.sh`) has not run on this commit yet, so it must not be flashed.

## The limit that decides what can go in

The DSP image (section 7) may unpack to at most 1,048,575 bytes, and v0.648 used 1,048,572, which leaves 3 bytes. Any speed-up that adds code cannot go in until something else shrinks. Every change in the first table makes the code smaller or keeps its size. Together they free **1,056 bytes**: perc.asm is 952 bytes smaller, smp.asm 88 and stereo.asm 16. The sample-voice rest then uses 340 of those bytes, so the DSP image ends **716 bytes** under v0.648's.

## What changed

| Item | Where | What it does now | What it did before |
|---|---|---|---|
| Loop step-down | `dsl.Prog(fast=True)`: `loop`, `loop_r` | `Rn = Rn - 1`, one 16-bit instruction | `R12 = 1; Rn = Rn - R12`, two instructions (8 bytes), on every pass of every loop |
| B4 | `perc.program.out_guard` | Clamp limits, the 0xFF mask and the count live in registers for the block. The largest exponent byte is kept with `MAX`, and the NaN/Inf flag is set once after the loop | It loaded the constants and branched on every sample (32 a slot, 16 slots), and kept the count in an L2 word |
| B3 | `perc.program.mnm_ages`, place() | The rank counts with one conditional increment a compare (`COMP; IF LT R8 = R8 + 1`). `u` and the count stay in registers, and RANK_U/RANK_N are written once at the end with the values the loop used to leave | It branched for each of 256 compares and made 4 L2 accesses a pass |
| B8 | `perc.program.mnm_ages`, listen() | The 32-sample peak loop counts in R10 | It counted in an L2 word: 2 L2 accesses a pass |
| A1-lite | `sampler.program.render`, `_decimate` | The decimator's four coefficients are copied from DDR to L1 scratch (`dc0..dc3`, 0x2e00a0..0x2e00b0) once a voice block | It read them from DDR on every sample (8 DDR reads a sample, 10 cycles each in the cost model) |

### Sample voices rest once silent after their AMP (DSP-architectural-ideas item 1)

Since v0.29 and v0.31, Machinedrum and Monomachine voices rest after 64 blocks (43 ms) under -96 dB after the chain. Sample voices never did: a looping sample, any STRETCH voice or a long one-shot kept rendering at full cost after its AMP had closed, until the ColdFire gave that voice to another machine.

PERC's entry (`mnm_ages`) already counted those blocks for sample slots, but nothing read the count. Now:

- **`quiet_gate`.** After each sample voice's block, it writes `GATE[t]`, a word for each slot at MNM scratch + `GATE_OFF`. `GATE[t]` is 1 when the voice's own output (every fourth sample, before the chain) peaked under `QUIET_PRE` (-60 dB), or when a stereo slot plays it. When the gate is 1, `mnm_ages` holds the slot's count at 0. So the count grows only while the voice itself sounds and the chain silences it, and a gap in a loop or a sample's leading silence never rests it. Other slots' gates are 0, written by the sampler's `other` path, so the Machinedrum and Monomachine counts behave exactly as before.
- **`quiet_retire`.** At the voice's next block, if the count has reached 64, the voice ends the way a played-out ONESHOT ends: `on` = 0, and `walive` = 0 for WERP. It stops rendering, and the guard holds no time for it, until its next note. A note clears the count, so a new note is never ended.

Output changes only after 43 ms of post-chain output under -96 dB with the voice's own signal above -60 dB, which means a closed AMP. Below that point every word is as before. The old-vs-new model comparison (MD/MnM runs, gold set, guard, ranking, sampler render) is unchanged.

The DSL's `fast` flag is off for the effects programs (`mfx2`, `mfx`: prefixes m2, m2z, mj, fx), so `mfx2.asm` and `mfx.asm` stay identical. **D-TIM is not touched.**

## How it was checked (in the cloud, single steps only)

- **The model, old against new.** The v0.648 model and the new one ran the same inputs, and the outputs and every memory word matched. The inputs covered every Machinedrum machine with effects off and on, every Monomachine machine (76 runs), the gold set (102 cases), the guard on buffers holding finite, huge, infinite and NaN samples, the Monomachine ranking, and the sampler render. The only words that differ are the four new `dc` scratch words.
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

The 1,056 bytes this batch frees are the room the next speed-ups need.
