# v0.636 worklog (owner's round of 2026-11-21 05:23)

Read this first after a context reset. Branch `v0636` from tag v0.635 (44bc13d).

## The requests, with the owner's answers (05:38)

1. Start-up: every button light (not only the trigs) pulses with the logo.
2. FUNC + SYN opens MACHINE SEL on the instrument (SYN) column, never FLTR.
3. LOAD TO PROJECT loads every selected sample. Cause found: `LPQ 16` in csrc/sampler/link.c
   (smp_lib_load refuses past 16 queued).
4. FUNC + YES previews the highlighted sample while selecting samples (the DT2's +Drive browser:
   FUNC + YES previews about 10 s; RIGHT opens SAMPLE ACTION). Ours: FUNC + YES marks (v0.29).
5. Holding a trig and turning D (SAMP, a p-lock) on the Digitakt sample machines opens the sample
   list, as a plain turn does (owner: "holding down a trig on the Digitone ... sample selection,
   as it's on a Digitakt Instrument").
6. DPRO-BBOX: a new instrument from the MnM firmware (manual: 24 percussive 12-bit sounds over two
   octaves from C-3, repeated with pitch; PTCH START RTRG RTIM ...), with AMP/FILT/EFX pages. The
   owner's 49 "MonoDrums NNN.aif" are at /home/claude/work/in/mnmdrums/x/ if the firmware lacks them.
7. Stereo sample import working with de-pattern.github.io/dn2mk2 ("keep stereo").
8. Chorus: FB at 100 % should sound like 120 % (match the MnM); lower CPU.
9. Indicators: the page box on our pages (owner: "missing an indicator for when a track is on the
   filter menu"); the track transpose and keyboard octave indicators on the MnM/MD-layout pages,
   "tiny and subtle", no overlap, as stock places them (handoff 0.58: "moved the signed octave
   indicator clear of SMP").
10. The overrun click: find and remove.
11. Effects: WDTH 100 % and TRIG ON whenever an effect is chosen.
12. Effects' pages as the MnM's (no TYPE; the MnM: CHORUS DEL DEP SPD MIX FB WID LP, FLANGER DEL DEP
    SPD MIX FB WID, PHASER CNTR DEP SPD MIX FB WID, RINGMOD WAVE EXT MIX, REVERB DEC DAMP GATE MIX
    HP LP), rebuilt from the MnM's DSP.
13. MnM instruments (and MACHINEDRUM, owner: yes, all three): pressing SYN again cycles to AMP, FILT
    and EFX pages as the MnM draws them, with the MnM's chain behind them (filter envelope
    especially). Plan from dn2mod-final-round-plan.md: the 24 controls take over the DN2's own
    AMP/FLTR/FX records on such a track.
14. Every source of overruns/lag; LFO stress (high rate/depth) on every new instrument/effect.
15. FX page 2 on the DN2's FX page: one OTT knob (3-band up/down compression), rest empty.
16. (05:40) DDRW: TIME must work, interpolating between the waves (MnM manual: TIME is the glide
    time when a waveform is changed; 0 instant). Handoff 0.59/0.60 made it per-voice and tempo-
    dependent, matching the MnM over 34,688 BPM/TIME pairs (its patch: Development/0.57-to-reviewed-
    0.61.patch, `_tempo_ddrw`, TIME reciprocal words at MnM X:0x144C49 read by P:0x147B9A).
17. (05:43) The handoff zip (/home/claude/work/in/handoff/x/...): implement its DT2 UI elements not
    yet in the firmware (preset pool, project sample rename, slice/TRIM, bank tabs, SRC miniature...).
18. Final: gate CLEARED, a video of every component, one zip: build, source, changelog since v0.63.

## Done

- Packer: upstream 09f3bc8's aplibopt + section.compress (depack-checked). USB: 2,008,991 of
  2,097,152 (88,161 free). DSP: 1,022,516 of 1,048,575 unpacked (26 KB). emu_depack_check PASS.

## Notes
- Reverse-engineering kit: /home/claude/work/mnmre (mnm_dis.cpp: `./mnm_dis A.rec EXT.rec -- START END`,
  hex P addresses; kernA.lst = kernel A P:0..B50, ext14.lst = P:144C00..148200, ext100.lst; mem.pkl
  = {(area 0 P/1 X/2 Y, addr): word}). Records: /home/claude/work/gold/fm/w/mnm-a.rec, mnm-ext.rec.
  Golden harness source: /home/claude/work/in/bench/dn2mk2-bench-main/tools/goldens/mnm/.
- MnM dispatch (x:$10016B init, x:$10018D trig, x:$1001AF render, + machine id): BBOX(7) 1474E9 /
  1474ED / 14752B; THRU(12) 14764B/-/14764C; REVERB(13) 14538E/1453DB/1453DC; CHORUS(15) 147661/
  14767A/14767B; DYNAMIX(16) 1477DE; RINGMOD(17) 14789E/1478C6/1478C7; PHASER(18) 145036/145044/
  145045; FLANGER(19) 144E81/144E99/144E9A. Params at y:(r6+4..r6+$B) = knob << 16; FX's 8th = INP
  (input gain, 64 = unity: INP^2 x 4). The post-render chain: kernel A P:$132 -> jmp P:$4A8 (1701
  words) with r6 = voice - $28, r7 = $100.
- monomodule Machines.h (reference): AMP defaults ATK0 HOLD0 DEC64 REL64 DIST64 VOL64 PAN64 PORT0;
  FILT BASE0 WDTH127 HPQ0 LPQ0 ATK0 DEC32 BOFS64 WOFS64; EFX EQF64 EQG64 SRR0 DTIM64 DSND64 DFB28
  DBAS0 DWID127 (to verify against the MnM's own default kit). BBOX: PTCH STRT - - RTRG RTIM - -
  (64,0,...). CHORUS DEL DEP SPD MIX FB WID LP INP (64,64,64,127,0,0,127,64); FLANGER/PHASER
  DEL|CNTR DEP SPD MIX FB WID - INP (64,64,64,127,45,0,127,64); RINGMOD WAVE EXT - MIX - - - INP;
  REVERB DEC DAMP GATE MIX HP LP - INP (64,2,127,32,0,127,0,64).
- ColdFire done (emulator-checked by probes, gate steps still to write): LPQ 256; MACHINE SEL opens
  on SYN (edit 0x4005A9FC bne->bra); start-up: every LED id 1..25, 42..53 at the 16 keys' mean
  level (id 54 aliases phys 1; emu_aniz_check updated, gate text updated); kit box shows the track
  transpose "+2" (stock getters 0x4003EFDE(view+104) -> 0x40050A1E, KB octave 0x40050564 - 5),
  "KB+1" over the box; page line ">FLT1/>FLT2" on effects; page_marker (stock's right-edge marker)
  on 2+ page sets; trig held + D turn opens the SAMP list (smp_lst_lock; closes on trig release);
  browser FUNC+YES preview plays on after release (stops on the next key).
- Pitfalls: stock functions return pointers in d0 but our gcc reads a0: declare them returning u32.
  quickboot (swapping section 3 under an old snapshot) can fault (stale return addresses): use
  /home/claude/work/tools/mkboot.sh (7 min) for every UI probe. Probe scripts: /home/claude/work/
  run/v0636/exp/ui1.py (types: track n has type 21-n; PLUS (6,5), MINUS (6,7), KEYBOARD (2,1)).

## 2026-11-21 afternoon (after "continue" + elektron-firmware-tool)
- elektron-firmware-tool unpacks the MnM OS's 5 sections; section 4 (1 MB "data") was new to us.
- BBOX decoded (mnmre/chain_notes.md): 24 ROM sounds, 12-bit packed, 63,049 words, note mod 24 picks the
  sound, every 24 notes x sqrt2 rate (notes 48..71 play at 46,011 Hz). Incompressible (aPLib 189,599 B):
  cannot go in the firmware (88 KB room). Plan: pool-backed BBOX + a WAV pack of the exact ROM sounds.
  Sounds extracted: /home/claude/work/bbox/rom_sounds.npy.
- CHORUS lifted to a model (/home/claude/work/mnmfx/chorus_ref.py): matches the MnM emulator at 107..125 dB
  SNR over 5 parameter sets incl. FB 127 / INP 127 (cmp_chorus.py). Needed integer-exact: the base delay's
  maci smoothing (old value's top word only: settles anywhere in [t, t+1)), the LFO (magic circle, words),
  the voices' 3-phase mix and R rotation (words), the depth word and its ramp.
- FLANGER and PHASER lifted (/home/claude/work/mnmfx/{flanger,phaser}_ref.py): bit-exact with the emulator
  (cmp_nosm.py, 7 parameter sets, 330+ dB) once the emulator's SM quirk is mirrored.
  FLANGER: 1 voice/channel, L/R LFOs at +-WID's angle (B s +- A c), base -(7.98 DEL + 3), depth (|base|-2) DEP,
  4096-word lines, feedback from the UNSWEPT base delay (linear, bipolar FB x 0.99), swept read = 4-point
  Lagrange at int+1+frac, wet 0.707 (dry + swept), LFO 16x chorus's rate (SPD^2 x $9566).
  PHASER: 6 first-order all-passes in series, alpha = lfo x DEP(1-|c|) + c (c = CNTR bipolar), feedback from
  stage 6 (bipolar, ramped), wet 0.707 (dry + chain), state as a sliding 7-word window.
- EMULATOR QUIRK: dsp56kEmu never applies SR.SM (arithmetic saturation, bit 20; limit_arithmeticSaturation is
  defined but unused). The MnM's FX LFOs set SM; at the LFO's peaks the chip saturates at 48 bits, the
  emulator doesn't. Models default to the chip (EMU_NO_SM=False); cmp_nosm.py sets it to compare.
- RINGMOD (P:$1478C7..): reads EXT (x:>$fe), divides/normalises (pitch tracking?), two jsr ($147AB7, $147AD4):
  not lifted yet. REVERB ($1453DC) next.
- REVERB lifted (/home/claude/work/mnmfx/reverb_ref.py): bit-exact with the emulator on 6 sets (cmp_rv.py),
  incl. GATE 0 (the gate's rise detector). Structure in the file's docstring: mono in -> 5 all-passes
  (47/67/101/149/223, gains -.96 .948 -.92 .888 -.84 x (0.7+0.05 DEC) x fade) -> 6 lines (2679 2463 1827 1637,
  modulated 2048/1024 by the sine >>21, linear) each through DAMP's one-pole -> DEC's 6-word rotation matrix;
  stereo = two 4-line sums; gate (follower 0.9995/0.0005, rise >= $a8 reopens, GATE^2/4 blocks, +0.01/sample
  up, x0.99 every other sample down); HP one-pole ((1-k)/2 form), LP one-pole; out = 4 (MIX wet + (1-MIX) INP^2 dry).
  Startup: 256 blocks with all-pass gains 0 and damping coefficients 0.
- PORT, CHORUS: research/mnmfx/port_chorus.py (float64, rate-scaled; at 44.1k vs chip model 41..57 dB on
  noise+tones, 56..72 with the chip's LFO words: the rest is 24-bit truncation in the taps); the DSL
  src/dnfw/mfx2/chorus.py (one MnM block a call, run mode = model): vs port 80..94 dB at first, drifting to
  41..79 dB over 400 blocks (float32 LFO phase), at 44.1k and 48k (research/mnmfx/dsl_chorus_test.py).
  Init a track's state: c = x1 = -1, s = 0, base = floor(-7.75 DEL r). COST: 5,137 steps an MnM block
  (~10.3k a DN2 block, ~1.5 % of a frame a track): TO OPTIMISE (hoist dn/pos/wp0/line loads out of the
  taps, sums in registers) before shipping.
- NEXT: FLANGER, PHASER, REVERB in the DSL the same way; the post-sum hook (L2 0x200EA000, a JUMP at
  sw 0x1C2557 replacing `I2 = 0x25b768;`, back to 0x1C255A); the track loop (types 6..10, state, line
  clearing, valve) adapted from dnfw.mfx.program; ColdFire pages.
- PORT, FLANGER: research/mnmfx/port_flanger.py (vs chip model 36..71 dB; FB's word is clamped to +-1
  before x0.99: g = 0.99 clamp((FB-64)/63)); DSL src/dnfw/mfx2/flanger.py (N 8192 + 3 guard words; writes
  the block first, then the swept reads): exact (1e-10) until the swept taps reach written content, then
  36..62 dB vs the float64 port: float32 LFO drift (c,s 5e-5 apart after 672 samples, x depth 466 samples).
  The chip's own LFO is 24-bit words, the same order of precision. 4,833 steps an MnM block. Init:
  c = x1 = -1, base = target (r=1: floor(-1021 DEL/128) - 3).
- PORT, PHASER: DSL src/dnfw/mfx2/phaser.py: vs the chip model at 44.1k 50..101 dB (5 sets), first try.
  At 48k the coefficient goes through a degree-9 warp polynomial (keeps each all-pass's 90-degree
  frequency in Hz; 1.4e-6 max error in float32). 4,130 steps an MnM block (5,058 with the warp).
- TODO (rate check, all effects): continuous-time test signals sampled at 44.1k (chip model) and 48k
  (DSL), compare spectra/envelopes: notch Hz (PHASER), delay ms (CHORUS/FLANGER), RT60 (REVERB).
- NEXT: REVERB DSL (research/mnmfx/reverb_ref.py; line lengths x r, all-pass lengths x r, the
  modulation's sine step per block x 1/r, follower/gate coefficients rescaled, damping k rescaled).
- PORT, REVERB: DSL src/dnfw/mfx2/reverb.py, two passes as the chip (diffusion, lines, wet -> C arr;
  the follower and gate decision over the block; then gain, HP, LP, out): vs the chip model at 44.1k
  98..119 dB on 4 sets incl. GATE 0, first run. 11,288 steps an MnM block: TO OPTIMISE.
  Init: each line's write pointer = Layout.l_wp[i] (read pointers 0). Tables: reverb.tables(word, rate).
- All four effects ported. NEXT: (1) cost: optimise the DSL (hoist loads, registers, fewer clamps);
  (2) the rate check; (3) the post-sum hook + track loop + clearing + valve; (4) ColdFire pages; (5) gate.
- RATE CHECK (research/mnmfx/ratecheck2.py, ratecheck3.py): CHORUS/FLANGER tap times in ms at 44.1k
  (chip model) vs 48k (port) agree within 0.04 ms; PHASER notches within ~3 % in Hz after replacing the
  90-degree warp (up to 19 % off at high CNTR) with WARP_48K, a least-squares phase-curve fit
  (research/mnmfx/warpfit2.py). REVERB at 48k: rms within ~15 % of the chip's on the 4 sets (lines x r);
  an RT60 check is still to do.
- STATE OF THE PORT (all in src/dnfw/mfx2): chorus.py, flanger.py, phaser.py, reverb.py, each
  `block(p, L)` = one MnM block (16 stereo samples) at I0 (L; R +32 words), state at I2; run twice a
  DN2 block. Costs an MnM block: CHORUS 5,137, FLANGER 4,833, PHASER 5,058, REVERB 11,288 steps.
- NEXT (in order): the post-sum hook + track loop (mfx2/program.py: entry at sw 0x1C2557, save regs,
  for t in 15..0: filter type 6..10 -> params from the track record (dnfw.mfx.program R_A.. offsets;
  convert to 0..127), state/lines per track (clear on start), two MnM blocks on TRACK_BUF + 256 t,
  restore, the stock `I2 = 0x25b768;`, JUMP back); then cost optimisation; then ColdFire pages.
- DECIDED (hook params): the track record's cells are floats 0..1 (FREQ/RESO value/32768: 127 = 0.992;
  H centre 0.5); MnM param = clamp(cell x 128, 0, 127). CHORUS A DEL B DEP C SPD D MIX E FB F WID G LP;
  FLANGER A DEL B DEP C SPD D MIX E FB F WID; PHASER A CNTR B DEP C SPD D MIX E FB F WID; REVERB A DEC
  B DAMP C GATE D MIX E HP F LP. TRIG = R_TRIG (0x200, page 2 H, the env's RESET): ON restarts the LFO
  (c = x1 = -1, s = 0) on the track's note (dnfw.perc.program TRIG_WORD >> 16, bit t); REVERB: choke TBD.
  The MnM FX trig functions are all rts (TRIG is ours). Records at 0x2554B8 + 0x234 t (PP.RECORDS);
  the frame's filter type: half-word FRAME + 180 + 2 t... read via PP.half (k146 = 146 t).
  Hook: save R0..R15, I0..I4, M6 (set 1), ASTAT; TRACK_BUF + 256 t: L 32 words, R 32 words.
- HOOK PLAN (memory): code in L2 at 0x200EA000 (sw 0xBF5000; free up to L2_NOCACHE 0x200FA000), assembled
  like the others in scripts/gen_waverider_sharc.py + a one_jump at SUM_POST_SITE 0x1C2557 (stock
  `I2 = 0x25b768;` re-done in our tail, then JUMP 0x1C255A); state 16 x 256 B at MFX_STATE_DM 0x2E3B00
  (L1, the old mfx's); scratch ~0x200 B in L1 at 0x2E2540 (GRAN's old code room: GRAN is not assembled
  any more -- verify nothing loads there); lines at MFX_BUF_DDR 0x81400000 + 0x20000 t (reverb needs
  ~54 KB at 48k, flanger 2 x 8195 words). Tables (LPK 128, reverb DAMP/DEC/LPK 896 words) in DDR.
  Runner: copy sharc_waverider_m5.run_mfx's pattern (hooks at our entry and at the return site, the
  model run on the DSP's memory, buffers compared bit for bit), TRACK_BUF instead of TRACK_BUFFERS.
  The old mfx loop leaves ping.asm (keep its filter-number zeroing for types 6..10, or rely on FMAP).
- WIP src/dnfw/mfx2/program.py: constants, Layout, save/restore, params() written; TODO: the track loop
  (frame type via PP.half, start/clear slices, TRIG -> LFO restart, two MnM blocks a DN2 block, dispatch
  by type), the tail (restore, `I2 = 0x25b768;`, JUMP RETURN), emit/run_frame. REVERB's _rw embeds the
  buffer address as a constant: make it runtime (a scratch word: the track's room) before the loop.
- mfx2/program.py: the track loop written (dispatch by type, params, TRIG -> LFO restart, clearing in
  4096-word slices one track a block, _init per effect, two MnM blocks via p.call subroutines, emit with
  save/M6=1/restore/stock instr/JUMP back, run_frame). Not yet run (model or runner).
- SIZE PROBLEM: the emitted program is 3,444 instructions = 20.7 KB (DSP section has ~26 KB free; the
  old mfx's ~5 KB comes back). Must shrink AND speed up: (a) one shared sine (a table lookup, not four
  inline Taylor series), (b) loops over taps/stages/lines instead of inline copies (chorus 6 taps,
  phaser 6 stages x 2, reverb 5 all-passes / 6 lines), (c) fewer constant reloads and clamps;
  (d) move DDR tables (~11.5 KB) out of the DSP image into the ColdFire link (task #21).
- mfx2 track loop model runs (a CHORUS on track 3: lines cleared in blocks 0-2 (8,200 words, 4096 a
  block), started in block 2, heard from block 3; 11,106 steps a DN2 block for that track, ~600 for the
  loop over the other 15). NEXT: wire into the build (gen_waverider_sharc: assemble mfx2.asm at
  0x200EA000, the JUMP at 0x1C2557; the tables' DDR load), a runner step (model vs emulator, bit for
  bit), then optimise size/cycles, then the ColdFire pages.
- INTEGRATION STEPS (from reading dsp.py / gen_waverider_sharc.py): (1) a generator writes
  tools/sharc/mfx2.asm from dnfw.mfx2.program.program(L) (jumps resolved by sharc_resolve_jumps);
  (2) gen_waverider_sharc: assemble("mfx2", MFX2_SW) + one_jump("JUMP MFX2_SW;", SITE) into the spec;
  (3) dsp.py: MFX2_L2_LOAD 0x200EA000, objects() += mfx2/mfx2_jump, l2_spans() += mfx2 with a TIGHT span
  (padding counts toward the 1,048,575-byte unpacked DSP section), check the stock bytes at 0x1C2557
  (`I2 = 0x25b768;`), write_span the JUMP; (4) ddr_spans() += the tables (LPK 128 + REVERB 1024 words).
- SIZE/CYCLE OPTIMISATION PLAN (do before integrating): loops instead of inline copies (CHORUS's 6 taps,
  PHASER's 6 stages x 2, FLANGER's 2 channels, REVERB's 5 all-passes / 6 lines / 6 writes), +-1.0 kept in
  registers through the sample loops (fewer fconst and clamps), one sine via a table. Target < 12 KB.
- SIZE: 3,444 -> 2,709 instructions (16.3 KB): cells read once, the state cleared in a loop, PHASER's
  stages, CHORUS's taps, REVERB's all-passes in loops (outputs unchanged, tests re-run:
  research/mnmfx/dsl_{chorus,phaser,reverb}_test.py, loop_test.py). REVERB state now: all-passes
  [ptr, w, off, len] at 16 + 4i, lines [r, w, a] at 40 + 3i. Next size steps: REVERB's line reads and
  writes in loops (consts in a scratch array), one shared sine. Budget: mfx2 ~15 KB + tables 4.6 KB
  vs 26 KB free (+ the old mfx's ~5 KB if RING MOD goes too, + ~11.5 KB if DDR tables move to the link).
- BUILT INTO THE DSP SECTION: mfx2.asm assembles (selas, VISA): 2,709 instructions = 11,418 bytes; L2 at
  0x200AA000 (sw 0xBD5000; 0x200EA000+ is the 64 KB clearance _check_l2 keeps below the non-cacheable
  window), span 0x3000; the JUMP at sw 0x1C2557 (stock bytes checked: `I2 = 0x25b768;`); tables 3,840 B
  at 0x81210000; state 0x2E2900 (L1), scratch 0x2E2600. Section 7: 1,037,824 B (10,751 B free).
  scripts/gen_mfx2_asm.py writes+resolves mfx2.asm; gen_waverider_sharc.py --mfx2 assembles it alone.
  NOT YET: the old mfx loop still processes types 6..10 pre-amp (must keep only RING MOD); the runner
  step (model vs assembled, bit for bit); the gate.
- The v0.632 loop (ping.asm) now keeps only RING MOD; for types 6, 7, 8, 10 it only writes the record's
  DSP filter number 0 (handed_on) and leaves the state idle. ping.asm 5,244 -> 2,722 B. Section 7:
  1,035,304 B (13,271 B free). The gate's `mfx` step and test_mfx.py still expect the old effects: to
  rewrite for mfx2 (a new runner step: TRACK_BUF compared with dnfw.mfx2.program.run_frame).
- RUNNER STEP `mfx2` (scripts/sharc_waverider_m5.py --steps mfx2 --blocks 24 --no-selmap --tag mfx2,
  ~3 min): the assembled mfx2 matches dnfw.mfx2.program bit for bit on the SHARC emulator -- every
  track's stereo buffer and every state word, every block (PASS x2). FAILS to investigate: only track 0
  has signal, and TRACK_BUF track 0 holds 0xffffffff (NaN) words BEFORE our code (30 of 64; L half ==
  R half; values ~ +-1.5..8 between) -- the stock sum (sw 0x1c2512..0x1c2557) in the emulator, not ours
  (pass-through tracks are bit-identical). Suspects: SIMD/PEy lanes in the stock sum, or inactive voices'
  blocks (uninitialised memory) x gain. Tracks 1-6 silent: check the plan (base_frame, triggers).
- RUNNER mfx2, cont.: the NaNs were the routing: frame 0xA5A + 2v (-> 0x257898, each VOICE's track
  slot; docs/link-research.md 7) was all zeros in the runner's frames, so every voice summed into slot 0
  incl. never-rendered voices' buffers (NaN garbage in the emulator). run_mfx2 now writes v -> v. Still:
  slots 2, 3, 6, 7 get NaN from voices that never render (their TRACK_BUFFERS[v] are garbage in the
  emulator); tracks 1, 4, 5 silent. TODO: zero all 16 voice buffers (pointers at 0x257ea8 / TRACK_BUFFERS)
  at our entry (after the model has read memory) so later blocks sum zeros; skip block 0 in the finite
  check; make sure each test track's note plays on the voice routed to it (or route by what the
  runner's frames allocate). The bit-for-bit PASSes hold throughout.
- RUNNER mfx2, cont. 2: zeroing via V.TRACK_BUFFERS (ENGINE + 0x137C8) pointers changed nothing: try
  the sum's own pointer table VOICE_BLOCK 0x257EA8 (docs/link-research.md 7: I4 = 0x257ea8) and check
  m2.poke really lands. Slots 3, 6, 7 grow by ~8 a block (24 -> 56 -> 88 over 4 blocks): find whether
  TRACK_BUF is zeroed each block for every slot (0x1c244d) or only accumulated.
- RUNNER mfx2, cont. 3: voice blocks are DDR 0x804ACF90 + 0x80 v (both pointer tables agree); routing
  0x257898 reads 0,1,2..15 (identity: works). Zeroing the voice blocks changes nothing, so slots 2, 3,
  6, 7's NaN/growing words come from elsewhere: read 0x1c244d's zeroing (0x1c24b5) -- does it clear
  every slot, or only some? -- and what else writes 0x259f68.. (sends? the A buffer 0x258f68?).
  Meanwhile the assembled code == model holds bit for bit, NaNs included.
- 2026-11-21 evening, WRAP-UP: found and fixed a real bug: the four effects' scratch maps put P0..P7 at
  different offsets, so params() (written once, CHORUS's map) fed FLANGER/PHASER/REVERB garbage
  (they ran with MIX ~0: no change). P0..P7 are now words 0..7 of every effect's scratch. The runner step
  `mfx2` was reworked (track 0 hosts CHORUS, FLANGER, PHASER, REVERB in turn, 8 blocks each; voices
  routed to their own slots; finiteness judged where the input is finite -- the emulator's idle voices
  feed some slots NaN) and PASSES on all five checks, bit for bit, 32 blocks (189 s).
  Unit tests re-run unchanged (PHASER 62..93 dB, FLANGER 55 dB vs the chip model).
- STOPPED HERE at the owner's "continue and wrap up". Open, in order: the gate's old `mfx` step and
  test_mfx.py still expect the v0.632 effects (rewrite or retire); cost (~11k steps a DN2 block a
  CHORUS track, ~22k REVERB); ColdFire pages/defaults (no TYPE, TRIG on, WDTH 127); RING MOD port;
  OTT; MnM AMP/FILT/EFX chain; BBOX (pool + WAV pack); stereo samples; DDRW TIME; handoff UI; overrun
  click and LFO stress; then the full gate, video, zip. No build is cleared to flash.
