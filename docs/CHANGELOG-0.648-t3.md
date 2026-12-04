# DN2mod 0.648-t3 (test build, not gated)

Changes since v0.648. **No sound, control or screen changes.** The DSP does less work for the same output, bit for bit.

## Performance

- The Machinedrum and Monomachine voices' output guard, the Monomachine voice ranking, and every loop in the PERC and sample programs do the same work with fewer instructions and fewer L2 accesses.
- The sample machines' decimator reads its four coefficients from fast on-chip memory, not from DDR on every sample.
- The DSP code is 1,056 bytes smaller, which makes room for the next speed-ups. The effects code, D-TIM's included, is unchanged.

Details, checks and deferred items: [dsp-speedups-v0649.md](dsp-speedups-v0649.md).
