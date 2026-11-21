# FLEX out of the firmware (private v0.631)

Mark, 2026-11-19: "Omit Flex from this existing firmware", to make room in the 2 MiB image
(v0.63 had 89 bytes free). Done the way v0.48 took BOUNCE out (`docs/bounce-removal-plan.md`).

## The rule

Remove what FLEX **does** on the ColdFire. Keep what an **older project** needs to load.
**The DSP is untouched**: section 7 is byte for byte v0.63's.

## What stays

| piece | why |
|---|---|
| type 17 known to every table (name FLEX / FLX, pages, sample row 6) | a FLEX track from an older project must hit known rows |
| the lock store's recorder-trig record (stored id 202), `slide.c` unchanged | recorder trigs saved in patterns sit beside the slides; reading, saving and copying them must not change |
| the DSP: buffer directory, buffer SAMP codes, take level, MUTE | untouched DSP is the condition |
| a type-17 voice's SAMP written OFF every frame | a loaded FLEX track plays nothing |
| a sample machine whose SAMP is a FLEX buffer's code (v0.55..v0.63) written OFF | no buffer is ever recorded now |

## What went (ColdFire only)

- `csrc/sampler/rectrig.c`, whole: recorder trigs, the eight buffers, Q.REC, MUTE SRC, the
  per-track FLEX REC settings.
- `rec.c`: the FLEX REC panel (both pages, its knobs and keys, trig and page LEDs, CLEAR BUF,
  FUNC + YES save, GAIN), the Q.REC wait on the RECORDER, a held step's REC lock on H,
  SAMP past 127, the fresh-FLEX-track defaults.
- `smp_page.c`: the panel's draw, the B1..B8 rows and labels, the F bank letter.
- `link.c`: the REC trig / Q.REC command channel, the allocator's buffer candidates, the span
  drop on a buffer take, `smp_save_keep`, `smp_push_slot`.
- `fmt.c`: BUF's text and its quantised knob, SAMP's buffer rows, `smp_samp_direct`.
- `coldfire.py`: `LED_SITE` and `MUTE_SITE` are not patched (stock's bytes again); FLEX is
  not in MACHINE SEL (`machines.BOUNCE_LISTED = False`).

## Measured

- USB upgrade room: **8,775 bytes** free with FLEX out (v0.63: 89). The slice editor's glide
  and held arrows then cost 404, leaving 8,371.
- Sections 2, 7 and 8 identical to v0.63's.

## Still to do before any flash

- The gate's FLEX steps (`flexpool`, `flexcore`, `flex`, `flexplay`, `mute`) test what is gone:
  replace them with a `flexgone` step in the pattern of v0.48's `bouncegone` (a loaded FLEX
  track plays SAMP OFF, nothing is sent to the DSP over recorder trigs, FUNC + VOICE opens the
  ordinary RECORDER, trigs and a slide through SAVE / LOAD byte for byte, LED_SITE and
  MUTE_SITE hold stock's bytes, SAMP stops at 127).
- `link16`'s fifth take (`smp_save_keep`) goes with the save it tested.
- A full `ship_gate.py` run. Nothing here is cleared.

## v0.635: FLEX out whole

Mark, 2026-11-20: "ensure that no leftover and unused code is present in regards to Flex. Use
that to make space." v0.631 kept what an older project needed (the rule above); v0.635 keeps none
of FLEX's code and handles an older project another way.

**An older project.**
- A FLEX track (type 17) loads as a **ONESHOT**, its values as they were. The stored-sound LOAD
  (`0x400dd1ea`) reads the type byte through `smp_load_type` (`csrc/sampler/hooks.S`; site
  `0x400dd2ae`, `coldfire.LOAD_TYPE_SITE`), which turns 17 into 8. No sound in RAM has type 17
  now; its rows in the type tables are ONESHOT's names (`coldfire.ROW_OF`), an empty label row,
  and the DSP's machine lookup reads FM Tone for it, as for any type with no engine.
- Its SAMP (a buffer's code, 129..144) arrives at the DSP as stock's smoother clamps it, 0..127:
  127, slot 126, one of the DSP's own (`REC_FIRST`..), which no loader or take fills, so it is
  silent. The same holds for a sample machine whose SAMP was set on a buffer (v0.55..v0.63).
- Recorder trigs (the lock store's stored id 202) load as nothing: stock's LOAD skips the id and
  `sl_load` no longer brings it back. Slides beside them load as they were.

**What went, besides v0.631's.**
- ColdFire: the per-frame SAMP OFF loop (`smp_mod_apply`), type 17's sample row (the sample
  tables have six rows again, `SMP_IDX` one range), BOUNCE's page pick in `wr_page`, the FLEX
  page, record 244 (BUF), the FLEX REC defines, the REC trig lock kind (k 2) in `slide.c` with its
  clipboard, knob and page helpers, the QREC command words and the sequence numbers' bit-15 skip,
  v0.41's REC TRIGS view flag, "Flex" / "FLX".
- DSP (`dnfw.sampler.program`): type 17 played as ONESHOT, the buffer halves (the slot bound back
  to the pool's 128), the buffer directory's entry and take destination, the take's steps and its
  tempo fit, the take GAIN (its two words at `0x2e0080`; MON stays at `0x2e0088`); the sample
  machines dispatched by one range again. `smp.asm` 4,984 -> 4,798 instructions.
- The gate: the SHARC runner's `flexlevel` step; the rec step's buffer run (now: a ONESHOT on SAMP
  129 plays nothing); the dead `flexpool`, `flexplay` and `mute` steps and their scripts;
  `flexgone` rewritten for the above.

**Measured** (with the v0.635 start-up animation in): MAIN OS -744 bytes stored, DSP -284.
