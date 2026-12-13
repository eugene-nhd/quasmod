"""0.648-t27: the gate's judge of scripts/emu_slice_mode.py's report (gate step slicemode). No emulator import: the
gate's own Python reads it."""
from __future__ import annotations

# Every fact the run must report, each True. A run that stopped early, skipped a part or renamed a check fails here.
REQUIRED = (
    "starts at TRACKS",
    "TRIG MODE lists five entries on a GRID track",
    "DOWN walks TRACKS .. the stock modes .. SLICES (1024), the last entry",
    "SLICES (1024) once FUNC is let go",
    "GRID 16: [TRIG 1] plays slice 1",
    "GRID 16: [TRIG 2] plays slice 2",
    "GRID 16: [TRIG 8] plays slice 8",
    "GRID 16: [TRIG 16] plays slice 16",
    "GRID 16 lights: 16 blue keys, PAGE 1 shown, no other page",
    "GRID 8: [TRIG 8] plays slice 8",
    "GRID 8: [TRIG 9] past the last slice sends nothing",
    "GRID 8: [TRIG 13] past the last slice sends nothing",
    "GRID 8: [TRIG 16] past the last slice sends nothing",
    "GRID 8 lights: 8 blue, 8 dark",
    "GRID 64 page 1: [TRIG 1] slice 1",
    "GRID 64: PAGE steps 1, 2, 3, then back to 0",
    "GRID 64 page 2: [TRIG 1] slice 17",
    "GRID 64 lights on page 2: all blue; PAGE 2 shown, 1, 3, 4 with slices, 5..8 none",
    "GRID 64 page 2: [TRIG 16] slice 32",
    "GRID 64 page 3: [TRIG 1] slice 33",
    "GRID 64 page 4: [TRIG 16] slice 64",
    "GRID 64 back on page 1 after the wrap: [TRIG 1] slice 1",
    "a key held 0.2 s: one note, slice 3",
    "a second key while one is held: slice 6",
    "SLICE: SLICES kept after MACHINE SEL",
    "SLICE 20 page 1: [TRIG 16] slice 16",
    "SLICE 20: PAGE to page 2",
    "SLICE 20 page 2: [TRIG 4] slice 20",
    "SLICE 20 page 2: [TRIG 5] past the last slice sends nothing",
    "SLICE 20 lights on page 2: 4 blue; PAGE 2 shown, 1 with slices",
    "SLICE 5 with page 2 stored: page 1 shown, [TRIG 1] slice 1",
    "SLICE 5: [TRIG 6] sends nothing",
    "SLICE 5: PAGE stays on page 1",
    "SLICE, SAMP OFF: [TRIG 1] sends nothing",
    "FM track: the mode reads TRACKS",
    "TRIG MODE lists four entries on an FM track",
    "FM track: still TRACKS after the menu",
    "FM track: [TRIG 2] plays track 2 as TRACKS, nothing queued",
    "FM track: no SLICES lights (slm_leds not called)",
    "back on the SLICE track: SLICES",
    "the track starts empty",
    "placed: trigs on steps 5 and 6, their locks",
    "REC + PLAY: live recording",
    "STOP ends live recording",
    "rec: new trig, early in step 1: one SLCE lock (slice 3) on the recorder's step, and heard",
    "rec: new trig, late in step 2: one SLCE lock (slice 4) on the recorder's step, and heard",
    "rec: over step 5's trig (SLCE 5, SLEN), early: one SLCE lock (slice 7) on the recorder's step, and heard",
    "rec: late in step 5, before step 6's trig (SLCE 5): one SLCE lock (slice 9) on the recorder's step, and heard",
    "rec: two keys in step 7: the first: one SLCE lock (slice 11) on the recorder's step, and heard",
    "rec: two keys in step 7: the second: one SLCE lock (slice 12) on the recorder's step, and heard",
    "rec: step 1 again on the next loop: one SLCE lock (slice 2) on the recorder's step, and heard",
    "each recorded step holds its last key's SLCE lock",
    "step 1 overdubbed: the next loop's key replaced the first loop's",
    "step 5's SLEN lock survives the overdub",
    "the sound's SLCE is untouched",
    "no SLCE lock on a step no key reached (step 6 keeps its own)",
    "playback: every step with a trig sounds, twice",
    "playback: each note-on frame carries its step's slice",
    "overlap: unlocked sequencer first, slice key second",
    "overlap: slice key first, unlocked sequencer second",
    "overlap: a dropped key leaves no slice for the next trig or key",
    "overlap: reversed manual dispatch and repeated unison voice",
    "overlap: sequenced, locked, other-track and release events rejected",
    "overlap: same audio frame and unchanged sound",
    "no processor faults, no halt",
)
# (slices 17 and 32: no sound's own SLCE can equal both, so with the voice hook gone both must fail)
CONTROLS = {"voice": ("GRID 64 page 2: [TRIG 1] slice 17", "GRID 64 page 2: [TRIG 16] slice 32"),
            "rec": ("each recorded step holds its last key's SLCE lock",)}


def verify_report(report: dict, image_sha256: str, main_sha256: str) -> int:
    """REPORT (emu_slice_mode.py's --json) is a pass on this image: -> the number of facts. Raises ValueError."""
    if report.get("image_sha256") != image_sha256 or report.get("main_sha256_image") != main_sha256:
        raise ValueError("the report is not this image's")
    if report.get("main_sha256") != main_sha256:
        raise ValueError("the emulator ran another MAIN OS than the image's")
    if report.get("error"):
        raise ValueError(f"the run stopped: {str(report['error'])[-400:]}")
    facts = report.get("facts") or {}
    missing = [k for k in REQUIRED if k not in facts]
    if missing:
        raise ValueError(f"facts missing: {missing[:5]}")
    false = [k for k, v in facts.items() if v is not True and not k.endswith("(seen)")]
    if false:
        raise ValueError(f"facts failed: {false[:5]}")
    if report.get("faults") or report.get("halt"):
        raise ValueError(f"faults {report.get('faults')} halt {report.get('halt')}")
    if report.get("ok") is not True or report.get("passed") is not True:
        raise ValueError("the run did not pass")
    controls = report.get("controls") or {}
    for name, must in CONTROLS.items():
        got = controls.get(name) or {}
        failed = set(got.get("failed") or ())
        if got.get("caught") is not True or not set(must) <= failed:
            raise ValueError(f"negative control {name} was not caught: {sorted(set(must) - failed)}")
    return len(REQUIRED)
