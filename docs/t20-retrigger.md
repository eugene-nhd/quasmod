# T20 sample retriggers and routed effects

This development candidate targets the loss of effect processing at the second ONESHOT note in XM8F. The T19 timed emulator run left two effects dry at block 41, two at 42, one at 43 and one at 45. The overload limit still passed. Time and audio coverage are separate checks.

## Reader

At the internal 96 kHz tick rate, forward mono PCM16 can share one six-sample group across several phases. The fast path requires a running voice, phase zero, a positive step exactly equal to 1, 1/2, 1/4 or 1/8 and a complete read inside the current window. A rejected block does no preparatory writes. Playback near a boundary, reverse playback, arbitrary tuning, stereo and other formats retain the original tick and advance logic.

The accepted path copies the needed coefficient rows into temporary L1 storage, reuses the PCM words for each position, and generates exactly 64 ticks. It retains tap order, signed conversion, floor to 16 bits, decimation and the note fades. Each retrigger pass computes its own ticks. The half-open temporary range is 0x2e0200 through 0x2e03c0, after all 16 relatch records and before PING.

## Effects

Each track still receives a 32-sample feed on the following block. These 16 temporary feeds use the boot-zeroed L1 range from 0x2dd600 up to 0x2dde00. The former DDR tail remains reserved. Delay-line addresses, coefficients, interpolation and time controls are unchanged.

A track with a single owner has no other voice to sum after its carrier has been handled. It retains the FX mono clear. Multiple owners take the previous scan. For a silent input the guard already has the maximum output exponent in R2. When the guard clears a nonfinite or excessive block, the exponent is zero. The historical assembly test restores the old scan at this point.

The carrier, temporary storage, reader alignment and boundary checks are in `test/test_t20_retrigger.py`. The historical assembly test restores only the replaced reader and route helpers, reassembles the old code and checks the assembly and object digests before the earlier T18 and T19 comparisons. The current assembly and object files are independently pinned. The protected DTIM comparison remains mandatory.

## Gate

XM8F retains the frame ceiling and also requires zero playback omissions, zero dry effect decisions and zero timed-vs-untimed lane differences above the existing comparison threshold. The first cumulative counters are recorded separately. The first two frames remain outside the load statistic. Inspect the actual source, receiver and master levels before inferring audio quality from any timing result.

Independent SHARC steps can use up to eight requested workers, with a CPU and available-memory cap. A 3 GB reserve and 2.5 GB per slot bound the initial group. The runtime memory check, exclusive steps and original ordering of results remain in place. Without a worker request the gate stays serial. Run the full gate only on the owner's configured private bench. No reference file or per-build result is included here.
