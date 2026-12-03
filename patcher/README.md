# Digitone II browser patcher builds

The DN2 Mod Patcher uses `builds.json` to find each version’s build code. Its worker checks the ZIP’s SHA-256 and runs the code locally in Pyodide 0.27.7. It enables Save when the output matches the SHA-256 cleared for that version.

Supply your own Digitone II OS 1.11, Digitakt II OS 1.17, Machinedrum UW OS 1.63 and Monomachine SFX-6/60 OS 1.32B files. The ZIPs contain the patcher and build code.

| Version | Build code | Cleared firmware SHA-256 |
| --- | --- | --- |
| 0.648 T2 RC7 (test build) | `dnfw-v0.648-t2.zip` | `f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9` |
| 0.646 | `dnfw-v0.646.zip` | `7b9f0297cc40bec531df6cf256ef45fbc4355024ffb64e285283ad52485ee0d2` |

The full M4 gate cleared RC7 on December 2, 2026. The packager independently reproduced RC7 from the ZIP with NumPy imports disabled. The browser worker running under Pyodide 0.27.7 in Node also reproduced all 2,600,352 bytes with the cleared SHA-256. Both checks passed for the earlier 0.646 build as well.

## Build in your browser

From the repository root, serve a temporary copy of the patcher on your computer. The page, worker and version list share one address so the version picker reads this fork’s manifest.

```sh
patcher_site=$(mktemp -d)
cp -R tools/web/. "$patcher_site/"
cp -R patcher "$patcher_site/patcher"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$patcher_site"
```

Open `http://127.0.0.1:8000/patcher.html`, select **0.648-t2 MNM-FX-ROUTING-RC7** under **Test builds** and choose the four stock OS files. The worker downloads Pyodide and builds locally. When the hash matches, use **Save the .syx**. Press Ctrl+C in the terminal to stop the server.

## Packaging RC7

With the cleared SysEx and its matching `.syx.gate.json` together locally, run the packager from the source root. It prepends RC7 to the manifest as a test build.

```sh
python3 scripts/web_bundle.py /path/to/DN2mod-v0648t2-rc7.syx 0.648-t2 MNM-FX-ROUTING-RC7 patcher --test
```

Commit the resulting build-code ZIP and manifest. [Patcher build details](../docs/patcher.md)
