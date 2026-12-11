"""T17: what the T16 tree had, pinned for test_t17_gnd (run in the T16 tree: PYTHONPATH=src python make_pins.py OUT)."""
import hashlib, json, pathlib, re, sys
sys.path.insert(0, str(pathlib.Path(sys.argv[2])))       # the T17 test, for its normalizer
import test_t17_gnd as T

out = {"machine_text": T.machine_text(),
       "sharc_files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(pathlib.Path("csrc/waverider/sharc").iterdir())
                       if p.suffix in (".asm", ".json") and not p.name.startswith("perc.")},
       "msel_logos_but_fx": T.logos_but_fx(pathlib.Path("csrc/waverider/msel_logos.h").read_text())}
pathlib.Path(sys.argv[1]).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
print(len(out["machine_text"]), "machine steps,", len(out["sharc_files"]), "SHARC files")
