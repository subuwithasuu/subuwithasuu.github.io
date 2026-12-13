"""Original background music for video pins, synthesized with numpy (no samples, no
copyrighted tracks, nothing to license). Upbeat pop/lo-fi: kick, clap, hats, bass,
chord pad, a plucked arpeggio, and a whoosh + boom on every scene cut. Each recipe
gets its own key, tempo and progression (seeded by the slug).

  beat_len(seed)                         -> seconds per beat (cuts snap to this grid)
  render(seed, seconds, cuts, sr)        -> float32 mono track
  mix(voice, voice_sr, music, sr)        -> voice over music, music ducked under speech
"""
from __future__ import annotations

import random
import zlib

import numpy as np

SR = 44100
TEMPOS = [96, 100, 104, 108]
# (semitone offset from the key root, minor?) per bar
PROGRESSIONS = [
    [(0, 0), (7, 0), (9, 1), (5, 0)],      # I  V  vi IV
    [(9, 1), (5, 0), (0, 0), (7, 0)],      # vi IV I  V
    [(0, 0), (9, 1), (5, 0), (7, 0)],      # I  vi IV V
    [(0, 0), (5, 0), (9, 1), (7, 0)],      # I  IV vi V
]
KEYS_HZ = [110.0, 116.54, 123.47, 130.81, 138.59, 146.83]   # A2 .. D3


def _rng(seed: str) -> random.Random:
    return random.Random(zlib.crc32(seed.encode()))


def beat_len(seed: str) -> float:
    return 60.0 / _rng(seed).choice(TEMPOS)


def _env(n: int, decay: float, sr: int) -> np.ndarray:
    return np.exp(-np.arange(n) / (decay * sr)).astype(np.float32)


def _add(track: np.ndarray, sound: np.ndarray, at: float, sr: int, gain: float = 1.0) -> None:
    i = int(at * sr)
    if i >= len(track):
        return
    j = min(len(track), i + len(sound))
    track[i:j] += gain * sound[: j - i]


def _kick(sr):
    n = int(0.35 * sr)
    t = np.arange(n) / sr
    f = 45 + 75 * np.exp(-t / 0.03)
    return (np.sin(2 * np.pi * np.cumsum(f) / sr) * _env(n, 0.12, sr)).astype(np.float32)


def _clap(sr, rs):
    n = int(0.22 * sr)
    noise = rs.standard_normal(n).astype(np.float32)
    noise = np.diff(noise, prepend=0)                     # brighter
    body = np.sin(2 * np.pi * 190 * np.arange(n) / sr).astype(np.float32) * 0.4
    return (noise * 0.6 + body) * _env(n, 0.06, sr)


def _hat(sr, rs, open_=False):
    n = int((0.18 if open_ else 0.05) * sr)
    noise = rs.standard_normal(n).astype(np.float32)
    hp = noise - np.convolve(noise, np.ones(6) / 6, mode="same")
    return hp * _env(n, 0.05 if open_ else 0.012, sr)


def _tone(freq, dur, sr, harmonics=(1.0,), decay=None, attack=0.005):
    n = int(dur * sr)
    t = np.arange(n) / sr
    s = sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(harmonics))
    env = np.minimum(1.0, t / max(attack, 1e-4))
    env *= np.exp(-t / decay) if decay else np.minimum(1.0, (dur - t) / 0.05).clip(0, 1)
    return (s * env).astype(np.float32)


def _whoosh(sr, rs, dur=0.35):
    n = int(dur * sr)
    noise = rs.standard_normal(n).astype(np.float32)
    k = np.linspace(40, 4, n).astype(int)                 # less smoothing over time = rising pitch
    out = np.empty(n, np.float32)
    cs = np.cumsum(np.concatenate([[0], noise]))
    for i in range(n):
        a = max(0, i - k[i])
        out[i] = (cs[i + 1] - cs[a]) / (i + 1 - a)
    return out * np.linspace(0, 1, n) ** 2 * 3


