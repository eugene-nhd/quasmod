# T23 sample selection on Digitone II OS 1.11

The sampler receives encoder D through the ordinary panel UART, timer, queue and UI dispatcher. On the stock OS a reversal arriving while the pending count is nonzero can be discarded in the UART driver. A test that waits to see each packet before sending the next masks that problem.

## Controller change

The controller checks for pending D on intermediate timer ticks while a sampler SRC page owns the control. It reuses the existing locked read, signed clamp, timestamp, queue record and queue send. This extra pass leaves the timer divider and all other channels alone. On normal ticks the existing ten-entry scan and counter reset still run. Encoder push, FUNC, a different track and screens that own their own controls retain the stock timing. The UI publishes the selected sampler track as a byte after the normal screen draw. The timer reads the published byte and never walks the UI view list.

The extra pass uses the stock panel function's saved registers. Its a3 contains a tail call to the original queue routine to distinguish the one-item pass from the regular pass. The original register restore handles both exits. The composer checks the expected OS 1.11 instructions at the entry, send, loop and exit. All changed branch sites carry their original byte checks.

Two changes of direction inside one panel tick can still encounter the original rejection rule. The first delivered turn opens the drawer at the current value. T8's four-count travel, reversal handling, idle threshold and lock writes remain as before. Sample Bank A keeps OFF, 123 ordinary slots and four recorder slots. No sample data or disk structures are migrated.

## Display work

The highlight routine clips once, then inverts one or two vertical words per covered column. Row 53 is the last drawable row. The sixth visible sample calls this routine with negative Y, which clips to zero. An earlier direct comparison against the T22 pixel loop used 60 region cases and 18 drawer calls. Every canvas matched. Fewer redraw instructions alone left the input discrepancy reproducible, so the panel change is tested separately.

## Regression coverage

The plock-detents step retains the existing FX, MnM, FM and filter cases. It adds track 2, step 5 and sample 4 on each of the six sampler types. The test drives 20 signed groups at fixed intervals through the panel in each mode. It requires the same packets in order, the entire expected trajectory in slot 43, an unchanged track during held edits and a stable result after settling and release. The earlier live recording and lock codec test remains separate.

With controller parallelism enabled and at least two eligible workers, the two +Drive runs can overlap within their allocated slots. The tests retain distinct logs and process traces. A full-width job still holds all slots. The gate keeps the original output order and rejects failed children and unexpected memory accesses.

Each detent run unregisters its queue probe and joins its watchdog on exit, including when the emulator raises an error. A monitor for a completed guest used to retain its memory and report an idle block during later cases. The warning interval for an active guest remains ten minutes.

No SHARC, shared delay, effects reserve, updater, bootloader or Overbridge change is part of T23. Simulation timings cannot be converted to physical knob latency without instrument measurements.
