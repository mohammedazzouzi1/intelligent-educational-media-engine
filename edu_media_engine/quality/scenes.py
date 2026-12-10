"""Per-scene timing, visibility, detail, and compensated motion checks."""

import numpy as np

from . import motion


def inspect_scene(frames, scene, *, fps=motion.QFPS):
    frames = np.asarray(frames, dtype=np.float32)
    if fps <= 0 or frames.ndim != 3 or frames.shape[1:] != (motion.H, motion.W):
        raise ValueError("Scene QC expects a positive frame rate and 270 by 480 grayscale frames.")
    if not len(frames):
        return {"scene_id": scene["scene_id"], "passed": False, "problems": ["No rendered frames."]}
    expected = max(1, round(scene["duration"] * fps))
    black = int((frames.mean(axis=(1, 2)) < 8).sum())
    dy, dx = np.gradient(frames[len(frames) // 2])
    detail = float(np.hypot(dx, dy)[int(motion.H * 0.35):].mean())
    metrics = [motion.motion_metrics(frames[index], frames[index + 1])
               for index in range(1, len(frames) - 2, 2)]
    residual, raw, area = np.median(metrics, axis=0) if metrics else (0.0, 0.0, 0.0)
    moving = bool(residual >= motion.REAL_MOTION or area >= motion.REAL_AREA)
    problems = []
    if len(frames) < expected:
        problems.append(f"Received {len(frames)} frames, expected {expected}.")
    if black:
        problems.append(f"Found {black} black frames.")
    if detail < 1.0:
        problems.append("Low detail in the middle frame.")
    if scene["mode"] == "FULL" and not moving:
        problems.append("Full-motion scene has insufficient in-scene motion.")
    return {"scene_id": scene["scene_id"], "passed": not problems, "problems": problems,
            "moving": moving, "residual": float(residual), "raw_difference": float(raw),
            "moving_area": float(area), "black_frames": black, "detail": detail}
