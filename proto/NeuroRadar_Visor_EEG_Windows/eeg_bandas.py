"""Bandas de EEG para inspección; sin dependencias externas ni uso clínico."""
from cmath import exp
from math import cos, pi, isfinite

RATE = 512
N = 2048
# Rangos nominales, sin duplicar los límites. Delta útil del TGAM1: desde 3 Hz.
BANDS = (
    ("Delta", 0.5, 4.0, "#70baff"),
    ("Theta", 4.0, 8.0, "#aa9bff"),
    ("Alfa", 8.0, 12.0, "#62e1b0"),
    ("Beta", 12.0, 30.0, "#ffc36c"),
    ("Gamma", 30.0, 100.0, "#f48ba7"),
)
_HANN = [0.5 - 0.5*cos(2*pi*i/N) for i in range(N)]
_WIN_ENERGY = sum(w*w for w in _HANN)
_REVERSE = [int(f"{i:011b}"[::-1], 2) for i in range(N)]
_STAGES = [(m, tuple(exp(-2j*pi*k/m) for k in range(m//2)))
           for m in (2**i for i in range(1, 12))]

def fft(values, inverse=False):
    x = [complex(values[i]) for i in _REVERSE]
    for m, roots in _STAGES:
        half = m//2
        for offset in range(0, N, m):
            for k, w in enumerate(roots):
                a, b = offset+k, offset+k+half
                right = x[b]*(w.conjugate() if inverse else w)
                x[a], x[b] = x[a]+right, x[a]-right
    return [v/N for v in x] if inverse else x

def analyze(values, notch=True, lower_limit=3.0):
    """Potencia integrada Hann (ADC²) y ondas filtradas del segundo central."""
    if len(values) != N or not all(isfinite(x) for x in values):
        raise ValueError("Se necesitan 2048 muestras válidas")
    mean = sum(values)/N
    spectrum = fft([(v-mean)*w for v,w in zip(values, _HANN)])
    powers, waves = {}, {}
    first, last = 3*N//8, 5*N//8
    for name, low, high, _ in BANDS:
        masked = [0j]*N
        power = 0.0
        for k in range(1, N//2):
            f = k*RATE/N
            if f < max(low, lower_limit) or (f >= high if name != "Gamma" else f > high):
                continue
            if notch and 49 <= f <= 51:
                continue
            v = spectrum[k]
            power += 2*(v.real*v.real+v.imag*v.imag)/(N*_WIN_ENERGY)
            masked[k], masked[-k] = v, v.conjugate()
        powers[name] = power
        filtered = fft(masked, inverse=True)
        waves[name] = [filtered[i].real/_HANN[i] for i in range(first,last)]
    total = sum(powers.values())
    if total < 1e-10:
        return None
    return powers, {name: 100*p/total for name,p in powers.items()}, waves
