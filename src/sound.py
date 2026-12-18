"""Original (no copyright) sound for the 3D news videos, made in code: chord pad, bass, kick, hats, riser, a hit when the
parts come apart and a whoosh + chime for each part. Timing matches templates/news3d.html video mode:
explode 1.2-3.4 s, then one part every 1.9 s from 4.2 s."""
from __future__ import annotations

import wave

import numpy as np

SR = 44100
BPM = 100
CHORDS = [(110.0, 130.8, 164.8, 220.0), (87.3, 130.8, 174.6, 220.0), (130.8, 164.8, 196.0, 261.6), (98.0, 146.8, 196.0, 246.9)]  # Am F C G


def _env(n: int, a: float, d: float) -> np.ndarray:
    t = np.arange(n) / SR
    return np.minimum(t / max(a, 1e-4), 1) * np.exp(-t / d)


def _put(buf: np.ndarray, sig: np.ndarray, t0: float) -> None:
    i = int(t0 * SR)
    if i < len(buf):
        j = min(len(buf), i + len(sig))
        buf[i:j] += sig[: j - i]


def starts(details: list[str]) -> list[float]:
    """When each part begins: same formula as the page (templates/news3d.html), 4.2 s then one slot per part."""
    out, t = [], 4.2
    for d in details:
        out.append(t); t += max(2.4, 0.6 + len(d.split()) / 3.3)
    return out


def make(dur: float, starts_: list[float], seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    beat = 60 / BPM
    # pad: a new chord every 2 beats' worth of bar (2.4 s), slow attack
    for k in range(int(dur / 2.4) + 1):
        seg = int(2.4 * SR)
        tt = np.arange(seg) / SR
        env = np.minimum(tt / 0.6, 1) * np.minimum((2.4 - tt) / 0.5, 1)
        pad = sum(np.sin(2 * np.pi * f * tt) + 0.4 * np.sin(2 * np.pi * 2 * f * tt + 1) for f in CHORDS[k % 4]) * env * 0.035
        _put(out, pad, k * 2.4)
        bt = np.arange(int(1.2 * SR)) / SR                                   # bass note on the bar
        _put(out, np.sin(2 * np.pi * CHORDS[k % 4][0] / 2 * bt) * np.exp(-bt * 2.2) * 0.28, k * 2.4)
    # hats from the start of the explosion, kick once parts begin
    hat = rng.standard_normal(int(0.05 * SR))
    hat = np.diff(hat, prepend=0) * _env(len(hat), 0.001, 0.012) * 0.05
    for i in range(int(dur / (beat / 2))):
        if i * beat / 2 >= 1.2:
            _put(out, hat, i * beat / 2)
    kt = np.arange(int(0.35 * SR)) / SR
    kick = np.sin(2 * np.pi * (45 * kt + 75 * (1 - np.exp(-kt * 22)) / 22 * 1)) * np.exp(-kt * 9) * 0.5
    for i in range(int(dur / beat)):
        if i * beat >= 4.2 and i * beat < dur - 0.8:
            _put(out, kick, i * beat)
    # riser 1.2-3.4 s: noise getting brighter and louder
    r0, r1 = int(1.2 * SR), int(3.4 * SR)
    x = rng.standard_normal(r1 - r0)
    ramp = np.linspace(0, 1, r1 - r0)
    bright = np.cumsum(x) * (1 - ramp) * 0.002 + np.diff(x, prepend=0) * ramp * 0.5
    out[r0:r1] += bright * ramp ** 2 * 0.22
    # the hit when the stack opens, then whoosh + chime per part
    ht = np.arange(int(1.2 * SR)) / SR
    _put(out, np.sin(2 * np.pi * 52 * ht) * np.exp(-ht * 3) * 0.6 + np.sin(2 * np.pi * 1318 * ht) * np.exp(-ht * 5) * 0.08, 1.2 + 2.2 - 0.02)
    for k, t0 in enumerate(starts_):
        w = np.diff(rng.standard_normal(int(0.5 * SR)), prepend=0) * np.sin(np.pi * np.linspace(0, 1, int(0.5 * SR))) ** 2 * 0.12
        _put(out, w, t0 - 0.12)
        ct = np.arange(int(0.9 * SR)) / SR
        f = [880, 987.8, 1174.7, 1318.5, 1568][k % 5]
        _put(out, (np.sin(2 * np.pi * f * ct) + 0.3 * np.sin(2 * np.pi * 2 * f * ct)) * np.exp(-ct * 6) * 0.14, t0)
    out *= np.minimum(1, (dur - t) / 0.8)                                       # fade out
    return out / max(np.abs(out).max(), 1e-6) * 0.85


def write_wav(path, sig: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((sig * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    s = make(13.0, starts(['one two three four five six'] * 3))
    assert len(s) == 13 * SR and 0.5 < np.abs(s).max() <= 0.86 and np.sqrt((s ** 2).mean()) > 0.03
    write_wav("/tmp/sound_test.wav", s)
    print("sound ok, rms", round(float(np.sqrt((s ** 2).mean())), 3))
