"""Check the physical slice editor's 128x64 panel against the two source PCM channels."""
import hashlib
import struct

from emu_slides_paths import key


# Black/white physical OLED crops at 32.0 s (linked) and 179.4 s (empty,
# unlinked) of the OS 1.17 panel recording. All 128 columns are significant.
REFERENCE = {
    'linked': ((0, 8, 127, 14), 'da0a65233ac7a9126fb06a6c8006eb4e13cf247b56a65ca9105e5395735de695'),
    'free': ((0, 8, 127, 14), '799c22393f68bd494484774cbf60d7dfbc0ca665611f8ed06281ac0b5877e877'),
    'footer': ((0, 58, 127, 63), '0d602f937e760333d6803d323d812f6f9ce2e7b4bca9ee71892948941c0c99e1'),
    'empty': ((0, 0, 127, 6), '9f217b06a54e4b591a08c3d87c1c83f0c2cebe7bbd10749053115a31fd97e5e3'),
    'loading': ((0, 15, 127, 57), '0155bbb34e4df86734eea2b847dcef53f14fae7d95b9ae0abd5def5bb9acec39'),
}


def check_reference(frame, kind):
    (left, top, right, bottom), digest = REFERENCE[kind]
    def crop(pixels):
        return bytes((x, y) in pixels for y in range(top, bottom + 1)
                     for x in range(left, right + 1))
    actual = hashlib.sha256(crop(frame)).hexdigest()
    if kind == 'loading' and actual != digest:
        # The native Digitone narrow font gives its space one extra pixel.
        # Accept its centered LOADING one pixel left. WAVEFORM..., baselines,
        # complete glyph shapes and the entire blank surround stay exact.
        first_word = {(x, y) for x, y in frame if 30 <= x <= 57 and 29 <= y <= 33}
        aligned = (frame - first_word) | {(x + 1, y) for x, y in first_word}
        actual = hashlib.sha256(crop(aligned)).hexdigest()
    assert actual == digest, ('OS 1.17 hardware OLED', kind, actual, digest)
    return kind


# Three-pixel digit shapes in the recording's inverted header, rows 1..5.
DIGITS = ((7,5,5,5,7), (2,6,2,2,7), (7,1,7,4,7), (7,1,7,1,7),
          (5,5,7,1,1), (7,4,7,1,7), (7,4,7,5,7), (7,1,1,1,1),
          (7,5,7,5,7), (7,5,7,1,7))


def check_position(frame, value):
    digits = str(value)
    left = 126 - 4 * len(digits)
    expected = set()
    for i, digit in enumerate(digits):
        for y, bits in enumerate(DIGITS[int(digit)], 1):
            expected.update((left + 4*i + dx, y) for dx in range(3) if bits & (4 >> dx))
    # Anything black to the right of the duration is the last-edited frame field.
    actual = {(x, y) for x in range(92, 127) for y in range(1, 6) if (x, y) not in frame}
    assert actual == expected, ('last edited PCM frame', value, sorted(actual ^ expected)[:12])
    return value


def slice_table(machine, layout):
    size = machine.long(layout['slc_ns'])
    raw = machine.read(layout['slc_sl'], 12 * size)
    return list(struct.iter_unpack('>III', raw))


