# DN2mod 0.648-t29

Private OS 1.11 candidate based on the T28 source that passed on the owner's bench.
**UNVALIDATED / PRE-GATE — DO NOT FLASH.** Full gate and physical measurements pending.

## Editing slices

Open EDIT SLICE POINTS on a SLICE track with TRIG MODE set to SLICES. Press a trig
key. A solid line over the waveform marks the current playback position. Dark pixels
on either side keep the line visible on loud passages. The display follows the newest
voice on the editor's track, maps the DSP position to the visible part of the sample
and hides it while outside that view. An idle or stale position draws nothing.
The display refreshes on the existing editor redraw tick.

Two keys that sound the same pitch can now select different slices in the editor.
Selection follows the accepted live SLCE lock. The note assignment, sequencer
and live-recording hooks are unchanged. FUNC + YES keeps its separate timed preview
while held. Changing an endpoint still takes the normal edit gesture.

## Loading from +Drive

* A project entry can appear before its frames reach the DSP. A requested browser
  preview for that item now uses the original +Drive source while the copy is pending.
  A long frame transfer can yield at a verified boundary and resume from that offset.
  An unpublished destination is reserved against preview allocation.
* The audition starts after 64 KiB of verified mono output, or the whole item if
  shorter. The old threshold was 128 KiB. Stereo still uses the existing downmix.
  The ten-second preview cap is unchanged.
* For audio larger than 960,000 bytes the editor can open after one successful
  16 KiB read. The background scan finishes the detailed picture. An available
  outline covers the initial view. A transient-based grid still waits for all
  the onset data. A completed long scan is reused only for a matching descriptor,
  with invalidation on writes and project changes.
* The scan combines frames only within a common waveform column, channel bin,
  energy window and overview group. Mono and stereo extrema and onset energy
  are checked against a scalar reference.

## Link and protected behavior

The existing checked TDM path carries 124 payload words per full ColdFire-to-SHARC
packet. T29 reduces work in the full-packet loop and spreads the slot sum over
the transfer. The slot sum advances only on a matching DSP reply. The fallback
for commands, routing, blank and short packets is retained. Both DSP checksums
and retransmission remain mandatory. See [the DN2 measurements](link-research.md).

No bus, clock, pin or DSP protocol change. No change to DSP section 7, DTIM,
Bank A, slot identities, parameter locks, boot or updater sections. A 40-second
48 kHz take is 3,840,000 bytes mono or 7,680,000 bytes stereo. The existing link
has a theoretical ceiling of 744,000 payload bytes per second at 1,500 periods
per second. The ideal full-copy floors are 5.16 and 10.32 seconds before storage,
status, verification or contention. A preview and an editable waveform can be
available earlier. These figures are calculations. Actual latency needs hardware.

## Gate

The WSL launcher's parallel mode shares a CPU and memory budget across independent
processes, including the children of wide tests. The three stereo runs keep separate
outputs and meet at their original comparator. Each emulator calibration has an
isolated directory. The opening routing tests count once when they pass in the
same invocation. Unit-only runs keep all their tests. The full launch uses a new
clone, fresh results and the original first-failure and clearance checks.

The editor test examines bitmap pixels and negative controls. The library test
checks an interrupted long transfer, replacement audition and byte identity after
resume. Position tests compare the firmware's integer conversion against an
independent 64-bit reference on CUDA when available, with a CPU implementation
for machines without CUDA. Instruction-accurate emulators still run on CPU.

## On the unit after clearance

Compare the same 40-second recording against T28 from a cold project and again
on reopen. Time +Drive selection to first sound, load to first editable endpoint
and load to fully playable audio separately. Check mono and stereo, rapid preview
replacement, transient and manual grids, deep zoom, PAGE changes, repeated notes,
simultaneous manual and sequencer trigs, held locks, transport and a busy FX chain.
Verify the cursor against the audible endpoint. Reopen the saved slice table and
check Bank A assignments. T28's hardware result does not establish T29's result.
