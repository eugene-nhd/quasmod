"""Exercise default Bank A and selection-dependent file menus through physical panel events."""
from hashlib import sha256

from PIL import Image


def check_manager(machine, layout, stock, step, folder, drain):
    checks = {}
    up, down, right, left, yes, no = 11, 14, 15, 13, 10, 12

    def tap(label, code):
        return step('manager-' + label, ('tap', code))

    def marks():
        return stock.call(layout['smp_fb_mark_count'])

    def marked(count):
        return [stock.call(layout['smp_fb_marked'], k) & 1 for k in range(count)]

    def visible_highlight(snapshot):
        # Column seven is the gap between the checkmarks and file names.
        with Image.open(folder / snapshot['screen']) as frame:
            oled = frame.convert('L').resize((128, 64), Image.Resampling.NEAREST)
        return [row for row in range(7) if oled.getpixel((7, 12 + 8*row)) > 127]

    def reopen_manager(prefix):
        step(f'manager-{prefix}-picker', ('knob', 1))
        step(f'manager-{prefix}-func', ('press', 17))
        tap(prefix + '-open', yes)
        state = step(f'manager-{prefix}-func-up', ('release', 17))
        checks[prefix + ' reopens standalone SAMPLES directly'] = (
            state['browser'] == 1 and state['quick'] == 0 and state['store'] == 0xffffffff
        )
        return state

    def open_ram(prefix):
        if not machine.long(layout['smp_fb_cur']):
            tap(prefix + '-choose-ram', down)
        return tap(prefix + '-ram', yes)

    def choose(prefix, position):
        tap(prefix + '-actions', right)
        for i in range(position):
            tap(f'{prefix}-item-{i+1}', down)
        return tap(prefix + '-yes', yes)

    def edit_text():
        return bytes(machine.read(layout['nm_text'], 35)).split(b'\0', 1)[0].rstrip()

    def check_picture(image, name, boxes):
        with Image.open(folder / image['screen']) as raw:
            native = raw.convert('L').resize((128, 64), Image.Resampling.NEAREST)
            mask = native.point(lambda value: int(value > 127))
        for label, bounds, digest in boxes:
            checks[name + ' ' + label] = sha256(mask.crop(bounds).tobytes()).hexdigest() == digest

    if not machine.long(layout['smp_fb_cur']):
        tap('select-ram-store', down)
    bank = tap('bank-a-at-off', yes)
    checks['default PROJECT RAM opens 128 ordered Bank A cells'] = (
        bank['store'] == 0 and bank['cursor'] == 0 and machine.long(layout['smp_fb_bank_view']) == 1
        and stock.call(layout['smp_fb_count']) == 128
    )
    tap('off-yes', yes)
    inert = tap('off-right', right)
    checks['OFF cannot acquire marks or open file actions'] = (
        inert['browser'] == 1 and inert['menu'] == 0 and inert['cursor'] == 0 and marks() == 0
        and inert['commands'] == bank['commands']
    )
    tap('advance-first', down)
    yes_state = tap('advance-mark-a001', yes)
    checks['YES marks the highlighted RAM sample and advances one row'] = (
        yes_state['cursor'] == 2 and visible_highlight(yes_state) == [2] and marked(3) == [1, 0, 0]
    )
    step('manager-a-down', ('press', 41))
    early = step('manager-a-before-hold', ('audio-ticks', 599))
    checks['held A waits for 400 ms before selecting'] = (
        early['cursor'] == 2 and marks() == 1 and early['end_tick'] - early['start_tick'] == 599
    )
    first = step('manager-a-first-mark', ('audio-ticks', 1))
    early_repeat = step('manager-a-before-repeat', ('audio-ticks', 119))
    checks['first A hold selects one row and waits 80 ms to repeat'] = (
        first['cursor'] == early_repeat['cursor'] == 3 and marked(4) == [1, 1, 0, 0]
    )
    repeat = step('manager-a-repeat', ('audio-ticks', 1))
    step('manager-a-up', ('release', 41))
    released = step('manager-a-remains-up', ('audio-ticks', 121))
    checks['A release stops repeated selection immediately'] = (
        repeat['cursor'] == released['cursor'] == 4 and marked(5) == [1, 1, 1, 0, 0]
    )
    clicked = tap('a-short-click', 41)
    checks['short A click marks exactly one sample'] = clicked['cursor'] == 5 and marked(5) == [1, 1, 1, 1, 0]
    # Stock suppresses encoder movement for 39 panel ticks after a click
    # (0x4011fc64). Start the separate paging gesture after that interval.
    step('manager-between-a-gestures', ('panel-ticks', 40))
    step('manager-a-page-down', ('press', 41))
    paged = step('manager-a-page-turn', ('knob-a', 1))
    step('manager-a-page-hold', ('audio-ticks', 600))
    page_up = step('manager-a-page-release', ('release', 41))
    checks['pushed A turn pages without marking on hold or release'] = (
        paged['cursor'] == page_up['cursor'] == 12 and marks() == 4
    )
    tap('a-return-stores', no)
    reopened_bank = open_ram('reenter-bank')
    # The probe loaded A013 earlier. Two seven-row pages reach empty A014.
    step('manager-bank-hold-func', ('press', 17))
    tap('bank-page-down-one', down)
    tap('bank-page-down-two', down)
    step('manager-bank-release-func', ('release', 17))
    tap('empty-yes', yes)
    blank = tap('empty-right', right)
    checks['empty A014 remains at its actual position and cannot act as a file'] = (
        blank['cursor'] == 14 and blank['menu'] == 0 and marks() == 0
        and blank['commands'] == reopened_bank['commands']
    )
    step('manager-bank-hold-func-up', ('press', 17))
    tap('bank-page-up-one', up)
    tap('bank-page-up-two', up)
    step('manager-bank-release-func-up', ('release', 17))
    for i in range(1, 5):
        tap(f'bank-row-{i}', down)
    tap('mark-a004', yes)
    tap('mark-a005', yes)
    ram_menu = tap('marked-ram-right', right)
    checks['A004 and A005 mark exactly the fourth and fifth pool entries'] = (
        ram_menu['menu'] == 1 and ram_menu['cursor'] == 6 and marks() == 2
        and [stock.call(layout['smp_fb_marked'], k) & 1 for k in range(6)] == [0, 0, 0, 1, 1, 0]
    )
    for i in range(3):
        unload = tap(f'ram-action-{i+1}', down)
    armed = tap('request-unload', yes)
    checks['UNLOAD is the fourth marked RAM action and asks first'] = (
        unload['action_cursor'] == 3 and armed['menu'] == 2 and marks() == 2
    )
    tap('cancel-unload', no)
    tap('ram-right-again', right)
    tap('ram-select-unused', down)
    tap('ram-deselect', down)
    cleared = tap('ram-deselect-all', yes)
    checks['third marked RAM action deselects all and leaves samples intact'] = (
        cleared['menu'] == 0 and marks() == 0 and cleared['pool_count'] == bank['pool_count']
    )
    root = tap('bank-back', no)
    checks['NO returns flat RAM to the two stores'] = root['store'] == 0xffffffff and root['browser'] == 1
    for operation, position in (('rename', 5), ('load', 4)):
        prefix = 'single-ram-' + operation
        open_ram(prefix)
        for i in range(5):
            tap(f'{prefix}-row-{i+1}', down)
        tap(prefix + '-mark-a005', yes)
        tap(prefix + '-back-a005', up)
        tap(prefix + '-hover-a004', up)
        result = choose(prefix, position)
        if operation == 'rename':
            checks['RAM RENAME opens marked A005 while A004 is highlighted'] = (
                machine.long(layout['trim_slot']) == 4 and edit_text() == b'PC TRUNK'
            )
            tap(prefix + '-cancel', no)
        else:
            checks['RAM LOAD TO TRK assigns marked A005 while A004 is highlighted'] = (
                result['base'] == 5 and result['browser'] == 0
            )
        root = reopen_manager(prefix)
    if root['cursor']:
        tap('select-drive-store', up)
    drive = tap('drive-root', yes)
    folder_click = tap('drive-folder-a', 41)
    checks['A on a +Drive folder leaves the folder and file marks alone'] = (
        folder_click['folder'] == drive['folder'] and folder_click['cursor'] == drive['cursor'] and marks() == 0
    )
    tap('incoming', yes)
    for i in range(3):
        moved = tap(f'drive-mark-{i}', yes)
        checks[f'+Drive YES {i+1} advances and retains preceding marks'] = (
            moved['cursor'] == i+1 and visible_highlight(moved) == [i+1]
            and marked(5) == [int(k <= i) for k in range(5)]
        )
    tap('drive-up-two', up)
    tap('drive-up-one', up)
    tap('drive-first', up)
    drive_menu = tap('marked-drive-right', right)
    checks['three +Drive samples remain marked when the cursor returns to file one'] = (
        drive_menu['menu'] == 1 and drive_menu['cursor'] == 0 and marks() == 3
    )
    tap('drive-select-all', down)
    tap('drive-deselect', down)
    cleared = tap('drive-deselect-all', yes)
    checks['third marked +Drive action deselects all without a load'] = (
        cleared['menu'] == 0 and marks() == 0 and cleared['loaded'] == drive['loaded']
    )
    tap('single-drive-mark-tamb', yes)
    choose('single-drive-rename', 5)
    checks['Drive RENAME opens marked Tamb while NEW LOOP is highlighted'] = edit_text() == b'TAMB'
    tap('single-drive-cancel-rename', no)
    assigned = choose('single-drive-load', 1)
    checks['Drive LOAD TO TRK assigns marked Tamb A007 while NEW LOOP A013 is highlighted'] = (
        assigned['base'] == 7 and assigned['cursor'] == 1 and assigned['loaded'] == drive['loaded']
    )
    # Mark two new files, skip an unselected file between them, and execute
    # LOAD TO PROJECT while hovering the unselected file.
    tap('batch-unmark-return', up)
    tap('batch-unmark-tamb', yes)
    tap('batch-first', down)
    tap('batch-mark-first', yes)
    tap('batch-second', down)
    tap('batch-mark-second', yes)
    tap('batch-hover-skipped', up)
    checks['two nonadjacent files marked with the cursor on an unmarked file'] = (
        marks() == 2 and [stock.call(layout['smp_fb_marked'], k) & 1 for k in range(5)] == [0,0,1,0,1]
    )
    choose('batch-load-to-project', 0)
    peer, periods = drain(machine, layout, stock)
    batch = step('manager-batch-loaded')
    checks['batch import preserves the track and clears both accepted marks'] = (
        marks() == 0 and batch['base'] == 7 and batch['browser'] == 1
        and batch['loaded'] == drive['loaded'] + 2 and batch['pool_count'] == 15
    )
    from dnfw.sampler import machines as sm
    from struct import unpack
    for index, first, frames in ((13, bytes((19,59)),192), (14,bytes((21,57)),256)):
        addr, count = unpack('<II', machine.read(sm.MIRROR+8+16*index,8))
        start = (addr-0x84000000)//4
        words = [peer.get(start+i) for i in range(frames//2)]
        checks[f'marked A{index+1:03} PCM reaches the audio link intact'] = (
            periods > 0 and count == frames and words == [int.from_bytes(first*2, 'little')]*(frames//2)
        )
    tap('last-file', down)
    step('manager-last-file-hold', ('press', 41))
    step('manager-last-file-marked', ('audio-ticks', 600))
    step('manager-last-file-still-held', ('audio-ticks', 360))
    end = step('manager-last-file-release', ('release', 41))
    checks['A hold at the final file marks it once and never wraps'] = (
        end['cursor'] == 4 and marked(5) == [0, 0, 0, 0, 1]
    )
    tap('last-file-back', up)
    step('manager-mixed-hold', ('press', 41))
    step('manager-mixed-first', ('audio-ticks', 600))
    step('manager-mixed-second', ('audio-ticks', 120))
    mixed = step('manager-mixed-release', ('release', 41))
    checks['holding A across an already marked file preserves its checkmark'] = (
        mixed['cursor'] == 4 and marked(5) == [0, 0, 0, 1, 1]
    )
    tap('drive-leave-folder', no)
    tap('drive-leave-store', no)

    # Figure-derived local masks exclude instrument names, sample content and the
    # additional PREVIEW action. Pages with different layout cannot pass
    # on their text alone when their strip geometry is wrong.
    check_picture(bank, 'Bank A', BANK_FIGURE)
    check_picture(unload, 'marked RAM', RAM_FIGURE)
    check_picture(drive_menu, 'marked +Drive', DRIVE_FIGURE)
    return checks


BANK_FIGURE = (
    ("inverted title strip", (0, 0, 128, 7), "9695fb8a370193b865e123b2c29486254b94a905a395ac3c57f71ff58cc6de49"),
    ("OFF row number and label", (8, 8, 36, 14), "89fbe1d69e52633f5b957517ef433cd5afd5c2e89c690bb237f8c84e5f23bcef"),
)
RAM_FIGURE = (
    ("selected UNLOAD label", (63, 24, 88, 31), "3b12ebc68e543853a097792aae118627e38c14d21407d96c52585c07468be8e5"),
)
DRIVE_FIGURE = (
    ("MOVE SELECTED and DELETE labels", (63, 24, 107, 39), "6de26251b1df10a5fe71268bb411dd0519f5bc53da2fc9549d78f96642db5c07"),
)
