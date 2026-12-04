# DN2mod 0.648-t3 (test build, not gated)

Changes since v0.648. **No sound, control or screen changes.** The DSP does less work for the same output. Everything is bit for bit except a sample voice's tail after 43 ms under -96 dB.

## Performance

- The Machinedrum and Monomachine voices' output guard, the Monomachine voice ranking, and every loop in the PERC and sample programs do the same work with fewer instructions and fewer L2 accesses.
- The sample machines' decimator reads its four coefficients from fast on-chip memory, not from DDR on every sample.
- Looping samples, STRETCH voices and long one-shots stop using DSP time once their AMP has closed (43 ms under -96 dB), as the Machinedrum and Monomachine voices already did. A busy pattern with released sample notes leaves more time for the voices you hear.
- The DSP code is 816 bytes smaller than v0.648's, which leaves room for the next speed-ups. The effects code, D-TIM's included, is unchanged.

Details, checks and deferred items: [dsp-speedups-v0649.md](dsp-speedups-v0649.md).
