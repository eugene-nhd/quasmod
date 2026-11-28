# OPEN: what is open, and the next step for each

Newest knowledge as of v0.646 (2026-11-28). When an item closes, move it to **Closed** with the version that closed
it and how that was checked. Labels are never reused.

## Needs the unit

| label | what | known so far | next step |
|---|---|---|---|
| O-01 | **Dropouts at heavy load.** With eight FM tracks plus a sample routed through MnM effects, the DSP's voice guard still cuts the sample at its note's start. | The guard's limit is pessimistic: stock's work after our voices (TAIL) is held at its peak, an eighth of the frame is kept spare, and the limit's floor is a quarter of the frame. In the harness, with the limit at 0.6 of the frame, nothing was left out and nothing overran. MnM Reverb is the costliest of ours (0.060 of a frame). v0.646 made a sample voice's own check fair (30,000 cycles, not 60,000). | Measure where the frame time goes on the unit (the split timer, `docs/sharc-load.md`) to see how much of the margin is real; then the limit can be loosened. Making MnM Reverb cheaper also gives room. |
| O-02 | **The bitcrush-like artifact** (a sample, into MnM Filter, into Reverb), reported by the owner. | Never reproduced in the emulator. Sample memory is ruled out (v0.644: nothing of ours overlaps the pool, and the build refuses a change that would). The likeliest cause is the guard leaving a voice out (O-01). | On the unit with v0.646: does it still happen, and does DSP OVERLOAD show when it does? |
| O-03 | **Elektron Transfer does not see the unit** (owner, 2026-11-27 23:11). | Troubleshooting given: USB CONFIG set to USB MIDI, power order, ports, adapters and hubs, other MIDI gear, Transfer 1.9.5 or later. | The owner's answers to that list. |
| O-04 | **"The level/data knob on an FX track does nothing"** (owner, v0.644). | Not found in the code: LEVEL reaches the FX machine's voice as any track's. | Which track, routed or not, and what plays into it. |
| O-05 | **v0.646 has not been tried on a unit.** | Cleared in the emulators (B-17). | The regression check and four tests in `1-build/README.md` of the release folder. |

## Unfinished work

| label | what | known so far | next step |
|---|---|---|---|
| O-06 | **This line is not published.** v0.637 to v0.646 have no `FIRMWARE.md` rows, no `builds` branch entries, no patcher bundles and no Discord posts (D-20). | The sessions that made them had no GitHub access. Their changelog is `docs/CHANGELOG-v0.63-to-v0.637.md`; the builds are on the owner's Mac (BUILDS.md). | A session with GitHub access, once O-08 settles the public number. |
| O-07 | **The gate's `machines` step takes 99 minutes**, the whole length of a full run on 10 cores. | The bench's summary asks for it to be split (G-35). | Split its sweep across more processes, as `unit` is. |
| O-08 | **Two lines share v0.63.** The published line (v0.64 HOLD, v0.65 BANKS, v0.66 NXT, v0.67 MIDIARP) and this one (v0.631 to v0.646). Their numbers read alike (v0.64 against v0.640 to v0.646). | Only the published line's packer came into this one (v0.636). | The owner's call: bring the published features in, publish this line under a new number, or both. |
| O-09 | **Monomachine Dynamix** (its compressor) is not ported. | The other Monomachine effects are (F-10, F-11). | When the owner wants it. `docs/mfx.md`. |
| O-10 | **True stereo output.** Stereo samples play summed to mono; the slice editor's deep zoom and transient finder on a stereo slot. | Recorded at v0.637. | Not started. |
| O-11 | **MNM FILT's resonance** follows an approximate curve, not the Monomachine's own table. | Recorded at v0.637 and not revisited since. | Check whether MnM Flt+Dly's filter shares it; then use the table. |
| O-12 | **Digitakt II screens not merged:** the preset pool and the bank tabs. | Recorded at v0.637. | Not started. |
| O-13 | **Emulator gap:** on a pattern change while playing, the code that points the live kit at the new pattern's kit does not run in the ColdFire emulator. | `scripts/emu_seq_load.py` sets it as the unit does. | Keep in mind when a check involves pattern changes. |
| O-14 | **Attribution lines in commits.** `docs/HANDOVER.md` (2026-09-22) records the owner's rule "no attribution lines anywhere"; this line's commits carry `Co-Authored-By` and `Claude-Session` lines, as the sessions' tools ask. | | Ask the owner which holds, and record it here as a D- entry. |

## Closed in this line

| what | closed in | how it was checked |
|---|---|---|
| DSP OVERLOAD stayed up with nothing wrong (silent slots were counted every block) | v0.646 | runner step 3g; `emu_fx_load.py`; the full gate (B-17) |
| A sample voice judged against 60,000 cycles, three times its cost | v0.646 | the same |
| Routed audio about 24 dB quieter than its own sound | v0.645 | the SHARC harness (`scripts/emu_fx_load.py`); in the cleared v0.646 |
| The FX machine went silent when its note ended | v0.645 | the same |
| INP did nothing on the MnM effects | v0.644 | in the cleared v0.644 (B-15) |
| Sample bank A "bit crushing": our DSP memory against the sample pool | v0.644 | every region checked; the build refuses an overlap (`dnfw.waverider.dsp.check_runtime_ddr`) |
| Crashes: a VOICES change with ONE SHOT and banks on track 2; two-hop routing | v0.642 | in the cleared v0.642 (B-13) |
| The effects dry on the outputs, no Overbridge sound | v0.638 | in the cleared v0.638 (B-09) |
