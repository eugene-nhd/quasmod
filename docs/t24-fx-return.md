# T24 • Routed FX audio at high gain

A receiver accepts its previous block's mono feed only when all 32 samples have a magnitude below 64 in voice units. This check prevents a bad block from entering the stock chain. The sender compensates for track volume and fixed gains. In a boosted chain this compensation can legitimately make one or more samples exceed the receiver's range. Discarding the whole block caused a dropout even with available processing time.

## What changes

After the last contribution to a queued FX carrier, the program finds the largest unsigned magnitude using the float words. If the peak is below 64 it leaves all samples alone. For a peak from 64 up to, but excluding, 524288, it multiplies every sample by the same factor, approximately `(64 - 2**-14) / peak`. Three single-precision reciprocal refinements use the existing seed. The small margin covers rounding. Taking the peak after summation preserves cancellation between senders.

The upper bound exceeds the theoretical maximum from all 16 source lanes with the lowest compensated volume. Such a word, a non-finite input or an invalid block goes to the original receiver check unchanged. Ordinary voice destinations keep the original path. Injection, receiver envelope control, effects algorithms, delay timing and the scheduler's reserve are unchanged. This change does not write to sample memory.

There is one additional 32-word scan per queued FX destination and a second pass only for an over-range signal. An over-range block now plays at a reduced gain instead of disappearing. Gain can change at a block boundary. Repeated high boost can still saturate the effects themselves.

## Measurements

The independent native caller used an ONESHOT source, eight serial delays and four FM Tone tracks. All 48-block comparisons used identical global settings and a fresh native initialization per image. The final block leaves eight new sends queued. Only transfers whose next receiver block actually ran enter the total.

| EQG and INP on each delay | Previous received | T24 received | T24 blocks rescaled, including pending | T24 peak load |
|---|---:|---:|---:|---:|
| 63 and 64 | 368 | 368 | 0 | 89.3% |
| 71 and 72 | 364 | 368 | 4 | 89.7% |
| 127 and 127 | 254 | 368 | 273 | 89.9% |

Neutral audio, submitted data and master output matched the previous build exactly. The moderate case previously lost four transfers to track 12. At maximum boost the previous return stayed silent and T24 produced a signal on blocks 10–47. About 78% of terminal samples in that extreme passage were at the effect's output limit. The timed and still-clock master outputs matched bit for bit. The 64 output-lane words that differed were positive and negative zero. No active playback overruns occurred in these passages. Measurements are specific to the modeled workload.

## Regression checks

- `test_t24_fx_sum.py` covers signs, cancellation, destination masks, non-finite data and proportional gain.
- `emu_fx_load.py --check` now verifies every XM8F transfer in both timing modes. It reads counters after accounting for simulated cycles. The 96-block case expects 752 transfers per mode. This timing fixture alone does not prove that the final return is audible.
- The gate's existing `t8-reverb-amp` step also runs `emu_t24_fx_return.py` with that step's validated global frame and fresh native snapshot. The check requires 112 accepted transfers in 16 blocks, silence through block 9, then activity on both channels and both polarities. The launcher rechecks the 1,024 raw words, counts and image identities.
- Neither these checks nor a short local comparison establish maximum polyphony, measured hardware latency or release clearance.
