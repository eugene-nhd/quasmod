# DN2mod 0.648-t4 (test build, not gated)

Everything in [0.648-t3](CHANGELOG-0.648-t3.md), plus these changes.

## Controls

- **FUNC + DTIM is coarser.** It moves one note division for every 16 detents of the knob (the first after 8), not one division a detent. 1/256 to 1/2 now takes about 104 detents, close to the knob's own 127. A second setter write for the same knob event no longer jumps a second division. This follows the owner's v0.642 rule for every FUNC control ("snap in relation to the length of the encoder"). Plain DTIM turns still move one ROM row a detent.

## Performance

- **The Monomachine delay (MnM Dly, Flt+Dly, Flt+Dly v2) does less work for the same output, sample for sample.**
  - Its wraps are conditional instructions, not branches.
  - Its lanes are walked by an index register.
  - It drops three constant loads a sample.
  - It computes the knobs' coefficients once a call instead of once a half.
- **The slide is untouched.** The glide (at most 4 samples a 16-sample block), the fixed 0.75× / 1.25× read while sliding, the rate smoothing in long mode and the read anchor are exactly as before.

Details: [dsp-speedups-v0649.md](dsp-speedups-v0649.md).
