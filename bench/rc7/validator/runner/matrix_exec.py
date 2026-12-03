"""Run one supplemental matrix, retaining its evidence even when a scenario fails."""
import os
from pathlib import Path
import subprocess
import sys

from matrix_contract import IMAGE, RUNNER, check, digest, require, roster


def main():
    suite, source, build, image, snapshot = sys.argv[1:]
    image = Path(image).resolve()
    require(digest(image) == IMAGE, "Matrix input differs from RC7")
    run_id = os.environ["RUN_ID"]
    expected = roster()[suite]
    evidence = Path(os.environ.get("DN2_MATRIX_RESULTS_ROOT", "/results")) / run_id / "matrix-evidence"
    evidence.mkdir(exist_ok=True)
    final = evidence / (suite + ".json")
    temp = evidence / (suite + f".{os.getpid()}.json")
    if suite == "matrix-fx-routing":
        args = ["fx_routes.py", "--repo", source, "--build", str(image), "--report", str(temp)]
    else:
        script = "machine_menu_matrix.py" if suite == "matrix-machines-menus" else "mix_controls.py"
        args = [script, "--source", source, "--build", build, "--image", str(image),
                "--snapshot", snapshot, "--json", str(temp)]
    args[0] = str(RUNNER / args[0])
    status = subprocess.run([sys.executable, "-u", *args]).returncode
    if temp.exists():
        os.replace(temp, final)
    else:
        # A failed repeat that never wrote a report cannot inherit an earlier pass.
        final.unlink(missing_ok=True)
    require(status == 0, f"{suite} exited {status}")
    checked = check(final, suite, expected, run_id)
    print(f"{suite}: {checked['passed']} passing cases, evidence {checked['evidence_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
