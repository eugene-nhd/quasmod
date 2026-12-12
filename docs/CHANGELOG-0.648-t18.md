# DN2MK2-MNMFX v0.648-t18, changes since v0.648-t14

**Cleared by its builder.** It boots and runs on the builder's own Digitone II, and every gate check passes, two of them in a
separate re-run. It has not had one full gate run with no failures. The latest version that has is v0.648-t14.

For Digitone II OS 1.11. This is a source release: no `.syx` is attached.
Build SHA-256: `589c987610bfdaa57d1a355bc4f5e6d56993a735513d32a225f9949164294754`
Source: `2754a2f063699141ccf275fef9497509fa578838` (branch `mnm-fx-routing`)
Gate, 2026-12-11 and 2026-12-12, over two runs: 125 checks, 124 PASS, 1 n/a (DSP data tables, not code). See [Gate status](#gate-status).

## New

- **MnM Delay: EQF, EQG and SRR.** MnM Delay is back in the effects list with the Monomachine's EQ frequency
  (knob F), EQ gain (knob G) and sample rate reduction (page 2, knob A). The delay itself is unchanged. (t18)
- **Five Monomachine machines:** GND Sin, GND Nois, SWAVE Saw, SWAVE Puls and SWAVE Ens, ported from the
  Monomachine's own DSP code. In all 468 test cases every output sample matches the Monomachine's. (t17)
- **MnM Dynamix.** The Monomachine's compressor, limiter and expander, as an effect on any track. (t16)

## Fixes

- **Parameter locks follow the knob.** With a trig held, every encoder detent moved the lock a tiny step, even
  when the knob's value had not changed. The lock now lands where the knob lands. (t18)
- **Overloaded projects.** Very heavy effect chains could run past the audio deadline, which causes a dropout. The
  last effects in the chain are now skipped for that moment instead. (t15)
- **Slices on the keyboard.** With SLCE set to NOTE, the keyboard's first key now plays slice 1 whatever the number
  of slices. (t17)

## Changes

- GND Sin and GND Nois show the Monomachine logo in MACHINE SEL. The FX machine and the SWAVE machines have their
  own pictures. (t17, t18)
- MnM Delay uses more CPU with its EQ and SRR, so TRACK ROUTING allows 9 MnM Delay tracks together, down from 13. (t18)
- The OS now sets aside 2 MB instead of 1 MB to load the DSP program at start-up, because the program has outgrown
  1 MB. (t16)

## Unchanged

- DTIM is not retuned: its timing, uneven sample-rate character and knob feel are as on v0.648. The gate checks the
  Monomachine delay sample for sample against GitHub v0.648 in 38 scenarios, all identical.

## Known differences from the Monomachine

- MnM Delay's EQ below EQF 32 differs by up to -29.5 dB RMS. From EQF 32 up, it is within -48.8 dB RMS.
- MnM Dynamix matches closely in most settings (median 110 dB signal-to-difference over 180 cases). The lowest case,
  a very quiet input, is 44.9 dB.

## Gate status

The full gate ran on this exact build on 2026-12-11. No load project overran, and the emulator booted it from reset to
its UI without a fault. That run ended with 122 PASS, 1 n/a and 2 FAIL. Both failures traced to the gate's own scripts,
not to a fault found in the firmware:

- **MACHINE SEL check, 2 of its 13 parts.** Its list of expected start values did not include the five new machines,
  and its routing check looked at track 1, which no longer held the FX machine.
- **SWAVE CPU guard check, heaviest settings.** It never ran, because its title was too long to be a file name.

Both checks were repaired (commit `a70208a0`, gate scripts only) and run again on 2026-12-12, on the same `.syx`. Both
pass.

The builder considers this version cleared on that result and on running it on their own unit. It has no `CLEARED TO FLASH`
record from the gatekit, because that takes one full run with no failures.
