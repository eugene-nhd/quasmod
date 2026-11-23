# MnM kernel A post-render chain (P:$4A8..$B4C) -- RE notes (v0.636 work)

Tools: ../mnmre/mnm_dis (disassembler), h/mnm_chain (harness: render + chain, voice 0; outputs the
render's 16 (y:$100+2k) and x/y:$140..$29F after the chain). Chain listing: chain.lst.
Block words: y:(r6 + w), r6 = chain base = R6 - 40 = $500 for voice 0 (R6 = $528). Per-voice state
area: r7 = r6 + $DC = $5DC (x: and y: both used, negative offsets).
Word map (monomodule HostModel): AMP 0-7 ATK HOLD DEC REL DIST VOL PAN PORT; FILT 8-15 BASE WDTH HPQ
LPQ ATK DEC BOFS WOFS; EFX 16-23 EQF EQG SRR DTIM DSND DFB DBAS DWID; 24-28 kit extras; 30 pitchmod
($400000 rest); 31 level; 32 FiltTrig (1 on note on); 35 tick recip ($800000/tick); 36 machine;
37 routing (bit 11 LP keytrack?, bit 9 HP keytrack?); 38 tune; 40 note (0x81 on, 0x02 off); 41 pitch
word ((note<<11)/12); 42 tick (24 x BPM, 2880 = 120 BPM); 44-51 SYN knobs. Page words = knob << 16,
slewed by the host (3w + target) >> 2 every 8th frame (3 blocks a frame).

Output: x:$260..$27F (x:$2C3 = $260): 16 frames, interleaved (2 words a frame; L/R or dry/x?).

## A. $4A8-$4F4: voice 0 only (y:$124 == 0): a global envelope on y:$4FF from words 24..27 and a
command in word 33 (state x:(r6+0)); the host never sends word 33, so the state stays 0 -> y:$4FF =
$7FFFFF. Model: 1.0 (ignore).

## B. $4F5-$536: copies the render's output (y:$100.., even and odd words) to x:$98.. and x:$D8..
(17 pairs). Filter envelope (AD), state y:(r7-1), level x:(r7-1), counter x:(r7-2):
- FiltTrig (word 32) == 1: state 0, level 0, word 32 cleared.
- state 0 attack: level += y:$141800[FILT ATK (word 12) >> 16]; on overflow (extension set) state 1,
  counter 1.
- state 1 hold: counter vs 0 (a vestigial hold: lasts one block) -> state 2.
- state 2 decay: level -= y:$141A00[round((FILT DEC (word 13) + $7FFF) >> 16)], clamped at 0.

## C. $537-$56C: the filter's two cutoffs, as indices (16 a semitone?), 0..$700:
- hp = BASE*16 - 128 + env * sq(BOFS) * $700, sq(v) = signed square of (v - 64)/128 x 4 (asl #2);
  clamped to $700; + note x 8 if routing bit 11 (key track); -> x:(r7-3)
- lp = hp + WDTH*16 + env * sq(WOFS) * $700 (key track undone if routing bit 9 clear), >= 0 -> y:(r7-2)
## D. $56D-$5BC: EQ: EQF (word 16) smoothed into y:(r7-3); index EQF*$4AF -> x:$143F95[..], EQG
(word 17) -> x:$144446[EQG]; 24-step division; coefficients from x:$141CA7, $1444C6, $144546 into
y:$4..; jsr $340 (a biquad over 16 samples) on x:$96/$93 (and on $D6/$D3 if x:(r6+$F) bit 0 clear).
## E. $5BD-$5FE: a fixed 2-tap filter (x0 = $F528BD, x1 = $4A4DF0) on y:$91.. and y:$D1..
## F. $5FF-$6C1: the resonant filter: index y:(r7-6) (clamped $5BF.. $63F), LPQ (word 11), tables
$141A98 (pairs, interpolated by macsu on the fraction), $142158, $142F06, clamp $7FFFA4; DIST (word 4)
x 2 -> x:$143C06[DIST*2*$100>>..] as a gain; 24-step divisions; coefficients ramped over the block
(do #8, step $10); jsr $350 (2-pole, double precision: asr/asl #4) on x:$74 (and $B4 if bit 0 clear).
Subroutines: $340 biquad; $350 resonant 2-pole (dp); $365 2-pole (asl #7); $37C 1-pole pairs;
$38A 2-tap pairs; $397 fractional delay read (8 x 2 samples, macr).

## Structure (read 2026-11-21, first pass)
1. ($4F5) filter env AD (ATK w12 via y:$141800; hold 1 block; DEC w13 via y:$141A00) -> HP index
   x:(r7-3) = BASE*16-128 + env*sq(BOFS)*$700 (+ keytrack); LP index y:(r7-2) = + WDTH*16 + env*sq(WOFS)*$700
2. ($56D) EQ: peaking biquad (EQF w16 smoothed in y:(r7-3), x:$143F95[EQF*$4AF], gain x:$144446[EQG w17],
   x:$141CA7, $1444C6, $144546), jsr $340 on channel A ($96/$93) and B ($D6/$D3) unless x:(r6+$F) bit 0
3. ($5BD) 2x interpolator (polyphase taps $F528BD, $4A4DF0) -> the filters run at 2x (32 samples)
4. ($5FF) LP: index y:(r7-6) [the LP index], LPQ w11, tables $141A98 (interp), $142158, $142F06
   (clamp $7FFFA4); 24-step divisions; coefficients ramped over the block (+1/16 a pair); jsr $350
   (2-pole, double precision) on x:$74 (and $B4)
   ($6CD) HP: index x:(r7-$D) [the HP index], HPQ w10 (resonance curve $FFD99A vs LP's $FFA666), jsr $365
5. ($79F) DIST w4: pre-gain from (DIST-64)*2 (>= 0) via x:$1447C6 and a square curve (x $7DECCD +
   $21333), x256 (asl #8), saturation mode (SR bit 11 set) = hard clip, x $80 back; 34 samples (2x)
6. ($7D2) y:(r7-$14) (cmp $6A3) -> x:$143546 gain ramp; 1-pole pair loop ($7EF); jsr $37C; 6-tap FIR
   decimator ($F75277, $EEB88, $39C201 symmetric) -> 1x; x:(r7-$1A) -> x:$1435C6 crossfade, jsr $38A x2
7. ($88E) AMP env: note word 40 (1 on -> state 0; >=2 off -> state 3; 3 -> 4); state x:(r7-$22),
   level y:(r7-$23), counter y:(r7-$22): 0 attack += y:$141800[ATK w0] (overflow -> 1); 1 hold:
   counter > (HOLD w1 (0 if < $10000) x TickRecip w35 x $791FD0 x 2) -> 2; 2 decay level *=
   y:$141880[DEC w2] (to zero, no sustain); 3 release *= y:$141880[REL w3]; 4 *= y:$141880[$20]
8. ($8D8) PAN w6 x $408E05 -> pan tables x:$14A000/$14A801 (L/R), VOL w5 squared x env -> L/R gains,
   ramped over the block (step 8 in 16)
9. ($8FA) SRR w18 x $80 -> y:$1448C6/$144946[SRR]; phase indices; jsr $397 (interpolating read)
10. ($97B) per-voice post hook x:(r6-$1C) (0 here). ($982) delay: r7 = r6 + $15C; DTIM w19 (+$8000
   >> 16) -> x:$144BC9/$144C49; tempo: TickRecip w35 x $791FD0 << 5, Tick w42 x $21D10; smoothed
   x/y:(r7-$8E) toward the target (step 4..$30?); then DSND w20, DFB w21, DBAS w22, DWID w23 (to read)
11. Output x:$260.. interleaved stereo (16 frames)

## BBOX (id 7) decoded 2026-11-21
- 24 sounds, 12-bit, two per word (high 12 = even sample), y/p:$103E7B..$1134C4 (63,049 words);
  start table y:$147632[25]. Extracted: /home/claude/work/bbox/rom_sounds.npy (float, /2048).
- Sound = semitone(note) mod 24; group g = note div 24 sets the rate: increment (per 4x step,
  176.4 kHz) 0x216303/2^24 at g=0, x sqrt2 per group (g=2, notes 48..71: 46,011 Hz playback at PTCH 64).
- Render: 64 linearly interpolated steps per block (4x), gain 1 until end (y:(r6+$15)) then 0;
  a 4th-order IIR decimator (coeffs inline at P:1475D5), mono out written to both L and R.
- RTRG/RTIM: retrigger count (r6+$19) and interval (y:(r6+$9)*6 + $c00 counting down in (r6+$1a)).
- Harness note word = (note<<11)/12 (monomodule pitchWord); decimal in the spec.
- Data is incompressible (aPLib 189,599 > 189,147): cannot go in the firmware (88 KB room). Plan: pool-backed.

## v0.637 notes (2026-11-23): the owner narrowed the port

Owner, 2026-11-23 16:18: 1x is fine (no 2x oversampling); no separate amp envelope or bit crush; keep the
**filter** (HP + LP with its envelope, BOFS/WOFS, HPQ/LPQ) and the **delay** (DTIM DSND DFB DBAS DWID) as
close as possible; the chorus is done (mfx2). Plan: a FLTR-slot machine ("MNM FILT": page 1 BASE WDTH
HPQ LPQ / ATK DEC BOFS WOFS, page 2 the delay), post-sum per track like mfx2 (the MnM is monophonic a
track, so a per-track envelope on the track's notes is the MnM's), its cutoffs kept in Hz at 48 kHz 1x by
shifting the cutoff index (the tables are by index), the coupled 2-pole ($350) and HP ($365) per sample.

Tables (P/unified memory, mem.pkl area 0, signed 24-bit / 2^23), by the cutoff index i (0..$63F):
- x:$141A98 + i and x:$142158 + i: a sine/cosine pair (s^2 + c^2 = 1): s ~ 1, c ~ 2.6e-4 at i = 0; c doubles
  every $80 (c ~ 2^(i/128)); s = 0.076, c = 0.997 at $63F. Interpolated on the index's fraction (macsu).
- x:$142F06 + i: the resonance/damping curve, 0.99976 at 0 falling to 0.257 at $63F; clamped to $7FFFA4.
- y:$141800 + (ATK >> 16): the filter envelope's attack increments; y:$141A00 + round((DEC + $7FFF) >> 16):
  its decay decrements (B above).
The harness's chain output (x:$260.. after mnm_chain) does NOT follow the input of a THRU machine in this
harness (kit level words 24..31 and routing 37 not set): fix the harness before using it as the filter's
oracle (dump the filter's own buffers x:$74/$B4 after jsr $350 instead).
