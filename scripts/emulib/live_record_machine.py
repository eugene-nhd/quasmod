"""Select and verify a real firmware machine before a live-recording panel test."""

from dnfw.md import machines as machinedrum
from dnfw.mfx import fxmachine
from dnfw.mnm import machines as monomachine
from dnfw.perc import machines as percussion
from dnfw.sampler import machines as sampler


STOCK_MACHINES = ("FM Tone", "WaveTone", "FM Drum", "Swarmer", "MIDI")
MACHINE_TYPES = {
    **dict(zip(STOCK_MACHINES, range(5))),
    **dict.fromkeys(machinedrum.NAMES, 5),
    **dict(zip(monomachine.NAMES, monomachine.TYPES)),
    **sampler.TYPE_OF,
    "FX": fxmachine.FX_TYPE,
}
AUDIO_MACHINES = tuple(name for name in MACHINE_TYPES if name not in ("MIDI", "FX"))


def verify_report(report, image_sha256, main_sha256):
    """Verify the full machine matrix and its playback evidence for this image."""
    if report.get("passed") is not True or report.get("image_sha256") != image_sha256 or report.get("main_sha256") != main_sha256:
        raise ValueError("Missing live-record pass for the tested image and main OS")
    required = {(name, False) for name in AUDIO_MACHINES} | {("WaveTone", True), ("SLICE", True)}
    seen = set()
    for case in report["cases"]:
        key = (case["machine"], case["keyboard"])
        if key not in required or key in seen or case.get("passed") is not True or case["type"] != MACHINE_TYPES[key[0]]:
            raise ValueError(f"Invalid live-record matrix case: {key}")
        hits = case["onsets"]
        if (len(hits) < 2 or hits[-1]["period"] - hits[0]["period"] <= 30
                or any(hit["step"] != case["stored_step"] or not hit["voices"] for hit in hits)):
            raise ValueError(f"Missing repeated note-on at the stored step for {key}")
        if not case["keyboard"]:
            locks = case.get("automation", {})
            if (locks.get("passed") is not True or locks.get("machine") != case["machine"]
                    or len(set(locks.get("recorded", {}).values())) < 2):
                raise ValueError(f"Missing distinct live encoder values for {key}")
        seen.add(key)
    if seen != required:
        raise ValueError(f"Missing live-record matrix cases: {sorted(required - seen)}")
    for name in ("automation", "fx", "midi"):
        if report.get(name, {}).get("passed") is not True:
            raise ValueError(f"Missing live-record evidence: {name}")


def select_machine(c, layout, track, name):
    """Use the MACHINE SEL commit routine, then verify the sound and drum subtype."""
    from emu_coupled import SENTINEL
    from emu_fine_seq import KIT, STRIDE

    def call(address, *args):
        result, pc = c.call(address, *args)
        if pc != SENTINEL:
            raise RuntimeError(f"{name}: machine setup stopped at {pc:#x} calling {address:#x}")
        return result

    type_id = MACHINE_TYPES[name]
    if not layout and name not in STOCK_MACHINES:
        raise ValueError(f"{name} requires the extended machine list")
    commit = layout["smp_machine_commit"] if layout else 0x40031880
    root = call(0x4018A97A)
    call(commit, root + 0xF4, track, type_id, 1, 1)
    sound = c.long(KIT) + 52 + STRIDE * track
    if c.read(sound + 0xDE, 1)[0] != type_id:
        raise RuntimeError(f"{name}: track {track + 1} did not select machine type {type_id}")
    if name in sampler.TYPE_OF:
        # The SHARC bench loads its sliced BEAT fixture in project sample slot four.
        call(layout["smp_set_samp"], track, 4)
        slot = sampler.RECORDS[sampler.SAMP_REC][0]
        if c.machine.word(sound + 20 + 2 * slot) != 4 << 8:
            raise RuntimeError(f"{name}: project sample four was not selected")
    if name in machinedrum.NAMES:
        # The Machinedrum selector divides its 128 positions among the available models.
        index = machinedrum.NAMES.index(name)
        count = len(machinedrum.NAMES)
        value = (128 * index + count - 1) // count
        descriptor, slot = percussion.TYPE_REC
        parameters = call(0x40041A40, root, descriptor, track)
        if not parameters:
            raise RuntimeError(f"{name}: missing TYPE parameter")
        call(0x40037326, parameters, descriptor, value << 8, track, 0, 0, 1)
        actual = c.machine.word(sound + 20 + 2 * slot)
        if ((actual >> 8) * count) >> 7 != index:
            raise RuntimeError(f"{name}: wrong drum model after editing TYPE ({actual:#06x})")
    return type_id
