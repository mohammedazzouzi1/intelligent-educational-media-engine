"""Inspect final stream metadata and FFmpeg frame and audio metrics."""

from fractions import Fraction
import math
from pathlib import Path
import re

from ..rendering.common import ffmpeg, probe
from .parsers import NUMBER, parse_loudness

WIDTH, HEIGHT, FPS = 1080, 1920, 30
LOUDNESS_TARGET, LOUDNESS_TOLERANCE, TRUE_PEAK_LIMIT = -14.0, 0.5, -1.0

BLACK_EVENT = re.compile(rf"black_start:\s*({NUMBER})\s+black_end:\s*({NUMBER})")
FREEZE_EVENT = re.compile(rf"freeze_(start|end):\s*({NUMBER})")
FREEZE_SECONDS = 4
SAMPLE_PEAK = re.compile(rf"Peak level dB:\s*({NUMBER}|-inf)")


def parse_frame_events(log: str, duration: float) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    black = [(float(a), float(b)) for a, b in BLACK_EVENT.findall(log)]
    frozen = []
    start = None
    for event, time in FREEZE_EVENT.findall(log):
        value = float(time)
        if event == "start":
            start = value
        elif start is not None:
            frozen.append((start, value))
            start = None
    if start is not None:
        frozen.append((start, duration))
    return black, frozen


def parse_peak(log: str) -> float:
    peaks = [float(match) for match in SAMPLE_PEAK.findall(log)]
    if not peaks:
        raise ValueError("FFmpeg astats did not report a sample peak.")
    return max(peaks)


def inspect_streams(info: dict, expected_duration: float, *, width: int = WIDTH, height: int = HEIGHT,
                    fps: int = FPS, require_audio: bool = True) -> tuple[list[str], float, int]:
    errors = []
    streams = info.get("streams", [])
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    try:
        duration = float(info.get("format", {}).get("duration", "nan"))
    except (ValueError, TypeError):
        duration = math.nan
    frames = round(duration * fps) if math.isfinite(duration) and duration > 0 else 0
    if len(videos) != 1:
        errors.append(f"Expected one video stream, found {len(videos)}.")
    else:
        video = videos[0]
        if (video.get("width"), video.get("height")) != (width, height):
            errors.append(f"Expected {width} by {height} video.")
        for field in ("avg_frame_rate", "r_frame_rate"):
            try:
                rate = Fraction(video.get(field, "0/1"))
            except (TypeError, ValueError, ZeroDivisionError):
                rate = 0
            if rate != fps:
                errors.append(f"{field} differs from {fps} fps.")
        if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p":
            errors.append("Expected H.264 video with yuv420p pixels.")
        if str(video.get("nb_frames", "")).isdigit():
            frames = int(video["nb_frames"])
    if len(audios) > 1 or (require_audio and not audios):
        errors.append(f"Expected one audio stream, found {len(audios)}.")
    elif audios:
        audio = audios[0]
        if audio.get("codec_name") != "aac" or audio.get("sample_rate") != "48000":
            errors.append("Expected AAC audio at 48 kHz.")
        try:
            audio_duration = float(audio.get("duration", "nan"))
        except (ValueError, TypeError):
            audio_duration = math.nan
        if not abs(audio_duration - expected_duration) <= 0.3:
            errors.append("Audio stream does not cover the expected duration.")
    if not math.isfinite(duration) or abs(duration - expected_duration) > 0.3:
        errors.append(f"Duration is {duration:.3f}s, expected {expected_duration:.3f}s ±0.3s.")
    return errors, duration, frames


def inspect_diagnostics(log, duration, *, has_audio=True):
    """Evaluate detected black and frozen intervals and measured audio levels."""
    black, frozen = parse_frame_events(log, duration)
    errors = [f"{label} from {start:.3f}s to {end:.3f}s."
              for label, spans in (("Black video", black), ("Frozen video", frozen))
              for start, end in spans]
    audio = {}
    if has_audio:
        try:
            level = parse_loudness(log)
            peak = parse_peak(log)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            integrated, true_peak = level["input_i"], level["input_tp"]
            audio = {name: value if math.isfinite(value) else None
                     for name, value in (("integrated_lufs", integrated), ("true_peak_db", true_peak),
                                         ("sample_peak_db", peak))}
            if not abs(integrated - LOUDNESS_TARGET) <= LOUDNESS_TOLERANCE:
                errors.append("Integrated loudness is outside the delivery tolerance.")
            if not math.isfinite(true_peak) or true_peak > TRUE_PEAK_LIMIT:
                errors.append("True peak exceeds the delivery limit or is unmeasurable.")
            if not math.isfinite(peak) or peak >= 0:
                errors.append("Decoded audio is clipped or unmeasurable.")
    return {"passed": not errors, "errors": errors, "black": black, "frozen": frozen, **audio}


def inspect_file(path: Path, expected_duration: float, *, fps=FPS, width=WIDTH, height=HEIGHT,
                 require_audio=True):
    info = probe(path)
    errors, duration, frames = inspect_streams(info, expected_duration, width=width, height=height,
                                               fps=fps, require_audio=require_audio)
    if errors:
        return {"passed": False, "errors": errors}
    has_audio = any(stream["codec_type"] == "audio" for stream in info["streams"])
    args = ["-v", "info", "-threads", "1", "-protocol_whitelist", "file", "-i", str(path),
            "-map", "0:v:0",
            "-vf", f"blackdetect=d=0.15:pic_th=0.98:pix_th=0.10,freezedetect=n=-76dB:d={FREEZE_SECONDS}"]
    if has_audio:
        args.extend(["-map", "0:a:0", "-af", "astats=metadata=0:reset=0,loudnorm=I=-14:TP=-1:LRA=11:print_format=json"])
    result = ffmpeg(*args, "-threads", "1", "-f", "null", "-")
    report = inspect_diagnostics(result.stderr.decode("utf-8", errors="replace"), duration, has_audio=has_audio)
    return {"duration": duration, "frames": frames, **report}
