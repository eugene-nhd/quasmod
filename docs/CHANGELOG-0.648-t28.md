# DN2MK2-MNMFX 0.648-t28

Private candidate built from 0.648-t27 for Digitone II OS 1.11. **UNVALIDATED. Do not flash.**

## SLICES on GRID and SLICE tracks

- Fixed a race where a sequenced trig without locks could take a manually played slice on the same track. The key now carries its own slice until the instrument assigns a voice. The order of voice starts no longer chooses the slice.
- Removed the 0.2-second wait for a voice. If a key gets no voice, the next trig or ordinary keyboard note cannot inherit its slice.
- Multiple keys can reach voices in a different order. Each uses its own slice, including repeated voices of a unison note.
- Live recording now reads the slice from that exact recording event and writes the SLCE lock on the step selected by the stock recorder. Overdubbing still replaces the slice and preserves other locks.
- Preserved the stock voice allocation and retrigger rules. One voice cannot play two independent sounds at once. SLICES still reopens in TRACKS after a project reload. Saved SLCE locks remain ordinary locks.

## Compatibility and testing

- Only the MAIN OS section changes. The DSP, DTIM, Bank A layout, effect routing, FX envelopes and sound defaults are unchanged. No new menu, settings, storage format or periodic UI work.
- Added safeguards for the OS 1.11 event layout and six required checks to the SLICES gate step. The test checks the controller's actual parameter writes in both event orders and rejects untagged, mismatched, locked and release events.
- Retained the panel, recording, playback and negative control checks. Only a complete fresh gate can clear this candidate.
