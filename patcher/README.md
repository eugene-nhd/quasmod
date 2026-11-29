# patcher: v0.646's build code for the in-browser patcher

`builds.json` and `dnfw-v0.646.zip` are laid out the way the DN2 Mod Patcher
(de-pattern.github.io/dn2mk2/patcher.html) reads them: the page lists the versions in `patcher/builds.json`,
and its worker fetches the zip named there, checks its sha256, and builds the firmware in the browser
(Pyodide 0.27.7) from the player's own Elektron files.

- **No firmware here.** The zip is this repository's build code (`dnfw` and `dn2patch.py`), nothing else. The
  `.syx` is made in the browser from your own stock files: Digitone II OS 1.11, Digitakt II OS 1.17, Machinedrum
  UW OS 1.63 and Monomachine SFX-6/60 OS 1.32B (free downloads from Elektron).
- **v0.646 MNM-FX-ROUTING** must come out as its cleared file, sha256
  `7b9f0297cc40bec531df6cf256ef45fbc4355024ffb64e285283ad52485ee0d2` (CLEARED TO FLASH by the full ship gate,
  2026-11-28). The patcher saves a build only if it matches.
- **Checked:** `scripts/web_bundle.py` rebuilt the cleared file from the zip alone, with numpy blocked as in the
  browser; and the zip run through the patcher worker's own steps under Pyodide 0.27.7 (in node) gave `7b9f0297…`
  in 87 seconds.
- **Adding a cleared version:** `python scripts/web_bundle.py BUILD.syx X.Y NAME patcher` (it refuses a build whose
  `.gate.json` does not clear it), then commit and push. Its row goes first in `builds.json`.