def render(seed: str, seconds: float, cuts: list[float] | None = None, sr: int = SR) -> np.ndarray:
    r = _rng(seed)
    rs = np.random.default_rng(zlib.crc32(seed.encode()))
    bl = 60.0 / r.choice(TEMPOS)
    prog = r.choice(PROGRESSIONS)
    root = r.choice(KEYS_HZ)
    n = int(seconds * sr) + sr
    drums, bass, pad, arp, fx = (np.zeros(n, np.float32) for _ in range(5))
    kick, clap, hat, ohat = _kick(sr), _clap(sr, rs), _hat(sr, rs), _hat(sr, rs, True)
    beats = int(seconds / bl) + 2
    for b in range(beats):
        t = b * bl
        bar, pos = divmod(b, 4)
        semis, minor = prog[bar % len(prog)]
        f0 = root * 2 ** (semis / 12)
        third = 3 if minor else 4
        _add(drums, kick, t, sr, 0.9)
        if pos in (1, 3):
            _add(drums, clap, t, sr, 0.55)
        _add(drums, hat, t + bl / 2, sr, 0.25)
        _add(drums, hat, t, sr, 0.12)
        if pos == 3:
            _add(drums, ohat, t + bl / 2, sr, 0.2)
        # bass: root on 8ths, octave jump on the last 8th of the bar
        for e in range(2):
            fb = f0 / 2 * (2 if (pos == 3 and e == 1) else 1)
            _add(bass, _tone(fb, bl / 2 * 0.9, sr, (1, 0.5, 0.25), decay=0.18), t + e * bl / 2, sr, 0.5)
        if pos == 0:                                     # pad: triad, one bar long
            for st in (0, third, 7):
                _add(pad, _tone(f0 * 2 * 2 ** (st / 12), bl * 4, sr, (1, 0.2), attack=0.25), t, sr, 0.09)
        # arpeggio: 16ths up the chord, two octaves up
        notes = [0, third, 7, 12]
        for s in range(4):
            st = notes[(pos * 4 + s) % 4]
            _add(arp, _tone(f0 * 4 * 2 ** (st / 12), bl / 4, sr, (1, 0.3), decay=0.07), t + s * bl / 4, sr, 0.12)
    boom = _tone(55, 0.6, sr, (1,), decay=0.25)
    wh = _whoosh(sr, rs)
    for c in cuts or []:
        _add(fx, wh, c - len(wh) / sr, sr, 0.18)
        _add(fx, boom, c, sr, 0.5)
    # sidechain: everything melodic ducks briefly on each kick (the "pumping" beat feel)
    t = np.arange(n) / sr
    pump = 1 - 0.55 * np.exp(-((t % bl) / 0.09))
    music = drums + fx + (bass + pad + arp) * pump.astype(np.float32)
    fade = int(1.2 * sr)
    music[int(seconds * sr) - fade:int(seconds * sr)] *= np.linspace(1, 0, fade)
    music = music[: int(seconds * sr)]
    return np.tanh(music * 1.2).astype(np.float32) * 0.8


def mix(voice: np.ndarray, voice_sr: int, music: np.ndarray, sr: int = SR,
        music_gain: float = 0.32, duck_to: float = 0.4) -> np.ndarray:
    """Voice (resampled to sr) over the music; music drops to duck_to while someone speaks."""
    v = np.interp(np.arange(int(len(voice) * sr / voice_sr)) * voice_sr / sr,
                  np.arange(len(voice)), voice).astype(np.float32)
    n = max(len(v), len(music))
    v, m = np.pad(v, (0, n - len(v))), np.pad(music, (0, n - len(music)))
    level = np.convolve(np.abs(v), np.ones(int(0.15 * sr)) / (0.15 * sr), mode="same")
    speaking = np.clip(level / (level.max() * 0.15 + 1e-9), 0, 1)
    gain = music_gain * (1 - (1 - duck_to) * speaking)
    out = v / (np.abs(v).max() + 1e-9) * 0.9 + m * gain
    return (out / max(1.0, np.abs(out).max())).astype(np.float32)


if __name__ == "__main__":
    import sys
    m = render("test-recipe", 6.0, cuts=[2.0, 4.0])
    assert m.shape == (6 * SR,) and np.isfinite(m).all() and 0.05 < np.abs(m).max() <= 0.81, m.max()
    assert beat_len("a") in {60 / t for t in TEMPOS}
    voice = np.sin(np.linspace(0, 2000, 24000 * 3)).astype(np.float32)
    out = mix(voice, 24000, m)
    assert len(out) == 6 * SR and np.abs(out).max() <= 1.0
    if len(sys.argv) > 1:
        import soundfile as sf
        sf.write(sys.argv[1], render("demo", 20.0, cuts=[4, 8, 12, 16]), SR)
    print("beat selftest ok")
