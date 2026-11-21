import numpy as np
from scipy import optimize
from warpfit import phase_f, err
TH = list(range(20, 171, 10))
def ls(a48, a44):
    s = 0.0; n = 0
    for d in TH:
        f1 = phase_f(a44, 44100, d)
        if f1 is None or f1 > 20000: continue
        f2 = phase_f(a48, 48000, d)
        if f2 is None: return 1e3
        s += np.log(f2 / f1) ** 2; n += 1
    return s / n if n else None
A = np.linspace(-0.995, 0.995, 81)
out = []
for a in A:
    t2 = np.tan(np.arctan((1 + a) / (1 - a)) / (48000 / 44100)); a90 = (t2 - 1) / (t2 + 1)
    if ls(a90, a) is None: out.append(a90); continue
    r = optimize.minimize_scalar(lambda b: ls(b, a), bounds=(max(-0.9999, a90 - 0.3), min(0.9999, a90 + 0.3)), method='bounded', options={'xatol': 1e-6})
    out.append(r.x)
out = np.array(out)
for a, b in list(zip(A, out))[::8]:
    print(f"a44 {a:+.3f} -> {b:+.4f}  notch err {err(b, a)*100:.2f} %")
c = np.polynomial.chebyshev.chebfit(A, out, 11); fit = np.polynomial.chebyshev.chebval(A, c)
print('fit max err', np.abs(fit - out).max())
np.save('warp_ls.npy', np.array([A, out]))
print([float(x) for x in np.polynomial.chebyshev.cheb2poly(c)])
