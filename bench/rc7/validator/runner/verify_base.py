"""Authenticate a successful full bench result before copying a firmware image."""
import hashlib
import json
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


# The full bench must execute the locally tested candidate sections.
CANDIDATE_DSP_SHA256 = "591725bc540becbe5b5cdc8b50166f1f7e21615065a59d40264d01d6b3855cc2"
CANDIDATE_MAIN_SHA256 = "f8a8f1df23c60789af6a6738466ae7c16d406df512471f41ea2bb1734894437c"
CANDIDATE_SYX_SHA256 = "f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9"
GATE_ROSTER_SHA256 = "976777c1798045f831e39a869942f5494ce769acfd37d2ace510b6a341f75094"
REGRESSION_STEPS = {
    "digitakt-src-turns", "grid-dsp", "grid-gestures", "samplerdisplay",
    "slice", "slicefine", "alloc", "trigsamp", "sample-picker", "multisel", "dtim-wet", "dtim-native", "dtim-control-audio",
    "slice-length-dsp", "slice-length-panel", "live-record", "link16", "stfmt", "stload", "drive", "samplist",
}


def verify_sections(build, sharc, expected_main, expected_dsp):
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    container = load(read_image(build)).container
    for section, expected in ((3, expected_main), (7, expected_dsp)):
        digest = hashlib.sha256(container.find(section).unpack()).hexdigest()
        require(digest == expected, f"Candidate section {section} differs from the locally tested binary")
    require(sharc["build_section7"] == expected_dsp and all(h == expected_dsp for h in sharc["parts"].values()),
            "SHARC checks used a different DSP image")


def verify(results, build, expected_main=CANDIDATE_MAIN_SHA256, expected_dsp=CANDIDATE_DSP_SHA256,
           expected_syx=CANDIDATE_SYX_SHA256):
    summary = json.loads((results / "summary.json").read_text())
    require(summary["cleared"] is True and summary["quick"] is False,
            summary.get("verdict", "No full bench clearance"))
    scheduled = json.loads((results / "sched.json").read_text())
    require(scheduled["dry"] is False and not (results / "QUICK").exists(),
            "A dry or partial run cannot clear an image")
    roster = results / "steps.txt"
    require(hashlib.sha256(roster.read_bytes()).hexdigest() == GATE_ROSTER_SHA256,
            "The tested steps differ from the staged full-gate roster")
    listed = {}
    for line in roster.read_text().splitlines():
        fields = line.split(maxsplit=1)
        if len(fields) == 2 and not fields[0].startswith("("):
            listed[fields[0]] = fields[1]
    expected = set(listed)
    require(REGRESSION_STEPS <= expected, "Missing RC7 regression checks")
    require(expected and set(scheduled["steps"]) == expected, "Incomplete list of scheduled checks")
    for step, status in scheduled["steps"].items():
        rc = (results / "steps" / f"{step}.rc").read_text().strip()
        require(status["verdict"] in ("PASS", "FLAKY") and rc == "0", f"Unpassed step: {step}")

    require((results / "gate_full.rc").read_text().strip() == "0", "Full gate returned failure")
    receipt = json.loads(Path(str(build) + ".gate.json").read_text())
    digest = hashlib.sha256(build.read_bytes()).hexdigest()
    require(digest == expected_syx, "Built SysEx differs from the locally tested candidate")
    require(receipt["build"] == build.name and receipt["sha256"] == digest,
            "Full gate receipt does not match these exact bytes")
    checks = receipt["gates"]
    require(checks and all(v.startswith(("PASS:", "n/a:")) for v in checks.values()),
            "Invalid full gate check records")
    for sid in REGRESSION_STEPS:
        require(checks.get(listed[sid], "").startswith("PASS:"), f"Missing full gate pass: {sid}")
    lines = {line.strip() for line in (results / "gate_full.log").read_text().splitlines()}
    require(f"CLEARED TO FLASH: {build.name}" in lines and f"sha256 {digest}" in lines,
            "Full gate log does not clear this exact image")

    sharc = json.loads((results / "sharc_images.json").read_text())
    parts = {s for s in expected if s.startswith("sharc:")}
    require(sharc["ok"] is True and parts and set(sharc["parts"]) == parts,
            "SHARC checks incomplete")
    verify_sections(build, sharc, expected_main, expected_dsp)
    return f"Verified full gate, {len(expected)} checks, exact build {digest}"


if __name__ == "__main__":
    directory, firmware = map(Path, sys.argv[1:])
    try:
        message = verify(directory, firmware)
        rc = 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        message, rc = f"NOT CLEARED: {exc}", 1
    (directory / "verification.log").write_text(message + "\n")
    print(message)
    sys.exit(rc)
