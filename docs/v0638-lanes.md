# v0.638: the effects on each voice's stereo lanes

## What went wrong in v0.636..v0.637d

From v0.636 the effects (CHORUS, FLANGER, PHASER, REVERB, then MNM FILT and MNM DLY) ran on
`TRACK_BUF` (0x259F68, L 32 | R 32 per track), hooked at sw 0x1C2557. The owner's unit showed the
following:

- the effects played dry on the analog outputs (v0.637a..c);
- with Overbridge's USB connected there was no sound at all, and the sound came back once the USB was
  unplugged;
- "it sounds like a sample rate mismatch".

The DSP's DSP load rose by 7 % with two effects on, so the code ran.

`TRACK_BUF` is not on the way to the outputs. The per-block function (sw 0x1c2712) runs in this order:

1. `CALL 0x1c8ef1`, the voices. They render and run their per-voice chain (filter, amp). The last loop
   (sw 0x1c9ae7) scatters each voice's mono block, with its pan and level gains (ramped), into that
   voice's two **lanes**. The lanes are 32 floats each, at the addresses in the table at 0x258EE8:
   `0x257EE8 + 128 k`, so voice v's L lane is at `0x257EE8 + 256 v` and its R lane at `+ 128`.
2. `CALL 0x1c1738`, the mixer. It reads the lanes into the main bus and the sends.
3. `CALL 0x1c1f1e`. It runs the stock effects and writes the main mix (0x268438, which the driver
   converts for the codec, sw 0x1c9d3f). It also sums the lanes per track into 0x258F68.
4. `CALL 0x1c244d`. It sums the voices' mono blocks into `TRACK_BUF` (×11.6266, per track), the buffer
   Overbridge's per-track streams and the sends' next block are taken from. The old hook was in here.
5. The meters and the limiter.

So the old effects were never heard on the outputs, and they rewrote a buffer Overbridge was sending.

## Why the emulator never showed it

The digikit emulator scales M4 in the scatter's `I0 = modify(I1, M4)`. The unit does not: the lane
table holds byte addresses. As a result the emulator wrote the lanes four times too high, the lanes and
the main mix stayed silent there, and no check ever compared them. The runner now unscales M4 at the
scatter's four M4 loads (`sharc_waverider_m5.lane_fix_hooks`). With that fix the lanes carry the
voices, and a tone written into a voice's lane changes the main mix in that block.

## v0.638

The hook is now at sw **0x1C304F** (stock `R4 = PASS R1, R8 = DM(-31, I6);`). This is in the per-block
function, between the voices' call and the mixer's call: every lane is written and nothing has read
them yet. Nothing branches to 0x1C304D..0x1C3054. The assembler reproduces the stock instruction byte
for byte, and the build refuses a stock that differs.

`dnfw.mfx2.program` is the same loop as before, with these differences:

- **Per voice, on its lanes, in stereo.** An effect runs on voice v's two lanes. The frame's filter type
  (180 + 2 v), the record, the TRIG bit and the state are all per voice. This matches the v0.632 filter
  slot, which the unit had shown works. WID and ping-pong are stereo.
- **The lanes' scale.** At the track's stock level and centre pan, a voice's ±1 reaches its lanes ×0.1096
  (the scatter's gains, read in the runner). The effects work in the Monomachine's own units through
  `LANE_LEVEL`. `test_the_lane_scale_changes_nothing_but_the_scale` holds the result to the old scale's
  within 1e-4.
- **Register discipline as in v0.637d.** The code saves and restores every register it touches, puts
  ASTAT and MODE1 on the status stack, clears only PEYEN, and sets L0..L4 to 0. This site is inside
  compiled code, between two calls.
- **MNM F+D (type 13).** It runs the Monomachine filter and then its delay on the same voice, per
  16-sample half:
  - Page 1 is MNM FILT's.
  - Page 2: DTIM is on the envelope's delay (frame word 308 + 146 v, 0..127). DFB is on key tracking
    (326, 0..100; 64 holds the echoes). PING is on BW.RT (324): OFF sends the voice in with its stereo
    image kept, ON ping-pongs. The send is always whole; DBAS is 0 and DWID 127.
  - Its delay knobs are its own C words (D0..D4). `dly_prepare` reads its five knobs through I4, so one
    copy of the code serves MNM DLY and MNM F+D.

## What the unit still has to tell us

- Overbridge's **per-track** streams: which of the two per-track sums (lanes → 0x258F68, or voice
  blocks → `TRACK_BUF`) they carry is not known. If it is `TRACK_BUF`, the per-track streams are dry
  and the main streams and outputs carry the effects.
- The effects run per voice. A track that plays on several voices (VOICES above 1) runs one effect a
  voice: a chorus or a delay on each note, and the cost scales with the voices. New Monomachine
  instruments start at VOICES 1 (v0.637).
- The cost on the unit (the model counts instructions): about 10,000 an effect voice and DN2 block for
  CHORUS, 24,000 for REVERB, 14,000 for MNM F+D. The deadline (3/16 of a frame for all the effects
  together) leaves a voice dry rather than let a block overrun.

## v0.639: ping-pong from a centred voice

The ported delay swapped left and right into its loop for ping-pong. From a centred voice, both lanes
are the same, so the echoes came out mono. Ping-pong now feeds the voice's (L + R) / 2 into the left
loop alone and crosses the echoes in the feedback: left, right, left, whatever the voice's pan
(`dnfw.mfx2.mnmchain.dly_block`, `test_ping_pong_bounces_a_centred_voice`, and the runner's centred
burst).
