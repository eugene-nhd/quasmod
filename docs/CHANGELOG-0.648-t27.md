# DN2mod 0.648-t27 (test build, pre-gate)

Everything in 0.648-t26, plus TRIG MODE SLICES. Controller only: the DSP image (section 7) is T26's, byte for byte.

## Sequencer and keys

- **TRIG MODE SLICES on SLICE and GRID tracks (F-73).** FUNC + UP/DOWN opens TRIG MODE; on a SLICE or GRID track it has
  a fifth entry, SLICES.
  - [TRIG 1]..[TRIG 16] play slices 1-16 at the track's own pitch. A key past the track's last slice plays nothing.
  - [PAGE] moves to the next 16 slices and wraps back to the first after the last page.
  - The keys that hold a slice light blue; PAGE lights the page shown, dimmer for the other pages that hold slices.
    The running light of the playing track stays on top.
  - In LIVE RECORDING each key records a trig with an explicit SLCE lock of its slice, on the step the recorder picks.
    Recording over a step replaces its slice lock and keeps the step's other locks.
  - On any other track (FM, Monomachine, Machinedrum, the other sample machines) TRIG MODE is unchanged and the mode
    reads as TRACKS. KEYBOARD with SLCE = NOTE is unchanged.

## Known limits

- A project saved with the trig mode on SLICES reloads in TRACKS (O-17). Recorded slice locks are saved.
- Not yet tried on the instrument.

## Checks

- New gate step `slicemode` (G-79), with two negative controls. Details: [t27-slices.md](t27-slices.md).
