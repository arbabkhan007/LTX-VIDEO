#!/usr/bin/env python3
"""Build a 30-second 4K tournament trailer from the supplied project assets.

The render is self-contained: it creates a bespoke instrumental score, composes
animated title cards over the scene artwork, and muxes the approved voiceover.
Run with the repo virtual environment created for this render:

    .venv/bin/python tools/build_cricket_promo.py
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
OUT = ROOT / "deliverables"
OUT.mkdir(exist_ok=True)

WIDTH, HEIGHT, FPS, DURATION = 3840, 2160, 30, 30
FRAME_COUNT = FPS * DURATION
FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
FONT_REGULAR = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


@dataclass(frozen=True)
class Shot:
    key: str
    asset: str
    start: float
    end: float
    pan_from: tuple[int, int]
    pan_to: tuple[int, int]


# Each shot extends by 0.4s into the next one so transitions preserve the
# requested editorial timing (0–5, 5–11, 11–17, 17–23, 23–30).
SHOTS = (
    Shot("opening", "opening_stadium.png", 0.0, 5.4, (410, 210), (150, 125)),
    Shot("falcon", "falcon_strikers.png", 5.0, 11.4, (330, 150), (75, 255)),
    Shot("lion", "lion_kings.png", 11.0, 17.4, (85, 195), (405, 115)),
    Shot("dolphin", "dolphin_warriors.png", 17.0, 23.4, (330, 135), (85, 250)),
    Shot("highlights", "cricket_highlights.png", 23.0, 25.9, (275, 145), (85, 235)),
    Shot("trophy", "finale_trophy.png", 25.5, 30.0, (360, 155), (125, 235)),
)
TRANSITIONS = ((5.0, 0, 1), (11.0, 1, 2), (17.0, 2, 3), (23.0, 3, 4), (25.5, 4, 5))
TRANSITION_DURATION = 0.4


@lru_cache(maxsize=None)
def get_font(size: int, regular: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_REGULAR if regular else FONT
    return ImageFont.truetype(str(path), size=size)


def faded_alpha(t: float, start: float, end: float, fade_in: float = 0.18, fade_out: float = 0.18) -> float:
    if t < start or t > end:
        return 0.0
    value = min(1.0, (t - start) / fade_in if fade_in else 1.0)
    value = min(value, (end - t) / fade_out if fade_out else 1.0)
    return max(0.0, value)


def with_alpha(color: tuple[int, int, int], alpha: float) -> tuple[int, int, int, int]:
    return (*color, max(0, min(255, round(alpha))))


def render_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    size: int,
    color: tuple[int, int, int],
    alpha: float,
    *,
    anchor: str = "la",
    regular: bool = False,
    stroke: int | None = None,
) -> None:
    if alpha <= 0:
        return
    font = get_font(size, regular)
    a = round(255 * alpha)
    shadow = max(3, (stroke if stroke is not None else max(2, size // 34)))
    # A restrained black shadow keeps type crisp over the energetic photography.
    draw.text(
        (pos[0] + shadow, pos[1] + shadow),
        text,
        font=font,
        anchor=anchor,
        fill=(0, 0, 0, round(a * 0.82)),
        stroke_width=shadow,
        stroke_fill=(0, 0, 0, round(a * 0.55)),
    )
    draw.text(
        pos,
        text,
        font=font,
        anchor=anchor,
        fill=with_alpha(color, a),
        stroke_width=stroke if stroke is not None else max(2, size // 42),
        stroke_fill=(0, 0, 0, round(a * 0.72)),
    )


def panel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], accent: tuple[int, int, int], alpha: float) -> None:
    if alpha <= 0:
        return
    x1, y1, x2, y2 = box
    a = 255 * alpha
    draw.rounded_rectangle(box, radius=22, fill=(3, 9, 17, round(a * 0.72)), outline=with_alpha(accent, a * 0.78), width=5)
    draw.rectangle((x1, y1, x1 + 40, y2), fill=with_alpha(accent, a))
    draw.rectangle((x1 + 40, y1, x2, y1 + 8), fill=with_alpha(accent, a * 0.7))


def intro_overlay(frame: Image.Image, t: float) -> None:
    alpha = faded_alpha(t, 0.35, 4.96, 0.35, 0.24)
    if alpha <= 0:
        return
    draw = ImageDraw.Draw(frame, "RGBA")
    draw.rounded_rectangle((130, 630, 2510, 1645), radius=28, fill=(2, 9, 18, round(172 * alpha)), outline=(227, 178, 62, round(185 * alpha)), width=4)
    draw.rectangle((130, 630, 174, 1645), fill=(230, 179, 55, round(255 * alpha)))
    render_text(draw, (235, 745), "THE EDUCATORS ABDALI CAMPUS", 78, (249, 249, 245), alpha)
    render_text(draw, (239, 870), "PRESENTS", 49, (231, 186, 71), alpha, regular=True)
    render_text(draw, (235, 1022), "INTER-HOUSE", 151, (255, 255, 255), alpha)
    render_text(draw, (238, 1200), "CRICKET TOURNAMENT", 117, (255, 255, 255), alpha)
    render_text(draw, (240, 1395), "2026", 184, (230, 184, 64), alpha)


def team_overlay(
    frame: Image.Image,
    t: float,
    start: float,
    end: float,
    title: str,
    captain: str,
    grade: str,
    accent: tuple[int, int, int],
) -> None:
    alpha = faded_alpha(t, start, end, 0.2, 0.24)
    if alpha <= 0:
        return
    draw = ImageDraw.Draw(frame, "RGBA")
    panel(draw, (120, 1370, 2360, 2010), accent, alpha)
    render_text(draw, (235, 1460), title, 133, (255, 255, 255), alpha)
    render_text(draw, (239, 1650), f"CAPTAIN: {captain}", 63, (242, 242, 240), alpha, regular=True)
    render_text(draw, (239, 1785), grade, 83, accent, alpha)


def finale_overlay(frame: Image.Image, t: float) -> None:
    # Event information arrives in a quick, readable sequence during the trophy reveal.
    if t < 25.50:
        return
    draw = ImageDraw.Draw(frame, "RGBA")
    base_alpha = faded_alpha(t, 25.50, 30.0, 0.18, 0.0)
    draw.rectangle((0, 1480, WIDTH, HEIGHT), fill=(2, 8, 17, round(188 * base_alpha)))
    draw.rectangle((0, 1480, WIDTH, 1492), fill=(228, 177, 50, round(255 * base_alpha)))
    render_text(draw, (WIDTH // 2, 1570), "30 DECEMBER 2026 | WEDNESDAY", 69, (236, 188, 66), faded_alpha(t, 25.55, 30.0, 0.14, 0.0), anchor="ma")
    render_text(draw, (WIDTH // 2, 1682), "SAEED SPORTS CITY", 89, (255, 255, 255), faded_alpha(t, 25.82, 30.0, 0.14, 0.0), anchor="ma")
    render_text(draw, (WIDTH // 2, 1808), "THE EDUCATORS ABDALI CAMPUS", 59, (235, 235, 232), faded_alpha(t, 26.10, 30.0, 0.14, 0.0), anchor="ma", regular=True)
    render_text(draw, (WIDTH // 2, 1930), "THREE TEAMS. ONE DREAM. ONE CHAMPION!", 60, (232, 183, 57), faded_alpha(t, 26.52, 30.0, 0.14, 0.0), anchor="ma")
    render_text(draw, (WIDTH // 2, 2040), "LET THE GAME BEGIN!", 88, (255, 255, 255), faded_alpha(t, 27.10, 30.0, 0.14, 0.0), anchor="ma")


def overlays(frame: Image.Image, t: float) -> Image.Image:
    # A subtle letterbox edge frames the ad without taking away title-safe area.
    draw = ImageDraw.Draw(frame, "RGBA")
    draw.rectangle((0, 0, WIDTH, 28), fill=(0, 0, 0, 65))
    draw.rectangle((0, HEIGHT - 24, WIDTH, HEIGHT), fill=(0, 0, 0, 75))
    intro_overlay(frame, t)
    team_overlay(frame, t, 5.36, 10.78, "FALCON STRIKERS", "MUHAMMAD ARBAB KHAN", "GRADE 8", (244, 199, 35))
    team_overlay(frame, t, 11.36, 16.78, "LION KINGS", "AMER RASHEED", "GRADES 9 & 10", (231, 55, 47))
    team_overlay(frame, t, 17.36, 22.78, "DOLPHIN WARRIORS", "RASHID ASHIQ", "GRADE 7", (47, 191, 135))
    finale_overlay(frame, t)
    return frame


def load_shots() -> tuple[Image.Image, ...]:
    # Slightly oversized stills make the lateral camera movement look like a drone push.
    canvas_size = (4608, 2592)
    images: list[Image.Image] = []
    for shot in SHOTS:
        src = Image.open(ASSETS / shot.asset).convert("RGB")
        images.append(src.resize(canvas_size, Image.Resampling.LANCZOS))
    return tuple(images)


def crop_shot(image: Image.Image, shot: Shot, t: float) -> Image.Image:
    duration = shot.end - shot.start
    progress = max(0.0, min(1.0, (t - shot.start) / duration))
    # Ease-in/out so the faux camera move accelerates naturally.
    eased = 0.5 - 0.5 * math.cos(progress * math.pi)
    x = round(shot.pan_from[0] + (shot.pan_to[0] - shot.pan_from[0]) * eased)
    y = round(shot.pan_from[1] + (shot.pan_to[1] - shot.pan_from[1]) * eased)
    x = max(0, min(image.width - WIDTH, x))
    y = max(0, min(image.height - HEIGHT, y))
    return image.crop((x, y, x + WIDTH, y + HEIGHT))


def make_frame(images: tuple[Image.Image, ...], t: float) -> Image.Image:
    for transition_start, previous, current in TRANSITIONS:
        if transition_start <= t < transition_start + TRANSITION_DURATION:
            a = crop_shot(images[previous], SHOTS[previous], t)
            b = crop_shot(images[current], SHOTS[current], t)
            frame = Image.blend(a, b, (t - transition_start) / TRANSITION_DURATION)
            return overlays(frame, t)
    current = max(index for index, shot in enumerate(SHOTS) if shot.start <= t)
    return overlays(crop_shot(images[current], SHOTS[current], t), t)


def add_stereo(mix: np.ndarray, start: float, signal: np.ndarray, pan: float = 0.0) -> None:
    offset = int(start * 48_000)
    end = min(mix.shape[0], offset + signal.shape[0])
    if offset >= mix.shape[0] or end <= offset:
        return
    # Pan in the gentle 20%-80% range: the score stays centred under speech.
    left = math.sqrt((1.0 - pan) * 0.5)
    right = math.sqrt((1.0 + pan) * 0.5)
    clipped = signal[: end - offset]
    mix[offset:end, 0] += clipped * left
    mix[offset:end, 1] += clipped * right


def build_score(score_path: Path) -> None:
    """Create an original cinematic electronic-orchestral bed plus impact SFX."""
    sr = 48_000
    total = sr * DURATION
    rng = np.random.default_rng(20261230)
    mix = np.zeros((total, 2), dtype=np.float32)

    # Sustained, changing low-string/synth pads.
    roots = (55.0, 61.74, 49.0, 65.41, 73.42, 55.0, 61.74, 49.0)
    for block, root in enumerate(roots):
        start = block * 4.0
        n = int(4.25 * sr)
        x = np.arange(n, dtype=np.float32) / sr
        envelope = np.minimum(1.0, x / 0.40) * np.minimum(1.0, np.maximum(0.0, (4.25 - x) / 0.65))
        signal = (
            0.060 * np.sin(2 * np.pi * root * x)
            + 0.030 * np.sin(2 * np.pi * root * 1.5 * x + 0.4)
            + 0.018 * np.sin(2 * np.pi * root * 2.0 * x + 1.1)
        ) * envelope
        add_stereo(mix, start, signal, -0.16 if block % 2 else 0.16)

    # A pulsing heartbeat begins softly and becomes a driving sports-trailer rhythm.
    pulse_times = np.arange(0.25, DURATION, 0.50)
    for beat, start in enumerate(pulse_times):
        n = int(0.42 * sr)
        x = np.arange(n, dtype=np.float32) / sr
        frequency = 105 * np.exp(-10.5 * x) + 42
        phase = 2 * np.pi * np.cumsum(frequency) / sr
        intensity = 0.07 if start < 4.5 else (0.155 if start < 23.0 else 0.19)
        kick = intensity * np.sin(phase) * np.exp(-10.0 * x)
        add_stereo(mix, float(start), kick)
        if beat % 2 == 1 and start > 4.0:
            noise = rng.standard_normal(n).astype(np.float32)
            snare = 0.047 * noise * np.exp(-24.0 * x)
            add_stereo(mix, float(start), snare, -0.08 if beat % 4 else 0.08)

    # Rising filtered-noise energy ahead of every team reveal.
    for start in (4.1, 10.1, 16.1, 22.0, 24.7):
        n = int(0.85 * sr)
        x = np.arange(n, dtype=np.float32) / sr
        noise = rng.standard_normal(n).astype(np.float32)
        smooth = np.convolve(noise, np.ones(10, dtype=np.float32) / 10.0, mode="same")
        rise = 0.026 * smooth * (x / 0.85) ** 1.65
        add_stereo(mix, start, rise, 0.20)

    # Deep impacts and short bright spark hits land on scene changes.
    for index, start in enumerate((0.12, 4.98, 10.98, 16.98, 22.98, 25.48)):
        n = int(0.85 * sr)
        x = np.arange(n, dtype=np.float32) / sr
        frequency = 94 * np.exp(-6.0 * x) + 31
        phase = 2 * np.pi * np.cumsum(frequency) / sr
        impact = 0.33 * np.sin(phase) * np.exp(-6.7 * x)
        impact += 0.075 * rng.standard_normal(n).astype(np.float32) * np.exp(-17.0 * x)
        add_stereo(mix, start, impact)
        # Metallic sparkle is especially strong for the trophy reveal.
        sparkle_n = int(0.24 * sr)
        u = np.arange(sparkle_n, dtype=np.float32) / sr
        sparkle = (0.045 + (0.026 if index == 5 else 0.0)) * np.sin(2 * np.pi * 1500 * u) * np.exp(-16 * u)
        add_stereo(mix, start + 0.05, sparkle, 0.25)

    # A quiet stadium-like wash avoids dead silence between score elements.
    ambience = rng.standard_normal(total).astype(np.float32)
    ambience = np.convolve(ambience, np.ones(24, dtype=np.float32) / 24.0, mode="same") * 0.010
    mix[:, 0] += ambience
    mix[:, 1] += ambience

    # Preserve headroom for the announcer.
    peak = max(1.0, float(np.max(np.abs(mix))) / 0.74)
    pcm = np.clip(mix / peak, -1.0, 1.0)
    with wave.open(str(score_path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())


def mix_audio(score_path: Path, output_path: Path) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg, "-y", "-hide_banner",
        "-i", str(score_path),
        "-i", str(ASSETS / "voiceover_opening.mp3"),
        "-i", str(ASSETS / "voiceover_finale.mp3"),
        "-filter_complex",
        (
            "[0:a]volume=0.27[music];"
            "[1:a]aresample=48000,atempo=1.06,volume=1.35[opening];"
            "[2:a]aresample=48000,atempo=1.35,volume=1.35,adelay=23000|23000[finale];"
            "[music][opening][finale]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.96:level=1[a]"
        ),
        "-map", "[a]", "-t", str(DURATION), "-c:a", "aac", "-b:a", "192k", str(output_path),
    ]
    subprocess.run(command, check=True)


def render_video(output_path: Path) -> None:
    images = load_shots()
    writer = imageio_ffmpeg.write_frames(
        str(output_path),
        (WIDTH, HEIGHT),
        fps=FPS,
        codec="libx264",
        pix_fmt_out="yuv420p",
        ffmpeg_log_level="warning",
        output_params=["-crf", "20", "-preset", "veryfast", "-movflags", "+faststart"],
    )
    writer.send(None)
    try:
        for index in range(FRAME_COUNT):
            timestamp = index / FPS
            frame = make_frame(images, timestamp)
            writer.send(np.asarray(frame, dtype=np.uint8))
            if index % 90 == 0:
                print(f"Rendered {index / FPS:05.1f}s / {DURATION:02d}s", flush=True)
    finally:
        writer.close()


def main() -> int:
    if not FONT.exists():
        raise FileNotFoundError(f"Required display font not found: {FONT}")
    missing = [shot.asset for shot in SHOTS if not (ASSETS / shot.asset).exists()]
    missing += [name for name in ("voiceover_opening.mp3", "voiceover_finale.mp3") if not (ASSETS / name).exists()]
    if missing:
        raise FileNotFoundError("Missing required assets: " + ", ".join(missing))

    score = OUT / "cinematic_score.wav"
    audio = OUT / "tournament_promo_2026_audio.m4a"
    silent_video = OUT / "tournament_promo_2026_4k_silent.mp4"
    master = OUT / "the_educators_abdali_inter_house_cricket_2026_4k.mp4"

    print("Creating original cinematic score…", flush=True)
    build_score(score)
    print("Mixing announcer voiceover…", flush=True)
    mix_audio(score, audio)
    print("Rendering 4K picture master…", flush=True)
    render_video(silent_video)
    print("Muxing final 30-second master…", flush=True)
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-i", str(silent_video), "-i", str(audio),
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "copy",
            "-movflags", "+faststart", "-t", str(DURATION), str(master),
        ],
        check=True,
    )
    print(f"Created: {master}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
