import sys, importlib, cmp_fx
mod, cname, mid = sys.argv[1], sys.argv[2], int(sys.argv[3])
m = importlib.import_module(mod); m.EMU_NO_SM = True
for p in cmp_fx.SETS: cmp_fx.test(mid, getattr(m, cname), p)
