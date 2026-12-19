# Stereo lanes: native right channels for sample voices (Option B)

Stereo lane, branch `ep/stereo`, started 2026-12-18 (Eugene: "write the plan and start building"). Emulator work
only; nothing goes to a unit until Eugene asks. Working notes and the history of the decision:
`../../notes/STEREO.md` in the workspace.

## Why

De-Pattern's stereo (`src/dnfw/sampler/stereo.py`, here as of his ~v0.76-t3; his v0.84-t7 measured the same) wraps
each stock stage call: it copies the stage's state for the right channel in and out, compares memory to find what
changed, and detects the body's in-between gain steps from the audio. Measured on the SHARC runner (2026-12-18,
`scripts/sharc_stereo_cost.py`, estimate = instructions + 4 x L2 + 10 x DDR against the 666,667-cycle frame):

| per voice, % of the frame | whole block | stock chain (+ wrappers) | sample reader |
|---|---|---|---|
| mono ONESHOT | 1.1-1.4 | 0.1-0.4 | 1.0-1.1 |
| stereo ONESHOT, wrappers (kittito's copy) | 13.8-13.9 | 6.7-6.8 | 7.0 |
| stereo ONESHOT, wrappers (De-Pattern v0.84-t7) | 17.2-18.4 | 8.3-8.5 | 8.3-8.5 |

(t7's mono voice costs ~4.4 % on the same runner: compare the stereo-over-mono extra, ~12.5-14 % in both.) With
nothing sounding the stock chain already costs 28.8 % of the frame: **every stage runs for all 16 voices every
block, sounding or not** (traced: each stage call site is hit 16 times a block with one note). So one more lane
through the stages costs about 28.8 / 16 = **1.8 %**, against ~6.7 % for the wrappers. The Digitakt II works this
way: its body runs the same stage routines (byte for byte the DN2's) over 32 lanes where the DN2's runs 16 (static
read of DT2 1.17 section 7; not run).

## The stock voice body (sw 0x1c8ef1 .. its return at 0x1c304d), DN2 1.11

Traced order of one block (`scripts/sharc_body_order.py`; listing with `scripts/sharc_list.py`):

1. **Per-voice set-up**, 16 voices: the filter set-ups (Multimode `0xb82096` at 0x1c9268, R4 = the voice's filter
   state), base-width (`0xb813e8` at 0x1c929b), `0xb8028c` at 0x1c92b0 (amp), others through a jump table
   (0x1c91ad). These write this block's parameters into the stages' state blocks.
2. **The machine renders**, ours (the sampler, PERC) among them: each voice's block. Voice blocks are in DDR
   (voice 0: 0x804acf90).
3. **Stage-major passes over all 16 voices**, each a loop `R4 = state + stride v; R12 = R8 = block v; push R9 (32),
   R2; push the return; CJUMP stage (DB)`, then `I7 += 2`:
   - `0xb8251b` (0x1c9459, state 0x250020 + 0x14 v, R2 = 4)
   - the +4 dB step on every block (0x1c9478..0x1c94c5, SIMD, 0x3fcade01) when the voice's flag says so
   - `0x1cdb56` (0x1c95c9, 0x24fa20 + 0x60 v), `0xb80c39` the DC blocker (0x1c94fd, 0x24f320 + 0x70 v),
     `0xb8265b` (0x1c95b4, 0x250160 + 0x14 v), `0xb81368` base-width (0x1c959f, 0x2533e0 + 0x20 v): with one note
     sounding, each was called for all 16 voices.
4. **The per-voice loop** (from 0x1c9563): the filter type's render through the table at 0x8052dbc0
   (`docs/waverider-feasibility.md`: Multimode 0xb82342 at 0x1c98af, EQ 0xb81a16, Lowpass 4 0xb80f2e, combs
   0xb806f5, legacy 0xb81526 + the comb mix), `0x1cdb56` again between x16 and x1/16 (0x1c98d6..0x1c997e), then
   the amp `0xb80345` (0x1c99cc, 0x2547a0 + 0x2c v). The amp's call pushes more (I7 0x2ffd78 against 0x2ffd80).
5. **Two per-voice gain ramps** (0x1c99ed, 0x1c9a59: 16 voices each), the **pan stage** (0x1c9ae7, 16 voices,
   block x L gain and x R gain into each voice's stereo buffer), then the return.

## The design

- **A right lane per stereo voice, run by our code right after stock's amp loop and before the ramps** (a hook at
  0x1c99ed's loop entry): for each stereo voice, R's block through the same stage sequence the voice's L took this
  block, each stage called the way the body calls it (the convention above), with **R's own state, kept
  permanently** (no copy in and out).
- **R's parameters by running the voice's set-up arms a second time on R's state** (the same frame inputs give the
  same words), not by comparing memory. To check: that the set-ups read nothing that differs between lanes.
- **The in-between steps in our code**, read from the body (the +4 dB flag test, x16 / x1/16), not detected.
- **The ramps, pan, sums and sends**: as De-Pattern's hooks do (R's block into the R side, PAN as balance), with
  his t5 pan constants (`0x254F74, 0x254F7C, 0x1C`).
- **The reader takes L and R in one pass** from each 32-bit word (now: L, L again on a new note, R: ~6 % extra).
- Mono voices and the FM voices: untouched (stock's body as it is).

## Who writes the stages' state (B1, traced 2026-12-18)

`scripts/sharc_state_writers.py`, voice 0, all six filter types, the sound's parameters moving every block
(`docs/data/stereo-state-writers.json`). Every write into a stage's state block, by the routine that made it:

- **Set-up only** (parameters: the same for L and R): the amp's first seven words (`0xb8028c`), base-width's first
  six (`0xb813e8`), most of Multimode's (`0xb81d6d`), Lowpass 4's low words (`0xb81144`), the EQ's (`0xb81b45`).
- **The stage only** (history: R's own): e.g. `0x1cdb56` +0x10..0x34, the amp +0x1c..0x28.
- **The body itself**: `0xb8251b`, `0xb8265b`, `0x1cdb56` +0x0 and +0x4, Multimode +0x28.
- **Both a helper and the stage** (most of LP4, the EQ, the combs, the DC blocker's +0x60..0x6c, base-width
  +0x18/0x1c): helpers the per-voice loop calls (`0xb811f1`, `0xb81c8d`, `0xb818c7`, `0xb805d8`, `0xb80b93`,
  `0xb8135a`) write history words too: resets or interpolation. R must get the same helper calls on its own state,
  when and as L's voice gets them.

So a plain copy of parameter words is not enough: **the R lane has to make the calls the body makes for that voice,
decided by the same flags** (B3's real work: the body's per-voice decisions for one lane, about 0x1c9563..0x1c99d0
and the stage-major loops' flag tests). Calls whose words are pure parameters (the set-ups) can be replaced by a copy
of those words.

## The per-voice state, and the mirror design (B3, traced 2026-12-18)

**Every voice's chain state is one region, `0x24eba0..0x254a60`: 13 tables end to end, 16 voices each, 1,516
(0x5ec) bytes a voice** (the strides add up exactly; `scripts/sharc_call_sites.py`,
`docs/data/stereo-call-sites.txt`, traced at each callee's entry, all six filter types and a type change):

| table | stride | routines that take it as R4 |
|---|---|---|
| 0x24eba0 | 0x78 | `0xb827d8` (on a filter type change) |
| 0x24f320 | 0x70 | DC blocker `0xb80c39`; `0xb80b93` (type change) |
| 0x24fa20 | 0x60 | `0x1cdb56` |
| 0x250020 | 0x14 | `0xb8251b` |
| 0x250160 | 0x14 | `0xb8265b` |
| 0x2502a0 | 0x30 | set-ups `0xb809cb`, `0xb8088b` |
| 0x2505a0 | 0xcc | Multimode: set-up `0xb82096`, `0xb81d6d`, render `0xb82342` |
| 0x251260 | 0x12c | EQ: `0xb81b45`, `0xb81c8d`, render `0xb81a16` |
| 0x252520 | 0xec | Lowpass 4: `0xb81144`, `0xb811f1`, render `0xb80f2e` |
| 0x2533e0 | 0x20 | base-width: set-up `0xb813e8`, `0xb8135a`, `0xb81368` |
| 0x2535e0 | 0x48 | combs: `0xb80607`, `0xb805d8`, render `0xb806f5` |
| 0x253a60 | 0xd4 | comb mix / legacy: `0xb81734`, `0xb818c7`, `0xb81526` |
| 0x2547a0 | 0x2c | amp: set-up `0xb8028c`, render `0xb80345` |

(then `0x254a60`, the voices' block pointers). Every body call into this region has R4 = table + stride x voice +
an offset, and the stage renders have R8 = R12 = that voice's block.

**B3's design, refined from B2:** instead of re-implementing the body's decisions (which helper calls happen
depends on note starts, filter type changes and value changes; the body is the authority), **every body call whose
R4 falls in a stereo voice's columns is made a second time, right after L's, on R's own column** (R4' = R's base +
table offset + the same offset; R8/R12 = R's block where they were the voice's block). R's state is permanent and
evolves exactly as L's does: no copy in or out, no comparison, no detection. Left for explicit code: the body's
own writes into the region (`0xb8251b`, `0xb8265b`, `0x1cdb56` +0x0/+0x4, Multimode +0x28; the block of moves at
0x1c96d8..0x1c9714 on a type change), the +4 dB step and x16 / x1/16 on the block (their flag tests read), the comb
mix (0x1c9c12..0x1c9c44). A new stereo note starts R's column as a copy of L's (once).

Open from this trace: `0xb82440`'s R4 (0x940580) is outside the region; the EQ reads past its stride (De-Pattern's
footprint: to +0x1fc), so R's EQ column needs what those reads see; both to read before code.

## Milestones

| | what | done when |
|---|---|---|
| B0 | measure | done 2026-12-18 (table above) |
| B1 | the body mapped | order and convention done (above); per stage: which state words the set-up writes, which the stage keeps |
| B2 | the hook decided | R lane after the amp loop, set-ups re-run for R (default; FM voices untouched) |
| B3 | one voice's R lane, native | runner: R = L gives R bit for bit L, every filter type, moving parameters; R silent leaves L; cost ~2 % |
| B4 | one-pass stereo reader | each channel bit for bit an int16 mono sample of it; cost measured |
| B5 | N voices, the fallback, pan/sum/sends on voices 0..15 | the runner's stereo checks on G13 (De-Pattern's fixups) |
| B6 | gate steps in `ship_gate.py`, a full gate | only then a unit build, if Eugene asks |

## Open

- Whether every set-up arm can be re-run on another state block (any that keeps its own smoothing outside R4's
  block would need a lane of its own).
- The comb filters' own buffer (De-Pattern's t7 `wr_st_comb` handles its mix).
- Where the code and R's state go in L2 beside this fork's FR-02 effects code.

## B3 result (2026-12-18, SHARC runner)

The mirror lane works for one and two stereo voices (`SLOTS = 2`). What it took beyond the design above:

- **Every call site, not a list of stages**: 36 traced sites (`docs/data/stereo-call-sites.txt`, resolved to their
  CJUMPs with `docs/data/stereo-body-cjumps.txt`) plus 0x1c9935 and the two type-branch calls 0x1c9b7a/0x1c9b8f.
- **"On the block" decided at run time** (R8 or R12 is the voice's block), not from a site list.
- **Table 8's R column is 0x180 bytes**: the Lowpass 4 helper 0xb811f1 writes to +0x160 (past its 0xec stride, into
  the next voice's words); at 0x140, R's call spilled into R's table-9 column and the base-width diverged.
- **The zero guard**: R4 = 0 must bypass (a free slot's entry is 0).
- The data area shrank (no LPOST): 0x21c0 bytes ending at 0x200B7BC0; the code has 22 KB (16 KB used).

Checks (`sharc_waverider_m5.py --steps stereo`, all 14 PASS): R = L bit for bit the mono run in every voice's stereo
buffer, every track buffer and the main mix, every filter type with the sound moving (the comb types by the mono
fallback, as before); R silent; R = -L/2; a retrigger; high voices 9 and 15; slot release; the hook ABI (176 cases).

Cost (`scripts/sharc_stereo_cost.py`, % of a frame, extra over silent; kittito's tree with De-Pattern's wrappers in
brackets):

| | total | chain (body minus sampler) | sampler |
|---|---|---|---|
| silent | 67.38 (67.16) | | |
| 1 mono voice | +1.11 | +0.13 | +0.98 |
| 1 stereo voice | +13.09 (+13.81) | +6.0 (+6.7) | +6.9 (+7.0) |
| 2 stereo voices | +26.44 | +11.9 | +13.9 |

So the mirror is correct but barely cheaper than the copy wrappers. Where the R lane's ~6% goes is the wrapper, not
the R calls: every block call still compares L's block with LLAST three ways (the scale detection), copies LLAST,
and saves and restores two register frames. Next (B3b): the body's in-between steps (+4 dB at 0x1c948c, x16 / x1/16
around 0x1c9935) handled at their sites, so the detection and LLAST go; a lighter frame. Then B4, the sampler's R
read (6.9%, half the stereo cost).

Known: De-Pattern's unit tests for the old wrappers (test_v0647_fr02_stereo ring/slot-reuse/stage-cache,
test_t8_stereo_hot_state's pinned wrapper hash, test_t8_stereo_lookup's 4 slots) encode the old design and fail;
they are to be rewritten for this one. Two stray state words differ L/R (table 5 word 0, table 6 word 5) without
reaching the audio; to explain.

## B3b (2026-12-18): the detection replaced by hooks at the body's gain steps

The body's own multiplies on the voices' blocks are hooked where they happen: +4 dB (loop end 0x1c94b0), x16
(0x1c9926) and x1/16 (0x1c9975), each stock's `BIT CLR MODE1 0x200000` at its loop's end; the hook runs it, then
gives a stereo voice's R block the same multiply. The comb call (0x1c9c08) turns the voice mono for the block (R = L
from the amp on), as the detection's fallback did. No LLAST, no three-way compare. All 14 stereo checks PASS.

Cost (% of a frame over silent): 1 stereo voice +11.84 (B3 +13.09; De-Pattern's +13.81); 2 voices +23.93.
Profiled (one block, one stereo voice, `builds/wip/stereo-lanes-b3/prof.py`): the R lane's chain work is about
2.5% (R's stage calls ~4,300 instructions and ~780 L2 accesses; the wrapper ~6,200 instructions). The rest is the
sampler's R read: ~23,600 instructions and ~2,900 extra DDR accesses a block, far more than its 32 frames need (it
reruns the voice and copies its words). That is B4. Also: every voice pays ~3,500 instructions at the 39 sites'
entries when any stereo voice is in use (~0.5%).

## B4 (2026-12-18): one pass reads both channels (render's machines: ONESHOT, REPITCH, GRID, WERP)

A voice holding a stereo slot no longer runs twice. `render()` reads each stereo frame once and makes both sides:
each tap's value is 2 x its half (exactly what the weighted reader gave for that side: (L + R)/2 + L - R in 17-bit
floats), each side accumulated against the same coefficient in the same order (`_tick(dual=True)`, F7 and F2), both
floored the DT2's way; L through the voice's decimator, R through its own (RDEC[slot]); the same level, end fade and
note fade-in, each one step a sample for both; L to the voice's block, R to RBLK[slot] (a retrigger's second pass
adds, as L's). `dec_reset` clears R's decimator with L's. `stereo_voice` turns this on for a pass that holds a slot
(STSL >= 0 at pass 0, or the "L again" pass of a new note) and, when render used it, ends there: no R pass, no
copies of the voice's words. STRETCH, SLICE and the other machines keep the two passes.

To fit the sampler's 31 KB, `voice()` now places `render()` once (it placed it twice: WERP's call and the rest's,
the same code): 7,307 instructions.

Checks: all 14 stereo checks PASS (R = L and R = -L/2 bit-exact against the mono reads of each side, retrigger, high
voices, every filter type); the sampler step's model comparison (every rendered track's buffer and state, every block)
PASS; the sampler unit tests (183) PASS. Two sampler-step checks fail for reasons outside this change (see the base
run, below).

Cost (% of a frame over silent): 1 stereo voice **+8.05** (B3b +11.84; De-Pattern's +13.81), 2 voices +16.35.
The sampler's part of a stereo voice: +4.3 (B3b +6.9).

The two failing sampler-step checks fail identically on the commit before B4 (2dda3aa0, run 2026-12-18): "ONESHOT
plays KICK as the DT2's reader does" (its reference model, `../dt2s117/research/tools/models_reader.py`, is not in
this workspace: the error defaults to 1.0) and "PERC beside them is bit-exact" (8 blocks, output exact, 8 state
words differing): both before this change, not from it.
