"""Install the expanded test roster into the disposable RC7 test tree only."""
from pathlib import Path
import hashlib
import sys

from dtim_gate_fix import patch_gate
from matrix_contract import SUITES, digest, require

ORIGINAL_GATE = "7569259144d187ecaa4d6177527c32e0e09187b049fbf98301e47eeee693a826"
ORIGINAL_MIDI = "669b8611fd56c74d977621eb48722613e136db1f418d02290da0655f260c602a"
FIXED_MIDI = "e4c1f84497b9a6e91d21635c46f99bbbcffc125e882fb070658a65082639417a"


def install(path):
    require(digest(path) == ORIGINAL_GATE, "Unexpected original RC7 ship_gate.py")
    midi = path.parent / "emulib/live_record_midi.py"
    require(digest(midi) == ORIGINAL_MIDI, "Unexpected original RC7 MIDI validator")
    fixed_midi = midi.read_bytes().replace(
        b"Coupled(build, snapshot, stock,", b"Coupled(str(build), str(snapshot), str(stock),")
    require(hashlib.sha256(fixed_midi).hexdigest() == FIXED_MIDI, "Unexpected patched MIDI validator")
    text = patch_gate(path.read_text())
    anchor = '       ("dtim-native",'
    setup = '        # the setup is done: from here on,'
    require(text.count(anchor) == text.count(setup) == 1, "Unknown RC7 gate layout")
    text = text.replace(anchor, "".join(f"       ({suite!r}, {name!r}),\n" for suite, name in SUITES.items()) + anchor)
    body = '''
        # Each partial worker retains case evidence for the independent final verifier.
        for matrix_id, matrix_name in MATRIX_SUITES:
            matrix_cmd = [ui_python, "-u", MATRIX_DRIVER, matrix_id,
                          ROOT, bdir, a.build.resolve(), snap]

            def matrix_body(tdir, cmd=matrix_cmd, sid=matrix_id):
                rc, message = run(sid, cmd, logs, env=ui_env, trace=tdir)
                return rc == 0, message[-1700:]

            later(matrix_id, matrix_name, matrix_name,
                  [matrix_cmd, [sha, os.environ["RUN_ID"]], sorted(ui_env.items())], matrix_body)

'''.replace("MATRIX_SUITES", repr(tuple(SUITES.items()))).replace(
        "MATRIX_DRIVER", repr(str(Path(__file__).resolve().with_name("matrix_exec.py"))))
    installed_gate = text.replace(setup, body + setup)
    compile(installed_gate, str(path), "exec")
    midi.write_bytes(fixed_midi)
    path.write_text(installed_gate)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
