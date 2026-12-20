# Digitone II browser patcher builds

The DN2 Mod Patcher uses `builds.json` to find each version’s build code. Its worker checks the ZIP’s SHA-256 and runs the code locally in Pyodide 0.27.7. It enables Save when the output matches the SHA-256 cleared for that version.

Supply your own Digitone II OS 1.11, Digitakt II OS 1.17, Machinedrum UW OS 1.63 and Monomachine SFX-6/60 OS 1.32B files. The ZIPs contain the patcher and build code.

| Version | Build code | Cleared firmware SHA-256 |
| --- | --- | --- |
| [0.648-t29 (newest verified test)](../docs/CHANGELOG-0.648-t29.md) | `dnfw-v0.648-t29.zip` | `20e6e838e093ddceef81ebf2740290865de829c76b29d8f663acb53a36da8743` |
| [0.648-t28 (test)](../docs/CHANGELOG-0.648-t28.md) | `dnfw-v0.648-t28.zip` | `97aa5e383f7e25459e36ad5873bf1b896a5ed396207c808f5d864eb00e8401f2` |
| [0.648-t26 (test)](../docs/CHANGELOG-0.648-t26.md) | `dnfw-v0.648-t26.zip` | `d8bbcde8f4b983793381cbd332eacdef0387fb21fcb325c6430402a261bc8e2e` |
| **0.648 (latest stable)** | `dnfw-v0.648-t2.zip` | `f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9` |
| 0.646 | `dnfw-v0.646.zip` | `7b9f0297cc40bec531df6cf256ef45fbc4355024ffb64e285283ad52485ee0d2` |

Stable 0.648 promotes the exact RC7 image that cleared the full M4 gate on December 2, 2026. Its on-device version and patch-code ZIP keep the build ID `0.648-t2`. The packager reproduced the 2,600,352-byte image from the ZIP with NumPy imports disabled, and the Pyodide 0.27.7 worker in Node reproduced the same SHA-256.

## Build in your browser

For T28, select **v0.648-t28 MNMFX (TEST)** under **Test builds**. The default remains v0.648. The Pyodide 0.27.7 worker reproduced the cleared T28 image byte-for-byte. See [test results and limitations](../docs/CHANGELOG-0.648-t28.md#verification-and-limits) before use.

From the repository root, serve a temporary copy of the patcher on your computer. The page, worker and version list share one address so the version picker reads this fork’s manifest.

```sh
patcher_site=$(mktemp -d)
cp -R tools/web/. "$patcher_site/"
cp -R patcher "$patcher_site/patcher"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$patcher_site"
```

Open `http://127.0.0.1:8000/patcher.html`. The picker selects **v0.648 MNM-FX-ROUTING (latest)** under **Stable releases** by default. Choose the four stock OS files. The worker downloads Pyodide and builds locally. When the hash matches, use **Save the .syx**. Press Ctrl+C in the terminal to stop the server.

## Reproduce the stable promotion

With the cleared SysEx and its matching `.syx.gate.json` together locally, run the packager from the source root. It checks the published ZIP and rebuilds with the candidate’s embedded version before promoting the entry.

The packager reads `../Digitone_II_OS1.11.syx` beside the checkout. Put `Digitakt_II_OS1.17.syx`, `Elektron_SPS1-1UW_OS1.63.syx` and `Elektron_SFX6-60_OS1.32B.syx` in `../stock/`, or set `DN2_STOCK_DIR` to their directory.

```sh
python3 scripts/web_bundle.py /path/to/DN2mod-v0648t2-rc7.syx 0.648 MNM-FX-ROUTING patcher --promote-from 0.648-t2
```

The stable download is named `DN2mod_v0.648_MNM-FX-ROUTING_OS1.11.syx`. [Patcher build details](../docs/patcher.md)

For T29, select **v0.648-t29 MNMFX (TEST)** under **Test builds**. The Pyodide 0.27.7 worker rebuilt the cleared T29 file byte for byte. The owner confirmed it works on a Digitone II. [Verification and limits](../docs/CHANGELOG-0.648-t29.md#verification-and-limits)
