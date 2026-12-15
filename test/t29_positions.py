"""Check the editor's compiled position mapping. A CUDA driver is optional.

Each row contains every possible position word, including the no-voice
sentinel. The reference uses a single 64-bit product on either backend.
"""
import ctypes as c
import os
import sys

PTX = b"""
.version 7.0
.target sm_52
.address_size 64
.visible .entry verify(.param .u64 actual, .param .u64 lengths, .param .u64 failures)
{
 .reg .b32 %r<16>;
 .reg .b64 %a<12>;
 .reg .pred %p<2>;
 ld.param.u64 %a0,[actual];
 ld.param.u64 %a1,[lengths];
 ld.param.u64 %a2,[failures];
 mov.u32 %r0,%ctaid.x;
 mov.u32 %r1,%tid.x;
 mad.lo.u32 %r2,%r0,256,%r1;
 shr.u32 %r3,%r2,16;
 and.b32 %r4,%r2,65535;
 mul.wide.u32 %a3,%r3,4;
 add.u64 %a4,%a1,%a3;
 ld.global.u32 %r5,[%a4];
 mul.wide.u32 %a5,%r4,%r5;
 add.u64 %a6,%a5,32767;
 div.u64 %a7,%a6,65534;
 cvt.u32.u64 %r6,%a7;
 sub.u32 %r7,%r5,1;
 min.u32 %r8,%r6,%r7;
 setp.eq.u32 %p0,%r4,65535;
 selp.u32 %r9,0xffffffff,%r8,%p0;
 mul.wide.u32 %a8,%r2,4;
 add.u64 %a9,%a0,%a8;
 ld.global.u32 %r10,[%a9];
 setp.ne.u32 %p1,%r10,%r9;
 @%p1 atom.global.add.u32 %r11,[%a2],1;
 ret;
}
"""
ROWS = 32
Word = c.c_uint32
Ptr = c.c_void_p

def driver():
    for name in ("libcuda.so.1", "/usr/lib/wsl/lib/libcuda.so.1"):
        try:
            lib = c.CDLL(name)
        except OSError:
            continue
        count = c.c_int()
        if lib.cuInit(0) == 0 and lib.cuDeviceGetCount(c.byref(count)) == 0 and count.value:
            return lib
    return None

def verify_cuda(lib, data, lengths):
    def call(name, *args):
        rc = getattr(lib, name)(*args)
        if rc:
            raise RuntimeError(f"{name} returned CUDA driver error {rc}")
    ctx, module, kernel = Ptr(), Ptr(), Ptr()
    call("cuCtxCreate_v2", c.byref(ctx), 0, 0)
    try:
        call("cuModuleLoadData", c.byref(module), c.c_char_p(PTX))
        call("cuModuleGetFunction", c.byref(kernel), module, c.c_char_p(b"verify"))
        bad = Word()
        args = (data, lengths, bad)
        device = [c.c_uint64() for _ in args]
        for dst, src in zip(device, args):
            call("cuMemAlloc_v2", c.byref(dst), c.c_size_t(c.sizeof(src)))
        params = (Ptr * 3)(*[c.addressof(d) for d in device])
        def compare():
            bad.value = 0
            for dst, src in zip(device, args):
                call("cuMemcpyHtoD_v2", dst, c.byref(src), c.c_size_t(c.sizeof(src)))
            call("cuLaunchKernel", kernel, ROWS*256,1,1,256,1,1,0,None,params,None)
            call("cuMemcpyDtoH_v2", c.byref(bad), device[2], c.c_size_t(4))
            return bad.value
        yield compare
    finally:
        call("cuCtxDestroy_v2", ctx)

def main():
    host = c.CDLL(sys.argv[1])
    lengths, data = (Word * ROWS)(), (Word * (65536 * ROWS))()
    lib = driver() if os.environ.get("DNFW_CURSOR_DEVICE", "auto") != "cpu" else None
    if lib:
        context = verify_cuda(lib, data, lengths)
        compare = next(context)
    else:
        def compare():
            return host.reference(data, lengths, ROWS)
    try:
        # From short slices to 40 seconds at 48 kHz, including 16-bit and
        # sector boundaries, and offsets near the maximum mono pool.
        sizes = [base+delta for base in (129, 8192, 65534, 1920000, 960000, 33554432, 67108736, 131068)
                 for delta in range(-64,64)]
        for start in range(0,len(sizes),ROWS):
            lengths[:] = sizes[start:start+ROWS]
            host.positions(data, lengths, ROWS)
            errors = compare()
            if errors:
                raise ValueError(f"{errors} mismatches at length batch {start}")
            if not start:
                data[65535] ^= 1
                if compare() != 1:
                    raise ValueError("missed deliberately corrupted position")
        print("PASS", "CUDA" if lib else "CPU", len(sizes)*65536, "cursor conversions plus negative control")
    finally:
        if lib:
            context.close()

if __name__ == "__main__":
    main()
