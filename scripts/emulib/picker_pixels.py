"""Bank A artwork from frames 137, 147, 161 and 213 of the owner's short recording."""

from hashlib import sha256

from PIL import Image


# Native OLED coordinates, with only the hardware's unused bank tabs and arrows
# cleared in the reference. Every pixel in the resulting two rectangles is tested,
# including the blank space where unused bank graphics would otherwise appear.
SLOT_DIGESTS = {
    0: "5d5bff87404dc62406603ef1dbb9e4a8884cfce947162beb5519ce8e42f74998",
    1: "f86816c1439e10690867ce0d650c80d6888c8c21a13ba9674c2cf1d62730adb7",
    2: "291cf63c65f1663bf26481d63f9b13fb1209f104a2ea45c9b248e52d263a8876",
    3: "601a6bbe3f971460229f2913b080db15ffac260c41bbec40ebc2b5a6bcb1d9e4",
}


def check_picker_artwork(folder, states, panel_timeline):
    """Compare the first six physical transitions with the matching recorded slots."""
    checks = {}
    with Image.open(folder / states["00-a001"]["screen"]) as parent:
        src = parent.convert("L").resize((128, 64), Image.Resampling.NEAREST)
        exposed = src.crop((0, 10, 45, 64))
        if exposed.getextrema() != (0, 255):
            raise AssertionError("SRC baseline must contain visible controls")
    for tag, slot in (("01-open-current", 1), ("02-down", 2), ("03-down", 3),
                      ("04-up", 2), ("05-up", 1), ("06-off", 0)):
        with Image.open(folder / states[tag]["screen"]) as screen:
            if screen.width % 128 or screen.height * 2 != screen.width:
                raise ValueError(f"Unexpected OLED capture size {screen.size}")
            native = screen.convert("L").resize((128, 64), Image.Resampling.NEAREST)
        checks[f"SRC background preserved at {tag}"] = (
            native.crop((0, 10, 45, 64)).tobytes() == exposed.tobytes()
        )
        mask = native.point(lambda value: int(value > 127))
        command = mask.crop((17, 0, 128, 10)).tobytes()
        drawer = mask.crop((45, 10, 128, 64)).tobytes()
        checks[f"recorded pixels at {tag}"] = sha256(command + drawer).hexdigest() == SLOT_DIGESTS[slot]
    first = states["01-open-current"]["start_panel_frame"]
    last = states["06-off"]["end_panel_frame"]
    assert 0 <= first < last <= len(panel_timeline), "Incomplete picker OLED timeline"
    for name in dict.fromkeys(panel_timeline[first:last]):
        with Image.open(folder / name) as frame:
            native = frame.convert("L").resize((128, 64), Image.Resampling.NEAREST)
        if native.crop((0, 10, 45, 64)).tobytes() != exposed.tobytes():
            raise AssertionError(f"SRC background changed during picker input on {name}")
    checks["SRC background preserved in every intervening OLED frame"] = True
    return checks
