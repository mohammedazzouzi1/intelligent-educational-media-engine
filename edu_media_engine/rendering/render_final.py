"""Render procedural RGB frames to a local H.264 file with optional mastered audio."""

import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

from ..animation.canvas import FPS, H, W, render_frame_rgb
from ..quality.final import LOUDNESS_TARGET, LOUDNESS_TOLERANCE, TRUE_PEAK_LIMIT
from ..quality.parsers import parse_loudness
from .common import assert_regular_path, binary, ffmpeg
from .sfx import RATE, mix_tracks


def render_clip(theme, draw, output, duration, *, fps=FPS, width=W, height=H, audio=None):
    """Stream frames through one encoder and atomically replace the completed MP4."""
    if (not math.isfinite(duration) or duration <= 0 or not math.isfinite(fps) or fps <= 0
            or min(width, height) < 2 or width % 2 or height % 2):
        raise ValueError("Expected positive render settings and even frame dimensions.")
    output = assert_regular_path(Path(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    count = max(1, round(duration * fps))
    with TemporaryDirectory(dir=output.parent) as folder:
        movie = Path(folder) / "clip.mp4"
        log = Path(folder) / "encoder.log"
        args = [binary("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-filter_threads", "1",
                "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
                "-framerate", str(fps), "-i", "pipe:0"]
        if audio is not None:
            args.extend(["-protocol_whitelist", "file", "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                         "-c:a", "copy"])
        else:
            args.append("-an")
        args.extend(["-c:v", "libx264", "-preset", "ultrafast", "-threads:v", "1", "-crf", "21",
                     "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(movie)])
        with log.open("w+b") as errors, subprocess.Popen(args, stdin=subprocess.PIPE, stderr=errors) as child:
            try:
                with child.stdin as stream:
                    for index in range(count):
                        frame = render_frame_rgb(theme, draw, index / fps, width, height)
                        stream.write(frame.tobytes())
            except BrokenPipeError:
                child.wait()
            except BaseException:
                child.kill()
                raise
            if child.wait():
                errors.seek(0)
                raise RuntimeError(errors.read().decode("utf-8", errors="replace").strip()
                                   or "FFmpeg failed while encoding the video.")
        movie.replace(output)
    return output


def _measure(source_args, pcm=None):
    result = ffmpeg("-v", "info", *source_args, "-vn", "-af",
                    "loudnorm=I=-14:TP=-1:LRA=11:print_format=json", "-f", "null", "-", data=pcm)
    return parse_loudness(result.stderr.decode("utf-8", errors="replace"))


def prepare_audio(source, output, *, duration, events=()):
    """Decode local narration, mix synthetic effects, and verify constant-gain AAC mastering."""
    pcm = ffmpeg("-v", "error", "-protocol_whitelist", "file", "-i", str(source),
                 "-map", "0:a:0", "-ar", str(RATE), "-ac", "1", "-f", "f32le", "-").stdout
    narration = np.frombuffer(pcm, dtype="<f4")
    count = round(duration * RATE)
    if not 0 < len(narration) <= count:
        raise ValueError("Narration must be nonempty and fit the video duration.")
    if not np.isfinite(narration).all():
        raise ValueError("Narration samples must be finite.")
    padded = np.pad(narration, (0, count - len(narration)))
    mixed, tracks, placements = mix_tracks(padded, len(narration), list(events))
    raw = mixed.astype("<f4", copy=False).tobytes()
    source_args = ["-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0"]
    measured = _measure(source_args, raw)
    integral, true_peak = measured["input_i"], measured["input_tp"]
    if not all(math.isfinite(value) for value in (integral, true_peak)):
        raise ValueError("Cannot master audio without finite loudness and true peak.")
    gain = min(LOUDNESS_TARGET - integral, TRUE_PEAK_LIMIT - true_peak - 0.02)
    output = assert_regular_path(Path(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        encoded = Path(folder) / "audio.m4a"
        for _ in range(3):
            ffmpeg("-v", "error", "-y", *source_args, "-af", f"volume={gain:.4f}dB",
                   "-c:a", "aac", "-b:a", "192k", str(encoded), data=raw)
            delivery = _measure(["-protocol_whitelist", "file", "-i", str(encoded)])
            measured_i, measured_peak = delivery["input_i"], delivery["input_tp"]
            if not all(math.isfinite(value) for value in (measured_i, measured_peak)):
                break
            if abs(measured_i - LOUDNESS_TARGET) <= LOUDNESS_TOLERANCE and measured_peak <= TRUE_PEAK_LIMIT:
                encoded.replace(output)
                return {"tracks": tracks, "placements": placements, "narration_samples": len(narration)}
            gain += min(LOUDNESS_TARGET - measured_i, TRUE_PEAK_LIMIT - measured_peak - 0.02)
    raise ValueError("AAC mastering could not meet loudness and true-peak limits.")


def render_final(theme, draw, output, duration, *, narration=None, events=(), fps=FPS):
    """Master optional narration, then encode and mux one finished video."""
    if not math.isfinite(duration) or duration <= 0 or not math.isfinite(fps) or fps <= 0:
        raise ValueError("Render duration and frame rate must be positive.")
    output = assert_regular_path(Path(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    if narration is None:
        return render_clip(theme, draw, output, duration, fps=fps)
    encoded_duration = max(1, round(duration * fps)) / fps
    with TemporaryDirectory(dir=output.parent) as folder:
        audio = Path(folder) / "narration.m4a"
        prepare_audio(narration, audio, duration=encoded_duration, events=events)
        return render_clip(theme, draw, output, duration, fps=fps, audio=audio)
