# v0.637 worklog (owner's round of 2026-11-23, continuing v0.636)

Branch `v0637` from v0.636's 9ba7eba. Read `docs/v0636-worklog.md` first for the requests and what
v0.636 left. The owner's answers this round (2026-11-23):

- OTT is **out** (14:32).
- The Monomachine AMP/FILT/EFX pages on the MnM and MD instruments run **the Monomachine's own chain**,
  ported from its DSP and optimised for the DN2 ("making it your own"), not the DN2's stock engine.
- Stereo: no answer; taken as **accept + play as a mono mix** (L + R) / 2 for this build (told).
- The owner supplied the Machinedrum UW 1.63 flash image (`md_uw_os1.63.bin`, sha256 68542e30..., the
  bench's pinned one) and the Monomachine's (`sfx6-60_os1.32b.bin`, 369849175...).

## The owner's gate logs on 9ba7eba (gate4..gate9) and what each failure was

| step | failure | cause | fix (v0.637) |
|---|---|---|---|
| sharc:decode (gate9) | every instruction `'?'` from selmap | `SELMAP = "/root/selmap-target/..."`: the owner runs as a user, `/root` unreadable, selmap never ran | scripts/sharc_waverider_render.py `_tool()`: `$SELMAP`, `~/selmap-target`, `/root/...`, the repo's and the bench's trees, PATH; a selmap that cannot run stops the step with one line |
| sharc:mfx (gate7), unit (gate4, 32 failed) | the v0.632 effects' checks | v0.636 moved CHORUS/FLANGER/PHASER/REVERB post-sum (mfx2); ping.asm keeps RING MOD | test_mfx.py: RING MOD only (+ the four handed on); the plain model (mfx/live.py) hands them on as the program does; runner step mfx rewritten for that; new test_mfx2.py; runner part `mfx2` added to the gate |
| machines (gate7) | every FLTR pick gave 0 | v0.636's MACHINE SEL always opens on SYN; the sweep expected FLTR's column from the FLTR page | the sweep presses RIGHT (FLTR column), each pick from the top; and checks MACHINE SEL opens on SYN from the FLTR page |
| drive (gate8) | "FUNC + YES held previews it; let go, it stops" | v0.636's preview plays on after the release (the DT2's) | drive and drive_nest: plays on after release, the next key stops it |
| unit: test_waverider_dsp (2), test_waverider_mod (1) | the seventh DSP patch (mfx2's JUMP), mfx2's DDR tables, the start-up lights' 268 bytes | v0.636 additions not yet in the tests | tests updated |

## Done (each checked; see "Checks" below)

- **Effect pages (FLTR slot, types 6..10)**: page 1 is the Monomachine's FX page, its cells in its order
  (CHORUS DEL DEP SPD MIX / FB WID LP; FLANGER and PHASER without LP; REVERB DEC DAMP GATE MIX / HP LP).
  **No TYPE** on any effect (RING MOD's hidden too). INP stays 64 (unity) and is not shown. Page 2: BASE,
  WDTH, TRIG. `dnfw.mfx.pages`.
- **Start values** (MACHINE SEL's FLTR commit, md_page.c `mfx_filter_commit`, edit at 0x4005BBE0): the
  Monomachine's own (monomodule SpecData), but **WID 127**, **TRIG ON**, BASE 0 / WDTH 127. Stock's
  commit had left FB at 127 (Multi-Mode's FREQ), WID and LP at 0, TRIG off.
- **The overrun click**: the post-sum effects (mfx2) ran after the voices' guard, in the stock's tail,
  with no time limit of their own (sixteen REVERBs: about a third of a frame). They now keep a deadline:
  before each effect track, frame time so far + the track's expected cost must fit under
  DL = P - P/8 - POST (POST, the stock's work after the effects, measured each frame from idle_load's
  AFTER, held at its peak); a track that does not fit stays dry that block (state kept) and is counted
  (guard words 0x2DE0E4..0x2DE0F7). `dnfw.mfx2.program.deadline`, `in_time`, `finish`.
- **Chorus feedback**: the port reaches the Monomachine's full gain (-(FB/128 + 0.0077), ~ -1.0 at 127;
  v0.632 stopped at 0.9). test_mfx2 holds FB 127's ring to the chip model's within 5 %.
- **CPU**: CHORUS 5,394 -> 4,964 instructions an MnM block (-8 %; its six taps hold dn, pos, the write
  position and the line in registers), REVERB 12,812 -> 11,908 (-7 %; the room's addresses added once a
  block). Every output word the same (test_mfx2 GOLD: sha256 of 300 blocks at 48 kHz).
- **DDRW TIME** (the owner, 05:40): the handoff's 0.58..0.60 fixes, applied: DDRW's host code had been
  aliased to SID's by md/voice.py's `_same_code("host")` (every Monomachine host "the same"), so
  `_host_ddrw` (TIME and BR) never reached the DSP; now each machine's own. TIME reads the
  Monomachine's own reciprocal table (X:0x144C49, 128 words, after FM+'s tables) with its
  tempo-dependent, per-voice glide (the handoff's measured 34,688 BPM/TIME pairs). test_mnm, test_ddrw_dispatch.
- **Stereo samples** (the site's "keep stereo"): format 2 (int16 L R) accepted (the stereo branch's
  stage 1 and 2a: ST in the browser, TRIM by frame size, the DSP plays (L + R) / 2 on every reader);
  the +DRIVE preview of a stereo sample summed on the ColdFire as it is read. Not yet: true stereo output
  (stage 2b..4), the slice editor's deep zoom and the transient finder on a stereo slot (they decline it).
- **Gate steps added**: `lpq` (LOAD TO PROJECT: 40 asked at once, all queued), `trigsamp` (trig held + D:
  the sample list as the lock's; released, it goes), `stfmt` (stereo format), the FLTR sweep's start
  values and FB/TRIG cells, MACHINE SEL from the FLTR page on SYN, runner part `mfx2` (bit for bit,
  four effect tracks at once, the deadline fed late).

## Not done yet

1. The Monomachine chain (AMP/FILT/EFX) on the MnM and MD instruments, SYN cycling to them. Research:
   `research/mnmfx/chain_notes.md`; the oracle runs: `../mnm-research/mnmre/h/mnm_chain` (render + chain
   in dsp56kEmu). DSP room: 11 KB left in the 1 MiB section (b3: 1,037,428 of 1,048,575).
2. DPRO-BBOX (pool-backed, the 24 ROM sounds as a WAV pack: `bbox-samples/rom-24`).
3. The handoff's DT2 UI items not yet in (preset pool, bank tabs ...).
4. LFO stress on every new instrument/effect (runner: parameters moving every block).
5. The full gate on the final build, the video, the zip.

## Checks run here (bench rebuilt from the handover; CPython, no PyPy: the proxy refuses PyPy's host)

- The bench reproduces the owner's tested build byte for byte (b0194068...3c77).
- Preflight .. overbridge PASS on 9ba7eba.
- test_mfx.py 30 passed; test_mfx2.py; test_mnm.py + test_ddrw_dispatch.py 724 passed; test_sampler
  stereo; test_waverider_dsp patches/DDR.
- Runner mfx2 (before the CPU work): bit for bit every block, the deadline fed late leaves the track dry
  with its state kept and counts 4 skips.
