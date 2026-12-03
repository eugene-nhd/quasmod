"""Exact, scoped UC_HOOK_CODE counts for the real-time audio ISR."""

import ctypes
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def isr_counter(uc):
    """Return start/finish operations. Preserve the Python hook on unsupported hosts."""
    from unicorn import UC_HOOK_CODE, UcError

    try:
        from unicorn.unicorn_py3.unicorn import uc_hook_h, uclib
        engine = uc._uch  # Handle of this instance of the project's Unicorn 2 binding.
        with TemporaryDirectory(prefix="dnfw-isr-") as temp:
            library = Path(temp) / "counter.so"
            source = Path(__file__).with_suffix(".c")
            link = "-dynamiclib" if sys.platform == "darwin" else "-shared"
            # Reading the source here includes its bytes in the gate's dependency trace.
            subprocess.run(["cc", "-O2", "-fPIC", link, "-x", "c", "-", "-o", str(library)],
                           input=source.read_bytes(), check=True, capture_output=True)
            callback = ctypes.CDLL(str(library)).count_instruction
    except (ImportError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Using Python ISR instruction counter ({exc})", file=sys.stderr)
        count = 0

        def tick(uc_, address, size, user):
            nonlocal count
            count += 1

        def start():
            nonlocal count
            count = 0
            return uc.hook_add(UC_HOOK_CODE, tick)

        def finish(handle):
            uc.hook_del(handle)
            return count

        return start, finish

    count = ctypes.c_uint64()

    def start():
        count.value = 0
        handle = uc_hook_h()
        # Exactly the range used by Uc.hook_add(UC_HOOK_CODE, tick).
        status = uclib.uc_hook_add(engine, ctypes.byref(handle), UC_HOOK_CODE, callback,
                                   ctypes.byref(count), ctypes.c_uint64(1), ctypes.c_uint64(0))
        if status:
            raise UcError(status)
        return handle

    def finish(handle):
        status = uclib.uc_hook_del(engine, handle)
        if status:
            raise UcError(status)
        return count.value

    return start, finish
