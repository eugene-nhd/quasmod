import sys, importlib, numpy as np, cmp_fx
def cmp(refmod, refcls, portmod, portcls, sets, blocks=900, skip=300):
    R = getattr(importlib.import_module(refmod), refcls); P = getattr(importlib.import_module(portmod), portcls)
    for p in sets:
        x = cmp_fx.sig(blocks)
        e = R().run(x, p); m = P().run(x, p)
        s = slice(skip*16, None); err = e[s]-m[s]
        print(p, 'rms ref %.4f port %.4f SNR %.1f dB' % (np.sqrt(np.mean(e[s]**2)), np.sqrt(np.mean(m[s]**2)), 10*np.log10(np.sum(e[s]**2)/max(np.sum(err**2),1e-30))))
if __name__ == '__main__':
    cmp(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], cmp_fx.SETS)
