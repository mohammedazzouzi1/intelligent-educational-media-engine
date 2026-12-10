"""Local video decoding and aggregate technical checks."""

import re

import numpy as np

from ..rendering.common import ffmpeg
from . import motion
from .scenes import inspect_scene


def parse_ebur128(log):
    values = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
    return float(values[-1]) if values else None


def gray_frames(path, fps=motion.QFPS):
    result = ffmpeg("-v", "error", "-threads", "1", "-protocol_whitelist", "file", "-i", str(path),
                    "-an", "-vf", f"fps={fps},scale={motion.W}:{motion.H},format=gray",
                    "-c:v", "rawvideo", "-threads:v", "1", "-f", "rawvideo", "-")
    frames = np.frombuffer(result.stdout, np.uint8).reshape(-1, motion.H, motion.W)
    return motion.smooth(frames.astype(np.float32))


def inspect_video(info, plan, frames, *, integrated_lufs=None, gate=None, fps=motion.QFPS,
                  duration_range=(30, 60), require_audio=True):
    """Combine portrait delivery, per-shot metrics, and an optional verification result."""
    duration = float(info["format"]["duration"])
    videos = [stream for stream in info["streams"] if stream["codec_type"] == "video"]
    audio = any(stream["codec_type"] == "audio" for stream in info["streams"])
    checks = {
        "portrait_resolution": any((s.get("width"), s.get("height")) == (1080, 1920) for s in videos),
        "duration": duration_range[0] <= duration <= duration_range[1],
        "audio": not require_audio or audio,
        "loudness": (not require_audio and not audio) or
                    (integrated_lufs is not None and -16 <= integrated_lufs <= -12),
    }
    reports = []
    moving_seconds = 0.0
    for scene in plan["scenes"]:
        start = round(scene["start"] * fps)
        end = round(scene["end"] * fps)
        report = inspect_scene(frames[start:end], scene, fps=fps)
        reports.append(report)
        if report.get("moving"):
            moving_seconds += scene["duration"]
    share = moving_seconds / plan["duration"]
    checks.update(majority_real_motion=share >= 0.5, scene_quality=all(row["passed"] for row in reports))
    technical_ok = all(checks.values())
    return {"technical_ok": technical_ok, "checks": checks, "scenes": reports, "real_motion_share": share,
            "publishable": technical_ok and gate is not None and gate["passed"]}
