"""Exercise both SRC pages of the six DT machines and the Slice editor on the installed ColdFire image.

The virtual block device supplies an interleaved stereo sample with different left/right envelopes.
The firmware analyses those frames and composes the recorded OLED images. No display calls are replaced.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
from types import SimpleNamespace

from dnfw.sampler import machines as sm
from dnfw.waverider import dsp
from emu_slides_paths import Paths, key
from emu_v0647_locks import prepare
from emu_slice_oled import check_motion, check_neighbors, check_position, check_reference
from emulib.slice_sequencer import check_slice_trigs


def hardware_dialog(frame, bounds, expected_sha256, label):
    """Hash the window alone; the Digitone and Digitakt SRC pages behind it differ."""
    left, top, right, bottom = bounds
    raw = bytes((x, y) in frame for y in range(top, bottom + 1)
                for x in range(left, right + 1))
    actual = hashlib.sha256(raw).hexdigest()
    assert actual == expected_sha256, (label, 'Digitakt II reference window', actual)


def window_underlay(parent, frame, bounds, name):
    """Compare every OLED pixel outside a window and its one-pixel margin."""
    left, top, right, bottom = bounds
    def outside(pixel):
        x, y = pixel
        return x < left or x > right or y < top or y > bottom
    background = {p for p in parent if outside(p)}
    actual = {p for p in frame if outside(p)}
    assert background and actual == background, (name, 'background changed', len(background ^ actual))


def check_grid_render(config, layout):
    """Render 16 slices onto the same patterned bitmap measured on the M4 RC1 image."""
    machine, _ = prepare(config)
    canvas, bitmap = 0x46A20800, 0x46A21800
    machine.write(layout['slc_state'], struct.pack('>I', 2))
    machine.write(layout['slc_grid_n'], struct.pack('>I', 16))
    machine.write(canvas, struct.pack('>5I', 0, 128, 64, 2, bitmap))
    machine.write(bitmap, bytes((i * 61 + 31) & 255 for i in range(1024)))
    _, instructions = machine.cost(layout['slc_draw'], canvas)
    digest = hashlib.sha256(machine.read(bitmap, 1024)).hexdigest()
    assert digest == '7c8e8d212b6928311500baea86feed21ac95e9f1fab57367638ee6fd3c24c976', ('grid pixels', digest)
    rc1_instructions = 179_518
    assert 0 < instructions <= rc1_instructions, ('grid renderer instructions', instructions, rc1_instructions)
    print(f'Grid render: {instructions} ColdFire instructions (RC1 {rc1_instructions}), identical bitmap', flush=True)
    return {'guest_instructions': instructions, 'rc1_instructions': rc1_instructions, 'bitmap_sha256': digest}


def sample_image():
    count = 4096
    image = bytearray(sm.DATA_OFFSET + count * 4)
    struct.pack_into('<II', image, 0, sm.POOL_MAGIC, 1)
    struct.pack_into('<IIfBBBB', image, 8, dsp.SMP_POOL_DDR + sm.DATA_OFFSET, count, 1., 2, 4, 1, 0)
    image[sm.NAMES_OFFSET:sm.NAMES_OFFSET + 7] = b'STEREO1'
    for i in range(count):
        sine = math.sin(i * 0.085)
        quarter = i // (count // 4)
        left = round(sine * (28500 if quarter in (0, 2) else 3500))
        right = round(-sine * (27000 if quarter in (1, 3) else 2500))
        struct.pack_into('<hh', image, sm.DATA_OFFSET + i * 4, left, right)
    return bytes(image), count


def run(args):
    from emu import panel as oled
    from unicorn import UC_HOOK_CODE, m68k_const as reg

    frames = args.out / 'frames'
    frames.mkdir(parents=True, exist_ok=True)
    main = args.sections / 'section_3_MAIN_OS.bin'
    stock = args.stock_sections / main.name
    layout = json.loads((args.layout or args.sections / 'waverider_layout.json').read_text())['layout']
    config = SimpleNamespace(main=main, stock=stock, snapshot=args.snapshot, png_dir=frames)
    grid_cost = check_grid_render(config, layout) if not args.machines or 'SLICE' in args.machines else None
    m, panel = prepare(config)
    pattern = Paths(m, panel, layout, lambda *unused: None, {})
    guest = pattern.call
    image, count = sample_image()
    reads = []
    def block_read(uc, address, size, opaque):
        sp = uc.reg_read(reg.UC_M68K_REG_A7)
        ret, sector, length, dest = struct.unpack('>IIII', m.read(sp, 16))
        off = (sector - 0x600001) * 512
        if off < 0 or off + length > len(image):
            return
        reads.append((off, length))
        m.write(dest, image[off:off + length])
        uc.reg_write(reg.UC_M68K_REG_D0, 0)
        uc.reg_write(reg.UC_M68K_REG_A7, sp + 4)
        uc.reg_write(reg.UC_M68K_REG_PC, ret)

    m.uc.hook_add(UC_HOOK_CODE, block_read, begin=0x4012C59A, end=0x4012C59A)
    m.flush()
    def word(name, value):
        m.write(layout[name], struct.pack('>I', value))
    def keypress(code):
        panel.hold(key(code), 7_000_000)
        panel.let_go(key(code), 7_000_000)
    def turn(encoder, delta):
        m.pc = panel.panelin.encoder(m.m, panel.profile, encoder, delta)
        panel.settle(4_000_000)
    def redraw():
        word('smp_overlay_dirty', 1)
        panel.settle(5_000_000)
    def expire_title():
        # The stock machine-name toast gives way to the normal tempo header
        # while the transport is stopped. Capture the settled parent for
        # strict, unmasked background comparisons throughout the gestures.
        # The name toast has a solid white upper-right field. The normal
        # stopped-transport header has the tempo glyphs here. This timeout
        # is driven by the stock UI task, independently of the DSP frame clock.
        previous_header = None
        matches = 0
        for _ in range(32):
            redraw()
            pixels = oled.lit(bytes(panel.capture.frames[-1]))
            header = frozenset((x, y) for x, y in pixels if y < 8)
            # The tempo digits enter before the final rows of the old title
            # scroll away. Wait for three matching complete headers.
            tempo_visible = sum(x >= 112 for x, y in header) < 115
            matches = matches + 1 if tempo_visible and header == previous_header else 0
            if matches >= 2:
                return
            previous_header = header
        raise AssertionError('stock tempo header never replaced the transient machine title')
    def value(sound, rid, v):
        slot = m.long(0x401F7F94 + 60 * rid + 4)
        low = m.long(0x401F7F94 + 60 * rid + 8)
        m.write(sound + 20 + 2 * slot, struct.pack('>H', (v * 256 + low) & 0xffff))

    def display_state(name, number, sound):
        """Install four controlled sound settings for repeatable icon and marker comparisons."""
        settings = {sm.PLAY_REC: (0, 32, 64, 96), sm.LEV_REC: (100, 74, 26, 100)}
        if name != 'REPITCH':
            settings[sm.TUNE_REC] = (60, 53, 67, 60)
        if name in ('ONESHOT', 'STRETCH', 'REPITCH'):
            settings.update({sm.STRT_REC: (0, 18, 47, 67), sm.LEN_REC: (120, 68, 38, 49)})
        if name == 'ONESHOT':
            settings[sm.LOOP_REC] = (24, 36, 54, 81)
        if name in ('WERP', 'STRETCH', 'REPITCH'):
            settings[sm.BARS_REC] = (0, 25, 50, 75)
        if name == 'WERP':
            settings.update({sm.SEG_REC: (25, 60, 105, 60), sm.MODE_REC: (0, 32, 64, 96)})
        if name in ('SLICE', 'GRID'):
            settings.update({sm.SLICE_REC: (0, 4, 6, 20), sm.SLEN_REC: (0, 2, 8, 0)})
        if name == 'GRID':
            settings[sm.GRID_REC] = (0, 24, 48, 72)
        for rid, pair in settings.items():
            value(sound, rid, pair[number])

    panel.settle(3_000_000)
    faults = len(m.m.faults)
    m.write(0x4461B68C, struct.pack('>I', 1))
    m.write(0x4461B6B0, struct.pack('>I', 0x800000))
    word('smp_booted', 2)
    word('smp_lstate', 4)
    m.write(sm.MIRROR, image[:sm.DATA_OFFSET])
    m.write(sm.MIRROR + 0x1000, bytes([145] * 100))
    m.write(sm.MIRROR + 0x5000, bytes([0, 25, 50, 75]))
    m.write(sm.MIRROR + 0x50000, b''.join(struct.pack('<III', i*(count//4), (i+1)*(count//4), i*(count//4) + count//32) for i in range(4)))
    word('smp_dir_ok', 1)
    assert guest(layout['smp_analyse'], 0) == 0
    for _ in range(8):
        guest(layout['smp_boot'])
        if guest(layout['smp_analysis'], 0) == 2:
            break
    assert guest(layout['smp_analysis'], 0) == 2 and reads, ('stereo sample did not reach analyser', reads)
    owner = guest(0x4018A97A)
    report = {'section3_sha256': hashlib.sha256(main.read_bytes()).hexdigest(),
              'scope': 'Complete candidate display, actual ColdFire sampler analysis and virtual-panel turns. Controls-state and wave-state captures exercise four controlled sound settings. Stereo PCM and directory are test fixtures.',
              'source_pcm_sha256': hashlib.sha256(image[sm.DATA_OFFSET:]).hexdigest(), 'frames': []}
    if grid_cost is not None:
        report['grid_render'] = grid_cost
    def shot(machine, tag, note):
        filename = f'{len(report["frames"]):03d}-{machine.lower()}-{tag}'
        path = Path(panel.screen(filename))
        raw = bytes(panel.capture.frames[-1])
        row = {'machine': machine, 'tag': tag, 'note': note, 'png': str(path.relative_to(args.out)),
               'sha256': hashlib.sha256(raw).hexdigest()}
        if machine == 'SLICE' and m.long(layout['slc_state']) == 4:
            current = m.long(layout['slc_cur'])
            size = m.long(layout['slc_ns'])
            row['editor'] = {'selected': current + 1 if size else None, 'slices': size,
                             'visible_frames': m.long(layout['slc_visn']),
                             'bounds': list(struct.unpack('>III', m.read(layout['slc_sl'] + 12 * current, 12))) if size else None}
        report['frames'].append(row)
        print(filename, row['sha256'][:10], flush=True)
        return oled.lit(raw)

    machines = ('ONESHOT', 'WERP', 'STRETCH', 'REPITCH', 'SLICE', 'GRID')
    for name in args.machines or machines:
        keypress(3)  # FLTR, so entering SRC always starts on its first page
        track = m.read(0x42431A6C, 1)[0] & 15
        guest(layout['smp_machine_commit'], owner + 0xF4, track, sm.TYPE_OF[name], 1, 1)
        sound = m.long(0x800052A0) + 52 + 1163 * track
        assert m.read(sound + 0xDE, 1)[0] == sm.TYPE_OF[name]
        value(sound, sm.SAMP_REC, 1)
        value(sound, sm.PLAY_REC, 96)
        value(sound, sm.LEV_REC, 100)
        if name != 'REPITCH':
            value(sound, sm.TUNE_REC, 60)
        if name == 'ONESHOT':
            value(sound, sm.LOOP_REC, 0)
        if name in ('ONESHOT', 'STRETCH', 'REPITCH'):
            value(sound, sm.STRT_REC, 0)
            value(sound, sm.LEN_REC, 120)
        if name in ('GRID', 'SLICE'):
            value(sound, sm.SLICE_REC, 0)
            value(sound, sm.SLEN_REC, 0)
        keypress(2); redraw()
        if name in ('SLICE', 'GRID'):
            expire_title()
        first = shot(name, 'controls', 'SRC parameter page')
        if name == 'SLICE':
            sequencer = report['sequencer_trigs'] = {}
            sequencer['src'] = check_slice_trigs(m, panel, pattern, layout, 0)
            # This disposable snapshot has never saved a project. Select the
            # saved-project result at the same check used by the "question"
            # gate, so stock actually offers its confirmation on FUNC+SETTINGS.
            def saved_project(uc, addr, size, unused):
                uc.reg_write(reg.UC_M68K_REG_D0, 0)
            saved_hook = m.uc.hook_add(UC_HOOK_CODE, saved_project,
                                       begin=0x4005F5C6, end=0x4005F5C6)
            m.flush()
            def open_save_question():
                panel.hold(key(17), 3_000_000)
                keypress(8)
                panel.let_go(key(17), 3_000_000)
                redraw()
                assert guest(layout['smp_question_up']) == 1, 'missing stock question'
            open_save_question()
            stock_question = shot(name, 'save-question', 'Stock confirmation on SRC without a slice window')
            keypress(12); expire_title()
            source_page = shot(name, 'after-save-question', 'SRC after dismissing the stock question')
            keypress(10); redraw()
            assert m.long(layout['slc_state']) == 1
            menu = shot(name, 'menu', 'Slice menu')
            sequencer['menu'] = check_slice_trigs(m, panel, pattern, layout, 1)
            window_underlay(source_page, menu, (20, 7, 108, 57), 'Slice menu')
            # Four consecutive highlighted rows from the hardware recording, 8.4s–9.8s.
            menu_hashes = (
                '13d4c332dc577d9f13cf80cec6ecd80a4cbe58e336967e0dfa9b580ace512086',
                'b3d1a3b533391fdec6c229e654c926b4ee572189c5da625dfcb1dba4c3c25915',
                '79c47431d2b937d1611bd51a87f21b0f4c2b06bed57b8a5c419a3981397ff548',
                '4e9444e51154cff6c651c9d26a62f54f8b0355cf5601ba934ac74dcc0f8b09f5',
            )
            for row, expected in enumerate(menu_hashes):
                if row:
                    keypress(14); redraw()
                    menu = shot(name, f'menu-row-{row + 1}', 'Move slice menu highlight down one row')
                hardware_dialog(menu, (21, 8, 107, 56), expected, f'Slice menu row {row + 1}')
            keypress(11); keypress(11); keypress(10); redraw()
            assert m.long(layout['slc_state']) == 2
            grid = shot(name, 'grid', 'Create Slice Grid')
            initial_grid = grid
            initial_count = m.long(layout['slc_grid_n'])
            bounds = (17, 1, 111, 63)
            window_underlay(source_page, grid, bounds, 'Create Slice Grid')
            # At 15s and 16s the hardware shows 16 slices with transients OFF and ON.
            grid_bounds = (18, 2, 110, 62)
            hardware_dialog(grid, grid_bounds,
                            '42cd6ba44fc4810411b079f8463d685fe53c1bedfba933816206343f8c3b76cf',
                            'Create Slice Grid, transients OFF')
            keypress(11); redraw()
            assert m.long(layout['slc_grid_n']) == initial_count + 1, 'UP must add one slice to the grid count'
            keypress(14); redraw()
            assert m.long(layout['slc_grid_n']) == initial_count, 'DOWN must subtract one slice'
            open_save_question()
            question_bounds = (14, 19, 114, 45)
            covered = shot(name, 'grid-covered', 'Stock confirmation above grid options')
            window_underlay(grid, covered, question_bounds, 'Stock confirmation')
            def question_pixels(pixels):
                return {(x, y) for x, y in pixels if 14 <= x <= 114 and 19 <= y <= 45}
            assert question_pixels(covered) == question_pixels(stock_question), 'confirmation obscured by grid'
            turn(4, 4)
            keypress(12); redraw()
            restored = shot(name, 'grid-restored', 'NO restores the covered grid and its value')
            assert restored == grid and m.long(layout['slc_state']) == 2, 'grid failed to restore'
            m.uc.hook_del(saved_hook)
            for encoder, delta, label in ((4, 4, 'count-up'), (4, -4, 'count-down'),
                                          (7, 4, 'transients-on'), (7, -4, 'transients-off')):
                index = panel.frames()
                turn(encoder, delta)
                after = shot(name, label, 'Adjust grid options with the panel encoder')
                if label == 'transients-on':
                    hardware_dialog(after, grid_bounds,
                                    'b759aa97577157a6aa567625c1283a5091c275c5679422ea634ddd8b9eb4d012',
                                    'Create Slice Grid, transients ON')
                assert panel.frames() > index, (label, 'no new display frame')
                for raw in panel.capture.frames[index:]:
                    window_underlay(source_page, oled.lit(raw), bounds, label)
                x0, x1 = (34, 54) if encoder == 4 else (70, 98)
                assert any(x0 <= x <= x1 and 22 <= y <= 38 for x, y in grid ^ after), (
                    label, 'the selected value did not update')
                current_count = m.long(layout['slc_grid_n'])
                if label == 'count-up':
                    assert current_count > initial_count, (label, initial_count, current_count)
                else:
                    assert current_count == initial_count, (label, initial_count, current_count)
                if delta < 0:
                    assert after == initial_grid, (label, 'display failed to return to its initial values')
                grid = after
            keypress(12); redraw()
            assert m.long(layout['slc_state']) == 0, 'NO should close the grid dialog'
            keypress(10); keypress(14); keypress(10); redraw()
            assert m.long(layout['slc_state']) == 2, 'grid dialog did not reopen'
            grid = shot(name, 'grid-reopen', 'Reopen grid options before confirming')

            # The fixture carries four existing points. Cancel a replacement, then
            # confirm a second attempt. Neither the directory nor the saved points
            # may change as a side effect of requesting or cancelling the operation.
            def saved_slices():
                return m.read(sm.MIRROR + 8, 16), m.read(sm.MIRROR + 0x50000, 48)
            original_table = saved_slices()
            assert original_table[0][13] == 4
            keypress(10); redraw()
            assert m.long(layout['slc_state']) == 6, 'existing slices need a second YES'
            replacing = shot(name, 'confirm-replace', 'Replacing existing slice points needs confirmation')
            window_underlay(grid, replacing, (11, 17, 116, 46), 'Replace slices confirmation')
            assert replacing != grid and saved_slices() == original_table
            keypress(12); redraw()
            assert m.long(layout['slc_state']) == 0 and saved_slices() == original_table, 'NO must keep existing points'
            keypress(10); keypress(14); keypress(10); keypress(10); redraw()
            assert m.long(layout['slc_state']) == 6 and saved_slices() == original_table
            # Make the virtual block device temporarily unavailable. Confirm through
            # the panel to hold the real asynchronous reader in its waiting state.
            ready_flag = 0x4461B68C
            previous_ready = m.read(ready_flag, 4)
            m.write(ready_flag, bytes(4))
            keypress(10); redraw()
            assert m.long(layout['slc_state']) == 3, 'reader never waited'
            waiting = shot(name, 'grid-wait', 'Progress window over Create Slice Grid')
            window_underlay(grid, waiting, (19, 18, 108, 44), 'Grid reading progress')
            assert waiting != grid, 'missing progress window'
            sequencer['loading'] = check_slice_trigs(m, panel, pattern, layout, 3)
            keypress(12); redraw()
            m.write(ready_flag, previous_ready)
            assert m.long(layout['slc_state']) == 0, 'NO should cancel the waiting read'
            keypress(10); keypress(10)  # reopen on SLICE EDIT, then enter
            for _ in range(8):
                redraw()
                if m.long(layout['slc_state']) == 4: break
            assert m.long(layout['slc_state']) == 4, 'editor did not open'
            editor = shot(name, 'editor', 'Slice editor')
            reference = report['slice_reference'] = {
                'footer': check_reference(editor, 'footer'),
                'linked': check_reference(editor, 'linked'),
                'opening_position': check_position(editor, 0),
            }
            turn(0, 1); redraw()
            reference['free'] = check_reference(shot(name, 'free', 'Unlinked endpoints'), 'free')
            turn(0, -1); redraw()
            check_reference(shot(name, 'linked', 'Linked endpoints'), 'linked')
            sequencer['editor'] = check_slice_trigs(m, panel, pattern, layout, 4)
            initial = m.long(layout['slc_cur'])
            keypress(15); redraw()
            selected = m.long(layout['slc_cur'])
            assert initial + 1 == selected, ('next slice', initial, selected)
            shot(name, 'select', 'Next slice')
            pcm = list(struct.iter_unpack('<hh', image[sm.DATA_OFFSET:]))
            report['slice_motion'] = check_motion(m, panel, layout, pcm, turn, redraw, shot)
            boundary = layout['slc_sl'] + 12 * selected
            original_start, original_end = struct.unpack('>II', m.read(boundary, 8))
            turn(4, 4); redraw()
            assert original_start < m.long(boundary) < original_end
            start = shot(name, 'start', 'Move start marker')
            reference['start_position'] = check_position(start, m.long(boundary))
            turn(7, -4); redraw()
            assert m.long(boundary) < m.long(boundary + 4) < original_end
            end = shot(name, 'end', 'Move end marker')
            reference['end_position'] = check_position(end, m.long(boundary + 4))
            turn(3, 1); redraw()
            controls_lit = shot(name, 'loop', 'Loop mode and the selected slice loop marker')
            strip = lambda pixels: {(x, y) for x, y in pixels if 1 <= x <= 126 and 10 <= y <= 14}
            reference['loop_position'] = check_position(controls_lit, m.long(boundary + 8))
            origin, span = (m.long(layout[k]) for k in ('slc_vis0', 'slc_visn'))
            loop_x = (reference['loop_position'] - origin) * 126 // span
            assert m.long(boundary) < reference['loop_position'] < m.long(boundary + 4)
            assert [y for y in range(24, 57) if (loop_x, y) in controls_lit] == list(range(24, 57, 2)), (
                'stopped loop point must remain visible against both waveform lanes', loop_x)
            reference['stopped_loop_column'] = loop_x
            keypress(15); redraw()
            adjacent = m.long(layout['slc_cur'])
            assert adjacent == selected + 1
            reference['adjacent_position'] = check_position(
                shot(name, 'next-loop', 'Last-edited point follows the newly selected slice'),
                m.long(layout['slc_sl'] + adjacent * 12 + 8))
            keypress(13); redraw()
            assert m.long(layout['slc_cur']) == selected
            check_position(shot(name, 'restored-loop', 'Return to the former slice'), reference['loop_position'])
            control_strip = strip(controls_lit)
            initial_span = m.long(layout['slc_visn'])
            for delta, action in ((16, 'in'), (-16, 'out')):
                turn(5, delta)
                for frame in range(5):
                    clock = m.long(0x4058E8D4)
                    m.write(0x4058E8D4, struct.pack('>I', (clock + 320) & 0xffffffff))
                    redraw()
                    pixels = shot(name, f'zoom-{action}-{frame}', 'Zoom ' + action)
                    if action == 'in' and frame in (0, 4):
                        assert (strip(pixels) == control_strip) == (frame == 4), ('zoom overview timeout', frame)
                span = m.long(layout['slc_visn'])
                assert span == (initial_span // 2 if delta > 0 else initial_span), ('zoom', action, initial_span, span)
            report['slice_structure'] = check_neighbors(m, panel, layout, keypress, turn, shot, pcm)
            keypress(12); redraw()
        if name == 'GRID':
            keypress(10); redraw()
            assert m.long(layout['slc_state']) == 5
            allocation = shot(name, 'allocate', 'Allocate slice locks')
            bounds = (9, 8, 118, 52)
            window_underlay(first, allocation, bounds, 'Allocate slice locks')
            for code, label in ((14, 'random-locks'), (11, 'linear-locks')):
                index = panel.frames()
                keypress(code)
                selected = shot(name, label, 'Change the selected lock allocation')
                assert panel.frames() > index, (label, 'no new display frame')
                for raw in panel.capture.frames[index:]:
                    window_underlay(first, oled.lit(raw), bounds, label)
                assert (selected == allocation) == (code == 11), (label, 'wrong selection highlight')
            keypress(12)
        for _ in range(6):
            turn(1, -4)  # PLAY uses a two-detent threshold in the firmware
        redraw()
        changed = shot(name, 'play', 'Play direction')
        assert first != changed, (name, 'play gesture produced no screen change')
        for encoder, delta, title in ((4, 8, 'E'), (5, -8, 'F'), (6, 8, 'G')):
            if name == 'SLICE' and encoder == 6: continue
            turn(encoder, delta); redraw()
            shot(name, title, f'Encoder {title}')
        # Compare rendered symbols at known settings independently of the panel acceleration curve.
        addresses = [sound + 20 + 2 * m.long(0x401F7F94 + 60 * rid + 4)
                     for rid, _, _ in sm.PAGES[name] if rid]
        initial_words = {a: bytes(m.read(a, 2)) for a in addresses}
        for phase in range(4):
            display_state(name, phase, sound); redraw()
            after = shot(name, f'controls-state-{phase}', 'Controlled parameter values for icon comparison')
            if phase:
                assert compare != after, (name, 'controls did not follow the parameter fixtures')
            compare = after
        for addr, data in initial_words.items(): m.write(addr, data)
        if 'scan_wait' not in report:
            # Eugene 2026-12-18, as the DT2's SourcePageView: until the sample's scan is in, the
            # strip is its centre line only (no shorter first picture). The +Drive held unready
            # the first time the page opens, so no scan can run, and the slot's length moved by 64
            # frames, so the finished scan no longer matches it (as a newly chosen sample's).
            ready_flag = 0x4461B68C
            previous_ready = m.read(ready_flag, 4)
            length_at = sm.MIRROR + 8 + 4
            previous_length = m.read(length_at, 4)
            m.write(ready_flag, bytes(4))
            m.write(length_at, struct.pack('<I', struct.unpack('<I', previous_length)[0] - 64))
            keypress(2); redraw()
            waiting = shot(name, 'wave-wait', 'Before the scan: the centre line only')
            m.write(length_at, previous_length)
            m.write(ready_flag, previous_ready)
            keypress(2); redraw(); keypress(2); redraw()   # out and back: the page with the scan in
        else:
            waiting = None
            keypress(2); redraw()
        wave = shot(name, 'wave', 'Stereo waveform page')
        if waiting is not None:
            in_strip = lambda px: {(x, y) for x, y in px if 25 <= x <= 120 and 20 <= y <= 58}
            before, after = in_strip(waiting), in_strip(wave)
            full = [y for y in range(20, 59) if sum((x, y) in before for x in range(25, 121)) >= 90]
            report['scan_wait'] = {'pixels': len(before), 'waveform_pixels': len(after), 'line_rows': full}
            assert len(full) == 1 and len(before) * 2 < len(after), ('the line before the scan', report['scan_wait'])
        assert first != wave
        region = lambda x1, x2, y1, y2: sum((x,y) in wave for x in range(x1,x2) for y in range(y1,y2))
        upper_loud, lower_quiet = region(28,44,25,37), region(28,44,41,53)
        upper_quiet, lower_loud = region(53,69,25,37), region(53,69,41,53)
        assert upper_loud > lower_quiet + 24 and lower_loud > upper_quiet + 24, (name, 'stereo lanes', upper_loud,lower_quiet,upper_quiet,lower_loud)
        if name == 'SLICE':
            # Eugene 2026-12-18: the last slice's end moved in from the sample's end gets its
            # own line on this page; only that column changes (no shading: SLCE 0 is NOTE).
            # Two slices made on the instrument (the slice area's), the second to the end.
            entry_at, area, cols = sm.MIRROR + 8, sm.MIRROR + 0x50000, sm.MIRROR + 0x5000
            saved = [m.read(a_, n_) for a_, n_ in ((entry_at, 16), (area, 24), (cols, 2))]
            entry = bytearray(saved[0])
            frames = struct.unpack_from('<I', entry, 4)[0]
            entry[13], entry[14] = 2, entry[14] | 1
            m.write(entry_at, bytes(entry))
            half = frames // 2
            m.write(area, struct.pack('<6I', 0, half, 0, half, frames, half))
            m.write(cols, bytes([0, half // (frames // 99 + 1)]))
            redraw()
            whole = shot(name, 'last-whole', 'Two slices, the last to the sample end')
            short = half + (frames - half) // 2
            m.write(area + 16, struct.pack('<I', short))
            redraw()
            ended = shot(name, 'last-end', 'The last slice ended short: its end line')
            for (a_, n_), data in zip(((entry_at, 16), (area, 24), (cols, 2)), saved):
                m.write(a_, data)
            redraw()
            col = short // (frames // 99 + 1)
            x_end = 25 + col * 95 // 99
            changed = whole ^ ended
            assert changed and {x for x, y in changed} == {x_end} and len(changed) >= 8, (
                'last slice end line', x_end, sorted({x for x, y in changed}), len(changed))
            report['last_slice_end'] = {'frames': frames, 'end': short, 'x': x_end, 'pixels': len(changed)}
            # The same from a table that came in the sample's file (the DT2's: after its frames,
            # on a word): only its starts are in RAM; the end is read once from the +Drive.
            m.write(entry_at, bytes(entry))            # the area's, both to the end: as 'whole'
            m.write(area + 16, struct.pack('<I', frames))
            m.write(cols, bytes([0, half // (frames // 99 + 1)]))
            filed = bytearray(entry)
            filed[14] &= ~1
            fb = 4 if filed[12] == 2 else 2
            t = (struct.unpack_from('<I', filed, 0)[0] - dsp.SMP_POOL_DDR + frames * fb + 3) & ~3
            table = struct.pack('<6I', 0, half, 0, half, short, half)
            grown = bytearray(image[:t].ljust(t, b'\0') + table)
            grown += bytes(-len(grown) % 512)
            image = bytes(grown)
            m.write(entry_at, bytes(filed))
            redraw(); redraw()
            from_file = shot(name, 'last-end-file', "A file's slice table: the last end's line")
            for (a_, n_), data in zip(((entry_at, 16), (area, 24), (cols, 2)), saved):
                m.write(a_, data)
            redraw()
            changed_file = whole ^ from_file
            report['last_slice_end_file'] = {'x': x_end, 'columns': sorted({x for x, y in changed_file}),
                                             'pixels': len(changed_file)}
            assert changed_file and {x for x, y in changed_file} == {x_end} and len(changed_file) >= 8, (
                "a file's last slice end line", report['last_slice_end_file'])
        turn(4, 10); redraw()
        shot(name, 'marker', 'Waveform-page encoder E')
        for phase in range(4):
            display_state(name, phase, sound); redraw()
            after = shot(name, f'wave-state-{phase}', 'Controlled parameter values for waveform comparison')
            if phase:
                assert compare != after, (name, 'waveform page did not follow the parameter fixtures')
            compare = after
        # Exercise the production playhead receiver with deterministic DSP position reports.
        packet = 0x46A20800
        voice_track = bytes(m.read(0x80005308, 4))
        m.write(0x80005308, struct.pack('>I', track))
        for tick, fraction in enumerate((1, 3, 6)):
            position = sm.POS_ONE * fraction // 8
            m.write(packet, struct.pack('>16H', position, *([sm.POS_NONE] * 15)))
            guest(layout['smp_pos_in'], packet)
            assert guest(layout['smp_playhead'], track) == position
            redraw()
            lit = shot(name, f'playhead-{tick}', 'Playback cursor from injected DSP position')
            x = 25 + position * 94 // sm.POS_ONE
            assert sum((x, y) in lit for y in range(29, 50)) >= 18, (name, 'cursor column', x)
        m.write(packet, struct.pack('>16H', *([sm.POS_NONE] * 16)))
        guest(layout['smp_pos_in'], packet)
        m.write(0x80005308, voice_track)
    assert len(m.m.faults) == faults, ('unexpected ColdFire faults', m.m.faults[faults:])
    report['read_calls'] = reads
    report['passed'] = True
    (args.out / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PASS samplerdisplay:', len(report['frames']), 'actual display frames;', ', '.join(args.machines or machines))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sections', type=Path, required=True)
    parser.add_argument('--stock-sections', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path, required=True)
    parser.add_argument('--layout', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--machines', nargs='+', choices=('ONESHOT','WERP','STRETCH','REPITCH','SLICE','GRID'),
                        help='Run a subset for investigation. The shipping gate runs all six.')
    run(parser.parse_args())
