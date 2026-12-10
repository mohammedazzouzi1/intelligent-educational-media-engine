"""Run an offline educational media pipeline with synthetic evidence and timings."""

import argparse
import json
from pathlib import Path
import shutil

from .alignment.subtitles import coverage_errors, write_subtitles
from .alignment.word_subtitles import build_cues
from .animation.canvas import DefaultTheme
from .animation.comparison_table import ComparisonColumn, ComparisonRow, ComparisonTableConfig, ComparisonTableScene
from .planning.scene_planner import plan
from .quality.final import inspect_file
from .quality.sync import check_cues
from .rendering.common import assert_regular_path, is_link_or_junction, write_json
from .rendering.render_final import render_final
from .rendering.render_pool import run_queue
from .verification.gate import load_policy, verify


DURATION, DEMO_FPS = 5.4, 10


def example_script():
    lines = [
        ("opening", "hook", 0.12, 1.50, "How do planet sizes compare?"),
        ("sizes", "fact", 1.62, 3.15, "Jupiter is wider than Earth."),
        ("mass", "fact", 3.28, 4.80, "Earth is heavier than Mars."),
    ]
    return {
        "id": "planet-sizes",
        "audio": {"end": DURATION},
        "narration": [{"id": key, "kind": kind, "clauses": [{"start": start, "end": end, "text": text}]}
                      for key, kind, start, end, text in lines],
        "claims": [
            {"id": "diameter", "lines": ["sizes"], "text": "Jupiter is wider than Earth.",
             "support": ["fixture-reference-a", "fixture-reference-b"]},
            {"id": "mass", "lines": ["mass"], "text": "Earth is heavier than Mars.", "support": []},
        ],
    }


def synthetic_words(script):
    for line in script["narration"]:
        for clause in line["clauses"]:
            tokens = clause["text"].split()
            step = (clause["end"] - clause["start"]) / len(tokens)
            for index, token in enumerate(tokens):
                start = clause["start"] + index * step
                yield {"word": token, "plain": token, "start": start, "end": start + step * 0.88}


def comparison():
    return ComparisonTableScene(ComparisonTableConfig(
        title="Solar system\nPlanet sizes",
        columns=(ComparisonColumn("Earth", (104, 221, 229)),
                 ComparisonColumn("Jupiter", (255, 183, 113))),
        rows=(ComparisonRow("Approximate diameter", ("12,700 km", "140,000 km")),
              ComparisonRow("Relative diameter", ("1 Earth", "11 Earths"))),
        duration_s=DURATION,
    ))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    out = assert_regular_path(args.out)
    if out.exists():
        if not out.is_dir():
            raise ValueError(f"Output path exists and is not a directory: {out}")
        for entry in out.rglob("*"):
            if is_link_or_junction(entry):
                raise ValueError(f"Refusing symlink or junction inside output directory: {entry}")
    out.mkdir(parents=True, exist_ok=True)
    script = example_script()
    events = [
        {"id": "introduce", "patterns": ["planet sizes"], "mode": "FULL", "recipe": "comparison",
         "must_animate": True, "visual_description": "Comparison table introduction"},
        {"id": "diameter", "patterns": ["wider"], "mode": "FULL", "recipe": "comparison",
         "must_animate": True, "visual_description": "Diameter comparison"},
        {"id": "mass", "patterns": ["heavier"], "mode": "CINEMATIC", "recipe": "comparison",
         "visual_description": "Mass comparison"},
    ]
    scene_plan = plan(script, events)
    policy_path = Path(__file__).resolve().parent.parent / "config" / "policy.example.json"
    sources = {"fixture-reference-a": {"independence_group": "sample-origin-a"},
               "fixture-reference-b": {"independence_group": "sample-origin-b"}}
    verification = verify(script, load_policy(policy_path), sources, scene_plan["scenes"])
    words = list(synthetic_words(script))
    cues = build_cues(words, DURATION, len, 34)
    sync_errors, offset = check_cues(cues, words, DURATION)
    sync_errors.extend(coverage_errors(cues, DURATION, " ".join(word["word"] for word in words)))
    write_subtitles(out, "planet-sizes", cues)
    write_json(out / "scene_plan.json", scene_plan)
    write_json(out / "verification.json", verification)
    write_json(out / "words.json", words)

    video_path = out / "planet-sizes.mp4"
    video = {"status": "skipped", "reason": "FFmpeg unavailable"}
    if shutil.which("ffmpeg"):
        scene = comparison()
        state = run_queue(out / "queue.json", {
            "planet-sizes": lambda: render_final(DefaultTheme(), scene.draw, video_path, DURATION, fps=DEMO_FPS)
        }, workers=1, retry_failed=True)
        job = state["jobs"]["planet-sizes"]
        if job["status"] != "done":
            video = {"status": "failed", "reason": job["error"]}
        elif not video_path.is_file():
            video = {"status": "failed", "reason": "Completed queue entry has no video artifact."}
        elif not shutil.which("ffprobe"):
            video = {"status": "rendered", "qc": "skipped because FFprobe is unavailable"}
        else:
            video = {"status": "rendered", **inspect_file(video_path, DURATION, fps=DEMO_FPS, require_audio=False)}

    summary = {
        "topic": "Solar system: planet sizes",
        "scenes": len(scene_plan["scenes"]),
        "plan_ok": scene_plan["director_report"]["ok"],
        "claims_passed": sum(f["passed"] for f in verification["findings"] if f["code"] == "claim_sources"),
        "claims_failed": sum(not f["passed"] for f in verification["findings"] if f["code"] == "claim_sources"),
        "verification_passed": verification["passed"],
        "subtitle_words": len(words),
        "subtitle_cues": len(cues),
        "sync_errors": sync_errors,
        "max_cue_offset_seconds": round(offset, 3),
        "video": video,
    }
    write_json(out / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return int(bool(sync_errors) or video["status"] == "failed" or video.get("passed") is False)


if __name__ == "__main__":
    raise SystemExit(main())