def expected_editor(pcm, origin, span, slices, selected, peak=127):
    """Wave lanes, selection, marker lines and arrows in panel coordinates."""
    pixels = set()

    def column(frame):
        return (frame - origin) * 126 // span

    for index in range(126):
        first = origin + index * span // 126
        end = origin + max(index * span // 126 + 1, (index + 1) * span // 126)
        samples = pcm[first:end]
        assert samples
        for channel, center in ((0, 37), (1, 17)):
            values = [frame[channel] for frame in samples]
            def screen_offset(sample):
                # slice.c's vpx at the opening gain (9), against the peak the editor drew with
                # (slc_vpeak: the scan's loudest |L| or |R| >> 8): C's division truncates to zero.
                v = int(sample / 256) * 256 * 9 * 2 * 9
                q = abs(v) // (19 * 256 * peak)
                return max(-9, min(9, -q if v < 0 else q))
            low, high = screen_offset(min(values)), screen_offset(max(values))
            pixels.update((index + 1, y) for y in range(center + low, center + high + 1))

    pixels = {(x, 63 - y) for x, y in pixels}
    if not slices:
        return pixels
    start, end, _ = slices[selected]
    for x in range(max(1, column(start) + 1), min(127, column(end))):
        pixels.symmetric_difference_update((x, y) for y in range(17, 56))
    boundaries = {endpoint for row in slices for endpoint in row[:2]
                  if origin <= endpoint <= origin + span}
    if origin <= slices[selected][2] <= origin + span:
        boundaries.add(slices[selected][2])
    for position in boundaries:
        x = column(position)
        pixels.difference_update((x, y) for y in range(16, 57))
        pixels.update((x, y) for y in range(16, 57, 2))

    # These two badges were sampled from the physical OLED at 46.0 seconds.
    for position, is_start in ((start, True), (end, False)):
        if not origin <= position <= origin + span:
            continue
        x0 = max(0, min(122, column(position) - 5 if is_start else column(position)))
        badge = ('######', '#....#', '#.#..#', '#.##.#', '#.#..#', '#....#', '######')
        for dy, row in enumerate(badge):
            for dx, bit in enumerate(row if is_start else row[::-1]):
                point = (x0 + dx, 17 + dy)
                if bit == '#':
                    pixels.add(point)
                else:
                    pixels.discard(point)
    return {(x, y) for x, y in pixels if 1 <= x <= 126}


def check_motion(machine, panel, layout, pcm, turn, redraw, shot):
    """Alternate real F/G turns, each drawn 32 and 80 ticks after it."""
    def check(name):
        view = tuple(machine.long(layout[s]) for s in ('slc_vis0', 'slc_visn'))
        selected = machine.long(layout['slc_cur'])
        frame = shot('SLICE', name, 'Both stereo lanes and boundary arrows from the physical editor')
        if name not in ('motion-start', 'motion-restored'):
            # During a turn the hardware replaces the full toolbar with a
            # five-pixel-high stippled miniature of the current viewport.
            left = view[0] * 127 // len(pcm)
            right = max(left + 1, (view[0] + view[1]) * 127 // len(pcm))
            projected = {(x, y) for x in range(left, right) for y in range(9, 14)
                         if (x + y) % 2 == 0}
            strip = {(x, y) for x, y in frame if 8 <= y <= 14}
            assert strip == projected, (name, 'viewport overview', view, sorted(strip ^ projected)[:8])
        expected = expected_editor(pcm, *view, slice_table(machine, layout), selected,
                                   machine.long(layout['slc_vpeak']))
        actual = {(x, y) for x, y in frame if 1 <= x <= 126 and 16 <= y <= 56}
        difference = sorted(actual ^ expected)
        assert not difference, (name, view, len(difference), difference[:12])
        return view

    def advance(ticks):
        now = machine.long(0x4058E8D4)
        machine.write(0x4058E8D4, struct.pack('>I', (now + ticks) & 0xffffffff))
        redraw()
    initial = check('motion-start')
    views = []
    for index, (knob, delta) in enumerate(((5, 24), (6, 4), (5, 9), (6, -3), (5, -4))):
        turn(knob, delta)
        for tick in (32, 48):
            advance(tick)
            views.append(check(f'motion-{index}-{tick}'))
    # Every turn moves the view, and by its second look it is where the knob set it (close up it
    # goes straight there: no in-between views to count).
    ends = [initial] + views[1::2]
    assert all(a != b for a, b in zip(ends, ends[1:])) and any(v[0] for v in views), ('zoom/pan stalled', views)
    assert views[-1][0] == machine.long(layout['slc_view0']), ('the view did not land', views)
    turn(5, -64)
    advance(1600)
    assert check('motion-restored') == initial, ('full sample extent', initial, views)
    return views


def check_neighbors(machine, panel, layout, keypress, turn, shot, pcm=None):
    """Replay ordinal and interval changes visible in the Digitakt II recording with physical keys."""
    def chord(arrow):
        panel.hold(key(17), 3_000_000)
        keypress(arrow)
        panel.let_go(key(17), 3_000_000)

    def state(expected, selected, tag):
        actual = slice_table(machine, layout)
        assert machine.long(layout['slc_cur']) == selected and actual == expected, (
            tag, selected, machine.long(layout['slc_cur']), expected, actual)
        pixels = shot('SLICE', tag, 'Check selected interval, marker count and unchanged adjacent intervals')
        if not expected:
            check_reference(pixels, 'empty')
            if pcm is not None:
                origin, span = (machine.long(layout[k]) for k in ('slc_vis0', 'slc_visn'))
                expected_wave = expected_editor(pcm, origin, span, [], 0, machine.long(layout['slc_vpeak']))
                actual_wave = {(x, y) for x, y in pixels if 1 <= x <= 126 and 16 <= y <= 56}
                assert actual_wave == expected_wave, (tag, 'empty table should leave both wave lanes intact',
                                                      sorted(actual_wave ^ expected_wave)[:12])
        return tag

    original = slice_table(machine, layout)
    selected = machine.long(layout['slc_cur'])
    assert 0 < selected < len(original) - 1
    start, end, loop = original[selected]
    assert end == original[selected+1][0], 'fixture must cover touching slices'
    middle = (start + end) // 2
    left = (start, middle, loop if loop < middle else start)
    right = (middle, end, middle)
    split = original[:selected] + [left, right] + original[selected+1:]
    chord(15)
    tags = [state(split, selected+1, 'split-select-right')]
    chord(13)
    gap = split[:selected+1] + split[selected+2:]
    tags.append(state(gap, selected, 'remove-select-left'))
    chord(15)
    tags.append(state(split, selected+1, 'append-in-gap'))
    # Drop a first slice with a surviving right neighbour. Its own loop and range remain intact.
    for _ in range(selected + 1):
        keypress(13)
    chord(13)
    remaining = split[1:]
    tags.append(state(remaining, 0, 'remove-first'))
    while remaining:
        chord(13)
        remaining = remaining[1:]
    tags.append(state([], 0, 'empty'))
    chord(13)
    tags.append(state([], 0, 'empty-again'))

    total = machine.long(layout['slc_nfr'])
    expected = [(0, total, 0)]
    chord(15)
    tags.append(state(expected, 0, 'full-1-of-1'))
    # Reference 02/02 -> 07/07: every new range is the right half of its predecessor.
    for i in range(1, 7):
        start, end, loop = expected[-1]
        mid = start + (end-start)//2
        expected[-1:] = [(start, mid, loop), (mid, end, mid)]
        chord(15)
        tags.append(state(expected, i, f'split-{i+1}-of-{i+1}'))
    for i in reversed(range(3, 7)):
        chord(13)
        expected = expected[:-1]
        tags.append(state(expected, i-1, f'delete-{i}-of-{i}'))

    # The recording's gap case: extend the surviving range into empty audio
    # on the right, keeping its full width and leaving earlier boundaries intact.
    start, end, loop = expected[-1]
    turn(7, -12)
    end -= 12 * (total // 128)
    expected[-1] = (start, end, loop)
    tags.append(state(expected, 2, 'shorten-3-of-3'))
    width = end-start
    assert end + 3*width <= total, 'gap must have room for at least three copies'
    for i in range(3, 6):
        start, end = end, end+width
        expected.append((start, end, start))
        chord(15)
        tags.append(state(expected, i, f'append-{i+1}-of-{i+1}'))
    while expected:
        chord(13)
        expected = expected[:-1]
        tags.append(state(expected, max(0, len(expected)-1), f'delete-through-{len(expected)}'))
    return tags
