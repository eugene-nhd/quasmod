# 0.648-t19 routing, browser and timing

This is a development candidate for OS 1.11. The release decision is separate from this source change.

## Placed FX notes

A receiver with no FX trig continues to take incoming audio immediately. The receiving FX track's own note lets the stock amp shape the feed into the effect. Attack, sustain and the end of release survive later blocks. The source's notes do not reopen that envelope. Unrouting, changing effect type and hard stop discard the old assignment. A reverb tail already in the effect can still ring. The stock envelope sits before the wet processor.

The ping code reads the current note before the routing pass runs. The per-track mask in the existing reverb scratch word persists across voice movement. Only routed FX receivers can latch. Previous FLTR selections use 16 additional scratch words after the existing measurements. The effect lookup checks the contiguous range with RINGMOD excluded, with an assertion against the actual machine list when generating code.

The original T18 FX control functions under `test/data/t19/` are test fixtures. Restoring them for the historical assembly comparison keeps the pre-existing checks on the delay code. The delay algorithm, sample changes, feedback and pitch response have no tuning changes.

## Frame estimates

VO-6 can exceed 95,900 cycles at maximum controls. The starting and changed-control estimate is now 144,000. The settled calculation still uses the two preceding renders. The 1.5 times previous-cost guard and FX reserve remain in force.

FM+DYN keeps its 53,400 start allowance on a cold slot, a changed or pending machine, an inactive slot, or a mismatched type. The running estimate may use 30,000 when the exact slot is active and both machine identifiers agree with FM+DYN. The higher of that allowance and 1.5 times the last cost still wins. The timed group B sweep now requires zero omissions and checks both machines for underestimates. The comparison to T17 keeps the old 60,000 VO-6 baseline.

## Sample browsing and locks

The file browser caches the folder row index by directory and library revision. Repeated row requests avoid another walk through 128 folders. Changing parent or revision rebuilds the index. Unmarked selection needs no search for marks. Encoder gearing and immediate reversal keep the T8 behavior. Bank A still has OFF followed by samples 1 through 127. Storage layout, locks and bank selection are unchanged.

The compiled browser test uses a 16,384-position sparse library and compares each row with an independent enumeration. The sample lock test walks every legal value. The ColdFire live-lock and picker checks in the gate remain required. The 128 slot-checksum records at 0x46d2c000 are inside the mirror. A regression checks the compiled start, stride and end of that boot loop.

## Verification

The protected delay comparison can use the existing PyPy SHARC environment. It starts the longest independent cases first, with a bounded `DNFW_DTIM_JOBS` and the existing CPython fallback. The reference and acceptance comparisons are unchanged. A partial result cannot clear a build. Keep the original GND, SWAVE, EQ and SRR reference hashes and the full handoff requirements intact.
