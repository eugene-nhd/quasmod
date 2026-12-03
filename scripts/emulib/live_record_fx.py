"""An FX machine's recorded trig and cutoff must reach its routed carrier on playback."""
from pathlib import Path

from emulib.live_record_automation import observe_machine_automation


def check_fx(build, stock, snapshot, output_dir):
    # The FX machine renders no oscillator. Its note restarts its own envelope
    # and its locked cutoff is sent with that voice's data to the audio processor.
    from emu_live_record import run_case

    output = Path(output_dir)
    note = run_case(build, stock, snapshot, "FX", False, output / "notes")
    automation = observe_machine_automation(build, stock, snapshot, output / "automation", "FX", replay=True)
    return {**note, "automation": automation, "passed": bool(note["passed"] and automation["passed"])}
