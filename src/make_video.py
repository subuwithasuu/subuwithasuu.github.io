"""Render a vertical recipe video pin (1080x1920) - no GPU, no paid tools.

Photos with beat-synced motion (pans, push/pull, a zoom punch on every beat, whip-slide
cuts on the beat), bouncing caption cards (Pillow), a progress bar, Kokoro narration over
an original synthesized beat (beat.py, ducked under the voice). Frames are piped straight
into ffmpeg. Runs on a free GitHub Actions runner.
"""
from __future__ import annotations

import os
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from common import BUILD, ROOT, load_config, log, read_json
from make_pin import font, hex2rgb, site_label, wrap_fit

GAP = 0.35          # silence between narration lines (s)
TAIL = 0.6          # hold at the end (s)


def kokoro():
    from kokoro_onnx import Kokoro
    for d in (os.environ.get("KOKORO_DIR"), str(ROOT / "models"), os.path.expanduser("~/tools/kokoro")):
        if d and Path(d, "kokoro-v1.0.onnx").exists():
            return Kokoro(str(Path(d, "kokoro-v1.0.onnx")), str(Path(d, "voices-v1.0.bin")))
    raise RuntimeError("Kokoro model files not found (run scripts/fetch_assets.sh)")


def narrate(cfg: dict, lines: list[str], out_wav: Path, beat: float | None = None) -> list[float]:
    """Speak each line; return each segment's duration (line + gap). With `beat`, every
    segment is padded to a whole number of beats (min 2) so scene cuts land on the beat."""
    k = kokoro()
    v = cfg["video"]
    chunks, durs, sr = [], [], 24000
    for i, text in enumerate(lines):
        samples, sr = k.create(text, voice=v["voice"], speed=v["speed"], lang="en-us")
        pad = TAIL if i == len(lines) - 1 else GAP
        if beat:
            lead_in = 0.25 if i == 0 else 0
            total = len(samples) / sr + pad + lead_in
            pad += max(2, int(np.ceil(total / beat))) * beat - total
        chunks.append(np.concatenate([samples, np.zeros(int(sr * pad), dtype=samples.dtype)]))
        durs.append(len(samples) / sr + pad)
    lead = np.zeros(int(sr * 0.25), dtype=chunks[0].dtype)
    durs[0] += 0.25
    sf.write(out_wav, np.concatenate([lead, *chunks]), sr)
    return durs


def caption_overlay(W, H, text, pal, *, big=False, badge=None, footer=None) -> Image.Image:
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # soft gradient at the bottom for legibility
    grad = Image.new("L", (1, H), 0)
    for y in range(H):
        grad.putpixel((0, y), int(150 * max(0, (y - H * 0.45) / (H * 0.55)) ** 1.6))
    ov.paste(Image.new("RGBA", (W, H), (0, 0, 0, 255)), (0, 0), grad.resize((W, H)))
    d = ImageDraw.Draw(ov)
    box_w = W - 140
    fname = "title" if big else "body"
    tf, lines, lh = wrap_fit(d, text, fname, box_w - 80, 520, start=104 if big else 66, min_size=44,
                             max_lines=4 if big else 5, spacing=1.12)
    th = lh * (len(lines) - 1) + tf.getbbox("Hg")[3]
    bh = th + 90 + (70 if badge else 0)
    cy = int(H * (0.52 if big else 0.66))
    x0, y0 = (W - box_w) // 2, cy - bh // 2
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 16, x0 + box_w, y0 + bh + 16), 34, fill=(0, 0, 0, 110))
    ov.alpha_composite(sh.filter(ImageFilter.GaussianBlur(20)))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle((x0, y0, x0 + box_w, y0 + bh), 34, fill=hex2rgb(pal["box"]) + (245,))
    y = y0 + 45
    if badge:
        bf = font("caps", 34)
        bw = d.textlength(badge, font=bf) + 50
        d.rounded_rectangle((W / 2 - bw / 2, y - 6, W / 2 + bw / 2, y + 50), 28, fill=hex2rgb(pal["accent"]))
        d.text((W / 2 - d.textlength(badge, font=bf) / 2, y + 2), badge, font=bf, fill=(255, 255, 255))
        y += 70
    for ln in lines:
        d.text((W / 2 - d.textlength(ln, font=tf) / 2, y), ln, font=tf, fill=hex2rgb(pal["text"]))
        y += lh
    if footer:
        ff = font("caps", 40)
        d.text((W / 2 - d.textlength(footer, font=ff) / 2, H * 0.80), footer, font=ff, fill=(255, 255, 255))
    return ov


