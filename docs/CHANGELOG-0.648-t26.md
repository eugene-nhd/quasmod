# DN2MK2-MNMFX v0.648-t26

**Digitone II · OS 1.11 · Test build**

On FX SRC, turning LEVEL now moves a single meter. The track number, FX marker and FX > THRU label stay readable. The display fix leaves the T25 DSP unchanged.

## Changes since v0.648-t14

- **FX tracks.** A placed note on the receiving FX track lets its AMP envelope shape incoming audio. Without a note, routed audio passes through immediately. Existing reverb tails can ring out. The LEVEL encoder works on FX SRC.
- **Sound engines.** This release includes the T18 changes to GND, SWAVE, MnM Dynamix and MnM Delay. Delay retains its characteristic pitch and sample changes during DTIM sweeps.
- **Samples and locks.** The browser indexes folders and reuses visible rows. The six DT2 machines respond more consistently to fast changes of direction on encoder D. Holding a trig edits its sample lock. Bank A keeps its existing slot layout.
- **Audio under load.** Very loud summed FX sends are scaled together to avoid dropping the whole block. The PCM reader keeps its sample positions linear across retriggers.

## Verification and limits

The full emulator gate ran from a clean checkout on December 13, 2026. It returned `CLEARED TO FLASH` with 125 passes, one data-only entry marked N/A and no reused results. Boot from reset and 3,059 unit tests passed. No physical Digitone II was tested with this build.

Six stress cases recorded dry FX events despite zero measured frame overruns. Some final-track measurements had no signal. The gate does not establish dropout-free audio under every load. For GND, SWAVE and delay EQ/SRR, 1,024 deterministic cases use the T18 port as the reference. Those comparisons do not establish independent chip accuracy.

## Build and verify

Select **v0.648-t26 MNMFX** under **Test builds** in the [fork patcher](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t26/patcher). Supply your own four stock OS files. The worker reproduced the gated image byte for byte. No T26 firmware is attached.

- **Output** `DN2mod_v0.648-t26_MNMFX_OS1.11.syx` · 2,649,504 bytes
- **SHA-256** `d8bbcde8f4b983793381cbd332eacdef0387fb21fcb325c6430402a261bc8e2e`
- **Gated source** [3586045](https://github.com/marky1389/mnm-fx-and-routing-fork/commit/358604578746bbc799c1a1514a43f24122881f63) · [Earlier T18 changes](https://github.com/marky1389/mnm-fx-and-routing-fork/blob/v0.648-t26/docs/CHANGELOG-0.648-t18.md)
