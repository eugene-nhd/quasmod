# DN2mod v0.648-t14 (MNMFX), changes since v0.648-t6

Firmware: `DN2mod_v0.648-t14_MNMFX_OS1.11.syx` for Digitone II OS 1.11
SHA-256: `a3dab0f77390401f5e72cd57ebdbce53f01d46dda290fd9669f1a6b926c01f65`
Source: `2b9d9e5522dbcc836439ee59a4c0b68454e3a2dc` (branch `mnm-fx-routing`)
Gate: CLEARED TO FLASH with the gatekit on 2026-12-09. 94 checks: 93 PASS, 1 n/a (DSP data tables, not code).

## Fixes

- **SAMP locks in LIVE RECORDING.** Turning SAMP while live recording now records a SAMP lock on the
  step, the same way the other knobs do. Before, it changed the track's own sample. This applies to all
  six sample machines: ONESHOT, WERP, STRETCH, REPITCH, GRID and SLICE. (t12)
- **Routed-track click.** A routed track no longer dips for a moment on every trig. Only the
  retriggered voice's own old note fades out, as on stock. (t13)
- **Chorus LP.** The low-pass now shapes the wet sound you hear even with feedback at 0. With LP at 127
  it sounds as before. (t8)
- **Reverb on a triggered FX track.** A triggered REVERB track now follows its own AMP envelope,
  including retrigger and release. An FX track with no trigs still passes its input through. (t8)
- **PLAY (knob B) on the sample machines.** A normal turn steps one mode at a time, both live and with
  a trig held. Each held step and each lock keeps its own value. (t8)
- **Busy projects.** With 8 FM voices, a filter and a reverb all running, the sample voice is no longer
  cut for a moment after each note. (t11)
- **Long effect chains.** The routing screen now refuses a route the DSP can't run (it shows CPU).
  Before, such routes quietly left tracks dry. The limit counts the effects of every routed track
  together: up to 7 MnM F+D v2, 9 MnM F+D, 6 Reverb, 8 Chorus, 9 Flanger, 10 Phaser or 13 MnM Delay,
  and a mix of effects adds up. (t11)

## Changes

- **TRACK ROUTING and FX pages.** These pages now show the same page dots as the rest of the OS,
  instead of long bars. When the routing menu opens, the box of the track you are on is highlighted
  (inverted). (t14)
- **D CUT (MnM F+D v2) is now bipolar: -127 to +127, with 0 at the center.**
  - Negative values are low-pass; positive values are a new high-pass. In the delay, high-pass shapes
    the echoes you hear without filtering what is fed back.
  - Old presets and locks keep their low-pass meaning.
  - A D CUT modulation that used to stop at the old maximum can now cross into high-pass. (t8, t9)
- **Encoder feel.**
  - ONESHOT start/length/loop and STRETCH/REPITCH start/length no longer have an extra slowdown on
    top of the factory acceleration.
  - The sample list on knob D scrolls more gently: one row per four counts. It still reacts at once
    on the first turn and when you reverse direction. (t8)
- **CPU use.**
  - Each Monomachine machine now reserves its own measured amount of DSP time. Before, every machine
    reserved as much as the heaviest one.
  - Effect costs are based on measurements.
  - SID and the reverb use less DSP time, with the same sound. (t8, t11)

## Unchanged

- DTIM is not retuned: its timing, uneven sample-rate character and knob feel are as on v0.648.
- The Monomachine delay sounds as on GitHub v0.648: MNM DLY, MnM F+D, and MnM F+D v2 with D CUT at
  0 or below. Every gate run checks this sample for sample against v0.648 across many settings,
  sweeps and locks (output, delay memory and state). Its code only gained the D CUT high-pass, which
  colours just the echoes you hear.
- The sampler page layouts and graphics are unchanged.
