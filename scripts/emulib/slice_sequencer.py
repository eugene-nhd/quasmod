"""Exercise the underlying pattern's note trigs while the slice UI is on screen."""
import struct

from emu_slides_paths import APP, CUR_A, PAGE, RECORD, STEP_KEY, key


def check_slice_trigs(machine, panel, state, layout, expected_state):
    """All pattern changes come from panel presses, releases and the stock grid editor."""
    guest = state.call
    model = guest(CUR_A, guest(APP))
    track = guest(0x4003B2EA, model, machine.read(0x42431A6C, 1)[0])
    flags = guest(machine.long(machine.long(track) + 40), track)
    count = guest(0x4004F896, track) & 0xffff
    recorder = machine.long(0x446478C8)

    def notes():
        return [bool(value & 1) for (value,) in struct.iter_unpack('>H', machine.read(flags, count * 2))]

    def record_mode():
        return guest(0x40055CCA, recorder) & 255

    def tap(code):
        panel.hold(key(code), 2_500_000)
        panel.let_go(key(code), 4_000_000)

    def still_here():
        assert machine.long(layout['slc_state']) == expected_state, 'sequencer key dismissed the slice UI'

    # A distinct, nonempty lock lane makes the preservation check observable
    # even when the supplied snapshot begins with a completely blank pattern.
    if (67, 0) not in state.now():
        assert state.set_stock(67, 12, 0x3100)
    before = notes()
    locks = state.now()
    assert locks[(67, 0)][12] == 0x3100
    mask = guest(0x4003B6A0, model) & 255
    original_mode = record_mode()
    assert original_mode == 0, ('grid recording already active', original_mode)
    tap(RECORD)
    assert record_mode() == 1, 'RECORD did not enter grid recording'
    still_here()
    selected = [1, 8, 15]
    assert count >= 16 and not any(before[i] for i in selected), ('step fixture', count, before)
    expected = list(before)
    operations = []
    for i in (*selected, *reversed(selected)):
        tap(STEP_KEY + i)
        expected[i] = not expected[i]
        actual = notes()
        assert actual == expected, ('physical TRIG', expected_state, i + 1, expected[i],
                                    [step + 1 for step, placed in enumerate(actual) if placed])
        assert bool(guest(0x4004F0F4, track, i) & 255) == expected[i], 'stock note lookup disagrees'
        still_here()
        operations.append({'step': i + 1, 'placed': actual[i]})

    # PAGE + TRIG is a separate gesture. It must never place a note while
    # RECORD is on, even while the waveform reader owns an overlay.
    panel.hold(key(PAGE), 2_500_000)
    for want_mask in (mask ^ 1, mask):
        tap(STEP_KEY)
        actual_mask = guest(0x4003B6A0, model) & 255
        assert actual_mask == want_mask, ('physical PAGE+1', expected_state, actual_mask, want_mask)
        assert notes() == before, 'PAGE+1 also toggled step 1'
    panel.let_go(key(PAGE), 4_000_000)
    tap(RECORD)
    assert record_mode() == original_mode and state.now() == locks
    assert count == (guest(0x4004F896, track) & 0xffff) and notes() == before
    still_here()
    return {'steps': operations, 'page_loop_roundtrip': True, 'preserved_locks_and_length': True}
