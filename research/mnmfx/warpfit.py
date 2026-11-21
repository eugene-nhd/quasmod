import numpy as np
from scipy import optimize
def phase_f(a, fs, deg):
    """frequency (Hz) where H=(a+z^-1)/(1+a z^-1) has phase -deg; None if past Nyquist"""
    w = np.linspace(1e-4, np.pi - 1e-4, 20000)
    z = np.exp(-1j * w)
    ph = np.unwrap(np.angle((a + z) / (1 + a * z)))
    i = np.searchsorted(-ph, np.radians(deg))
    return None if i >= len(w) else w[i] * fs / (2 * np.pi)
def err(a48, a44, fmax=16000):
    e = []
    for d in (30, 90, 150):
        f1 = phase_f(a44, 44100, d); f2 = phase_f(a48, 48000, d)
        if f1 is None or f1 > fmax: continue
        if f2 is None: return 10.0
        e.append(abs(np.log(f2 / f1)))
    return max(e) if e else 0.0
A = np.linspace(-0.99, 0.99, 67)
best = []
for a in A:
    r = optimize.minimize_scalar(lambda b: err(b, a), bounds=(-0.9999, 0.9999), method='bounded', options={'xatol': 1e-5})
    best.append(r.x)
    # the 90-degree match for comparison
t2 = np.tan(np.arctan((1 + A) / (1 - A)) / (48000 / 44100)); a90 = (t2 - 1) / (t2 + 1)
for a, b, c in list(zip(A, best, a90))[::6]:
    print(f"a44 {a:+.3f}  minmax {b:+.4f} (err {err(b, a)*100:.2f} %)   90deg {c:+.4f} (err {err(c, a)*100:.2f} %)")
np.save('warp_best.npy', np.array([A, best]))
