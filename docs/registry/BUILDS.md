# BUILDS: this line's builds

One row a build, newest first. **cleared** means the full gate printed CLEARED TO FLASH on that exact file (its
`.gate.json` holds the record); anything else was never cleared, whatever the owner chose to do with it. The
sha256 is shortened to 16 characters; the full one is beside each file (`SHA256SUMS` or its `.gate.json`).
Paths on the Mac are under `~/Desktop/sharq/`. Builds before v0.63 are in `FIRMWARE.md` and on the `builds` branch.

| label | version | date | verdict | sha256 | build | what it is |
|---|---|---|---|---|---|---|
| B-23 | [v0.648-t29 (test)](../CHANGELOG-0.648-t29.md) | 2026-12-14 | **gate passed, owner confirmed on hardware** | 20e6e838e093ddce | [DN2mod_v0.648-t29_MNMFX_OS1.11.syx](../../handover/DN2mod_v0.648-t29_MNMFX_OS1.11.syx) | Slice playhead, +Drive audition priority, background waveform scan and parallel gate |
| B-22 | [v0.648-t28 (test)](../CHANGELOG-0.648-t28.md) | 2026-12-14 | **cleared in emulation** | `97aa5e383f7e2545` | [DN2mod_v0.648-t28_MNMFX_OS1.11.syx](../../handover/DN2mod_v0.648-t28_MNMFX_OS1.11.syx) | SLICES playback and recording, including simultaneous live and sequenced notes |
| B-21 | [v0.648-t27](../CHANGELOG-0.648-t27.md) | 2026-12-13 | **pre-gate**, superseded by T28 | `4d1b76d851a799c4` | private | Initial TRIG MODE SLICES for GRID and SLICE |
| B-20 | [v0.648-t26 (test)](../CHANGELOG-0.648-t26.md) | 2026-12-13 | **cleared in emulation** | `d8bbcde8f4b98379` | `DN2mod_v0.648-t26_MNMFX_OS1.11.syx` | FX SRC display, routed envelopes, browser and sample-lock response |
| B-19 | **v0.648 stable** (0.648 T2 RC7) | 2026-12-02 | **cleared** | `f00ae5e8585a05d0` | `DN2mod-v0648t2-rc7.syx` | slice editor and playback, sample browser, live locks and Monomachine DTIM |
| B-18 | v0.647 | 2026-11-30 | **cleared** (rc2) | `45da2611c63c1ee2` | private M4 recovery run, `cleared/DN2mod-v0647-rc2.syx` | stereo import, audition and routing, sample lock editing, Flt+Dly and load diagnostics |
| B-17 | v0.646 | 2026-11-28 | **cleared** (rc3) | `7b9f0297cc40bec5` | `DN2mod-v0646/1-build/DN2mod-v0646.syx` | DSP OVERLOAD only for voices that play; sample voices drop out less |
| B-16 | v0.645 | 2026-11-27 | pre-gate (rc4, 68 of 69 steps; owner's call) | `e6792bbf2dc13cbf` | `DN2mod-v0645-pregate.syx` | routed audio at its own level; FX page marks; MACHINE SEL and FLTR reordered |
| B-15 | v0.644 | 2026-11-27 | **cleared** (rc2) | `de026e06793be71a` | `DN2mod-v0644.syx` | routes per pattern; INP; DSP load warnings; sample memory guard |
| B-14 | v0.643 | 2026-11-26 | pre-gate (rc3; owner's call) | `434d56b5dadecd32` | `DN2mod-v0643-pregate.syx` | serial routing's level; master FX from the last track |
| B-13 | v0.642 | 2026-11-26 | **cleared** (rc3) | `bbdbdd23e77f6f21` | `DN2mod-v0642.syx`, `DN2mod-v0642/` | routing into the chain; crashes fixed; STOP twice; MASTER FX |
| B-12 | v0.641 | 2026-11-25 | built, never gated | | | the FX machine's IN and OUT numbers centred (superseded by v0.642) |
| B-11 | v0.640 | 2026-11-25 | **cleared** | `6a648edec5683f10` | `DN2mod-v0640.syx` (and `-pregate`, the same file) | one effect a track; ROUTE AUDIO TO; the FX machine |
| B-10 | v0.639 | 2026-11-24 | **cleared** | `e384da67b99703da` | | ping-pong bounces a centred voice |
| B-09 | v0.638 | 2026-11-24 | **cleared** | `688377697c5ce2fd` | | the effects reach the outputs, in stereo; MNM F+D |
| B-08 | v0.637c | 2026-11-24 | not gated in full (owner's call) | | | two DSP registers kept for stock |
| B-07 | v0.637b | 2026-11-24 | not gated in full (owner's call) | | | stock's DSP state given back |
| B-06 | v0.637a | 2026-11-24 | not gated in full (owner's call) | | | the effects' timing fix |
| B-05 | v0.637 | 2026-11-24 | **cleared** | `3d4fb3c1e23cb7c6` | | the Monomachine effects; MNM FILT and MNM DLY; stereo samples |
| B-04 | v0.636 | 2026-11-21 | not gated in full (owner's call) | | | start-up lights; FUNC + SYN; the effects rebuilt from the Monomachine's DSP |
| B-03 | v0.635 | 2026-11-20 | not gated in full (owner's call) | | `DN2mod_v0.635_release/` | the Elektron logo animation; FLEX removed |
| B-02 | v0.631-v0.634 | 2026-11-19/20 | private steps, never released | | | the Monomachine effects arrive; MACHINEDRUM named |
| B-01 | v0.63 | 2026-11-19 | **cleared** | `b73f2179c137afbe` | | FLEXLEVEL: the last build both lines share |

## Adding a build

Give it the next label (B-20 ...), whatever its verdict: a build the owner received is a row. Fill the sha256 from
the file itself, and the verdict from its `.gate.json` (or "pre-gate" with the owner's words and date in
`DECISIONS.md`). `docs/CHANGELOG-v0.63-to-v0.637.md` carries the full entry.

## v0.647 development validation

The handoff contains source, patches, tests and emulator evidence. Target sections assembled for local validation belong to the disposable bench. B-17 records the preceding v0.646 release. B-18 records the full gate result on RC2.