def render_video(cfg: dict, recipe: dict, photo_paths: list[Path], out: Path,
                 seed: str | None = None, variant: int = 0) -> Path:
    v = cfg["video"]
    W, H, FPS = v["width"], v["height"], v["fps"]
    pals = cfg["pin_design"]["palettes"]
    seed = seed or recipe["slug"]                # same recipe, new seed -> new look, music, palette
    pal = pals[zlib.crc32(seed.encode()) % len(pals)]
    vs = recipe["video_script"]
    steps = vs["steps_short"][: v["max_steps_shown"]]
    spoken = [vs["hook"], *steps, vs["outro"]]
    work = BUILD / "video" / recipe["slug"]
    work.mkdir(parents=True, exist_ok=True)
    import beat
    voice_wav, wav = work / "voice.wav", work / "mix.wav"
    bl = beat.beat_len(seed)
    durs = narrate(cfg, spoken, voice_wav, beat=bl)
    cuts = list(np.cumsum(durs)[:-1])
    voice, vsr = sf.read(voice_wav, dtype="float32")
    music = beat.render(seed, sum(durs), cuts)
    sf.write(wav, beat.mix(voice, vsr, music), beat.SR)

    label = site_label(cfg)
    overlays = [caption_overlay(W, H, recipe["pin_variants"][variant % len(recipe["pin_variants"])]["overlay"], pal, big=True,
                                badge=(f"{recipe['protein_g']}G PROTEIN • {recipe['total_minutes']} MIN"
                                       if recipe.get("protein_g") else f"{recipe['total_minutes']} MIN RECIPE"))]
    for i, s in enumerate(steps, 1):
        overlays.append(caption_overlay(W, H, s, pal, badge=f"STEP {i}"))
    overlays.append(caption_overlay(W, H, "Full recipe + tips", pal, big=True, badge="SAVE THIS PIN",
                                    footer=label.upper()))

    # oversize each photo once; motion = cropping a moving window out of it
    zoom = 1.18
    bases = []
    for i in range(len(overlays)):
        im = Image.open(photo_paths[i % len(photo_paths)])
        bases.append(ImageOps.fit(im.convert("RGB"), (int(W * zoom), int(H * zoom)), Image.LANCZOS))

    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(wav), "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    moves = ["in", "pan_l", "out", "pan_r", "up", "in", "down", "out"]
    rot = zlib.crc32(seed.encode()) % len(moves)
    accent = hex2rgb(pal["accent"])
    whip = int(FPS * 0.18)                      # slide-in cut length
    total, t0 = sum(durs), 0.0
    prev_last = None
    for seg, (base, ov, dur) in enumerate(zip(bases, overlays, durs)):
        n = max(1, int(round(dur * FPS)))
        move = moves[(seg + rot) % len(moves)]
        for f in range(n):
            t = f / max(1, n - 1)
            e = t * t * (3 - 2 * t)                                  # smoothstep
            since_beat = ((t0 + f / FPS) % bl)
            punch = 1 + 0.035 * np.exp(-since_beat / 0.11)          # zoom kick on every beat
            z = {"in": 1 + 0.12 * e, "out": 1.12 - 0.12 * e}.get(move, 1.08) * punch
            cw, ch = int(base.width / z), int(base.height / z)
            fx = {"pan_l": 1 - e, "pan_r": e}.get(move, 0.5)
            fy = {"up": 1 - e, "down": e}.get(move, 0.5)
            x0, y0 = int((base.width - cw) * fx), int((base.height - ch) * fy)
            frame = base.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR).convert("RGBA")
            # caption: pops in with a small overshoot bounce over the first ~0.3 s
            ct = f / FPS
            if ct < 0.3:
                k = ct / 0.3
                sc = 0.82 + 0.18 * (1 - (1 - k) ** 3) + 0.06 * np.sin(np.pi * k)
                o = ov.resize((int(W * sc), int(H * sc)), Image.BILINEAR)
                o.putalpha(o.getchannel("A").point(lambda p, a=min(1.0, k * 2): int(p * a)))
                layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                layer.alpha_composite(o, ((W - o.width) // 2, (H - o.height) // 2))
                frame.alpha_composite(layer)
            else:
                frame.alpha_composite(ov)
            frame = frame.convert("RGB")
            if prev_last is not None and f < whip:                  # whip-slide cut on the beat
                k = f / whip
                k = 1 - (1 - k) ** 3
                comp = Image.new("RGB", (W, H))
                comp.paste(prev_last, (int(-W * k), 0))
                comp.paste(frame, (int(W * (1 - k)), 0))
                frame = comp
            d = ImageDraw.Draw(frame)                                # progress bar
            d.rectangle((0, 0, int(W * (t0 + f / FPS) / total), 12), fill=accent)
            proc.stdin.write(frame.tobytes())
            if f == n - 1:
                prev_last = frame
        t0 += n / FPS
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    log(f"video -> {out} ({sum(durs):.1f}s)")
    return out


def render_for_recipe(cfg: dict, recipe: dict, seed: str | None = None, variant: int = 0) -> Path:
    import pexels
    from common import STATE_DIR
    bad = {k for k, ok in read_json(STATE_DIR / "photo_checks.json", {}).items() if not ok}
    photos = [p for p in recipe["photos"] if str(p["id"]) not in bad] or recipe["photos"]  # wrong-dish photos out
    if seed:                                     # rotate photo order per video
        k = zlib.crc32(seed.encode()) % len(photos)
        photos = photos[k:] + photos[:k]
    paths = [pexels.download(p, width=1400) for p in photos[:6]]
    return render_video(cfg, recipe, paths, BUILD / "videos" / f"{seed or recipe['slug']}.mp4", seed, variant)


if __name__ == "__main__":
    cfg = load_config()
    r = read_json(Path(sys.argv[1]), None)
    print(render_for_recipe(cfg, r))
