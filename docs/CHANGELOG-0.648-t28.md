# DN2MK2-MNMFX v0.648-t28

**Digitone II · OS 1.11 · MNMFX test build · December 14, 2026**

This release adds SLICES mode for GRID and SLICE tracks and fixes a conflict between live keys and sequenced notes. It includes the changes in T27 and T28 since [v0.648-t26](https://github.com/marky1389/mnm-fx-and-routing-fork/releases/tag/v0.648-t26).

[Download the gated SysEx](https://github.com/marky1389/mnm-fx-and-routing-fork/raw/v0.648-t28/handover/DN2mod_v0.648-t28_MNMFX_OS1.11.syx) · [Gate receipt](https://github.com/marky1389/mnm-fx-and-routing-fork/blob/v0.648-t28/handover/DN2mod_v0.648-t28_MNMFX_OS1.11.syx.gate.json) · [Handover manifest](https://github.com/marky1389/mnm-fx-and-routing-fork/blob/v0.648-t28/handover/handover.json)

## T27 · Play and record slices

- Select a GRID or SLICE track. Hold **FUNC** and use **UP/DOWN** to select **SLICES** in TRIG MODE.
- **TRIG 1–16** play the corresponding slices at the track's note and pitch. Keys beyond the last slice stay silent. GRID uses its grid size. SLICE uses the selected sample's slices, with no keys active when SAMP is OFF.
- **PAGE** advances by 16 slices and wraps after the last page. If the available slices shrink below the current page, the keys return to the first page.
- Available slice keys light blue. The page lights distinguish the current page from other available pages. The track flash and recording indicators keep their usual priority.
- **Live recording** writes a SLCE lock to the step selected by the recorder. Overdubbing replaces that slice and preserves other locks. If you play several keys on one step, the last slice wins.
- Other machine types use TRACKS behavior. KEYBOARD with SLCE set to NOTE is unchanged.

## T28 · Keep the slice with its key

- A same-track sequencer trig without locks could take a slice intended for a manual key. Each key now carries its own slice through voice allocation and recording, regardless of which event reaches the voice first.
- Removed the 0.2-second queue. A key that starts no voice cannot leave a slice for the next note. Rapid keys and unison voices retain their own selections.
- Stock voice allocation still applies. A held key can take priority over a sequenced note of the same pitch. SLICES does not add polyphony.
- The controller changes leave the DSP, Monomachine DTIM behavior, FX envelopes, routing and Bank A mapping unchanged. No new work runs on every UI loop.

## Has a build with the expanded DSP uploader run on real hardware?

**Yes.** The owner confirms that a T16-or-later build was flashed to a real Digitone II and that it booted and played normally. T26's unpacked DSP program is 1,074,228 bytes, exceeding the stock 1 MiB buffer by 25,652 bytes. T28 keeps the same DSP image and the expanded 2 MiB uploader. The hardware report does not identify the exact build tested.

## Verification and limits

- The fresh T28 emulator gate returned **CLEARED TO FLASH** for the exact SHA-256 below. It recorded 126 passes, one data-only N/A, zero failures and no reused results. It ran 3,079 unit tests and verified boot from reset, DSP upload and unpacking.
- All 65 SLICES checks passed. The gate caught both deliberately disabled hooks. The overlap tests cover both event orders on GRID and SLICE.
- The 33 FX timing cases recorded no frame overruns. Six heavy-load cases recorded dry FX events, and some final tracks measured zero energy. Audible returns under those loads still need hardware checks.
- Saving a project in SLICES still reopens it in TRACKS. Recorded SLCE locks are retained.
- The code-only patcher ZIP and the Pyodide worker both rebuilt the cleared image byte-for-byte. The [patcher](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t28/patcher) lists T28 under Test builds. The stable selection remains v0.648.

| File or reference | Value |
|---|---|
| Firmware | `DN2mod_v0.648-t28_MNMFX_OS1.11.syx` · 2,650,528 bytes |
| Firmware SHA-256 | `97aa5e383f7e25459e36ad5873bf1b896a5ed396207c808f5d864eb00e8401f2` |
| Gated source | [e997022d](https://github.com/marky1389/mnm-fx-and-routing-fork/commit/e997022dd00635f0d1290454602b925baad7f5be) |
| Patcher | `dnfw-v0.648-t28.zip` · 870,267 bytes |
| Patcher SHA-256 | `15dc5113d18db0ef133648ef7d367ffd6d724de29e46d3425440cbb6afa2e692` |

The original receipt records the bench filename ending in `_checks_OS1.11.syx`. The handover uses the MNMFX filename. Both files have the same firmware SHA-256.
