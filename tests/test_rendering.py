from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Lock
import unittest
from unittest.mock import patch

import numpy as np

from edu_media_engine.animation.arabic_norm import plain
from edu_media_engine.animation.canvas import DefaultTheme, render_frame_rgb
from edu_media_engine.animation.timeline import HorizontalTimelineScene, TimelineConfig, TimelineEvent
from edu_media_engine.demo import comparison, main
from edu_media_engine.quality.final import inspect_streams
from edu_media_engine.rendering.common import probe, read_json, write_json
from edu_media_engine.rendering.render_final import render_clip
from edu_media_engine.rendering.render_pool import run_queue
from edu_media_engine.rendering.render_queue import locked
from edu_media_engine.rendering.segment_narration import choose_boundaries, segment, verify_edges


class AnimationTests(unittest.TestCase):
    def test_arabic_normalization_is_language_generic(self):
        self.assertEqual(plain("\u0623\u064e\u0644\u0640\u0648\u0627\u0646"), "\u0627\u0644\u0648\u0627\u0646")

    def test_table_reveals_change_pixels_and_frames_are_deterministic(self):
        theme, table = DefaultTheme(), comparison()
        initial = render_frame_rgb(theme, table.draw, 0.0, 108, 192)
        later = render_frame_rgb(theme, table.draw, 4.5, 108, 192)
        self.assertEqual(initial.shape, (192, 108, 3))
        self.assertGreater(np.count_nonzero(initial != later), 1000)
        np.testing.assert_array_equal(later, render_frame_rgb(theme, table.draw, 4.5, 108, 192))

    def test_timeline_spine_and_milestones_appear(self):
        scene = HorizontalTimelineScene(TimelineConfig("Timeline of computing", (
            TimelineEvent("1940s", "Electronic computers"),
            TimelineEvent("1970s", "Microprocessors"),
            TimelineEvent("1990s", "Public web"),
        )))
        theme = DefaultTheme()
        initial = render_frame_rgb(theme, scene.draw, 0, 108, 192)
        later = render_frame_rgb(theme, scene.draw, 4, 108, 192)
        self.assertTrue(np.any(initial != later))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg and FFprobe are required")
    def test_raw_frames_pipe_to_local_h264(self):
        with TemporaryDirectory(dir=Path.cwd()) as folder:
            movie = Path(folder) / "sample.mp4"
            try:
                render_clip(DefaultTheme(), comparison().draw, movie, 0.5, fps=4, width=108, height=192)
            except RuntimeError as exc:
                if "Unknown encoder" in str(exc) and "libx264" in str(exc):
                    self.skipTest("FFmpeg lacks libx264")
                raise
            errors, duration, frames = inspect_streams(probe(movie), 0.5, width=108, height=192,
                                                       fps=4, require_audio=False)
            self.assertEqual(errors, [])
            self.assertAlmostEqual(duration, 0.5)
            self.assertEqual(frames, 2)

    def test_demo_finishes_offline_when_ffmpeg_is_unavailable(self):
        with TemporaryDirectory(dir=Path.cwd()) as folder, patch("edu_media_engine.demo.shutil.which", return_value=None):
            with patch("builtins.print"):
                self.assertEqual(main(["--out", folder]), 0)
            out = Path(folder)
            report = read_json(out / "summary.json")
            self.assertEqual((report["scenes"], report["claims_passed"], report["claims_failed"]), (3, 1, 1))
            self.assertEqual(report["subtitle_words"], 15)
            self.assertEqual(report["sync_errors"], [])
            self.assertEqual(report["video"]["status"], "skipped")
            self.assertTrue((out / "planet-sizes.ass").is_file())


class QueueTests(unittest.TestCase):
    def test_retries_and_skips_completed_jobs_after_restart(self):
        calls = []

        def flaky():
            calls.append("attempt")
            if len(calls) == 1:
                raise RuntimeError("synthetic failure")

        with TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "queue.json"
            result = run_queue(path, {"sample": flaky}, retries=1)
            self.assertEqual(result["jobs"]["sample"], {"status": "done", "attempts": 2})
            run_queue(path, {"sample": flaky})
        self.assertEqual(len(calls), 2)

    def test_interrupted_attempt_can_resume(self):
        with TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "queue.json"
            write_json(path, {"version": 1, "jobs": {"sample": {"status": "running", "attempts": 1}}})
            result = run_queue(path, {"sample": lambda: None}, retries=0)
            self.assertEqual(result["jobs"]["sample"], {"status": "done", "attempts": 1})

    def test_competing_coordinator_cannot_claim_same_queue(self):
        with TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "queue.json"
            with locked(path):
                with self.assertRaises(RuntimeError):
                    run_queue(path, {"sample": lambda: None})

    def test_workers_have_a_concurrency_bound(self):
        count = peak = 0
        guard = Lock()

        def callback():
            nonlocal count, peak
            with guard:
                count += 1
                peak = max(peak, count)
            with guard:
                count -= 1

        with TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder) / "queue.json"
            result = run_queue(path, {str(i): callback for i in range(6)}, workers=2)
        self.assertTrue(all(row["status"] == "done" for row in result["jobs"].values()))
        self.assertLessEqual(peak, 2)


class SegmentationTests(unittest.TestCase):
    def test_finds_measured_silence_near_expected_cut(self):
        self.assertEqual(choose_boundaries([(1, 1.1), (3.8, 4.2), (5, 6)], [4, 4], 8,
                                          measured_midpoints=[4]), [(3.8, 4.2)])

    def test_slices_at_midpoint_and_checks_unfaded_pcm(self):
        samples = np.full(800, 0.1, dtype=np.float32)
        samples[380:420] = 0
        rows = segment(samples, 100, ["first part", "second part"], [(3.8, 4.2)])
        self.assertEqual([len(row["samples"]) for row in rows], [400, 400])
        self.assertTrue(all(row["quality"]["silent_cuts"] for row in rows))
        self.assertTrue(verify_edges("First part", "first part", "first part", {"cut": 0.001})["passed"])
        self.assertFalse(verify_edges("First part", "first part", "first part", {"cut": 0.1})["passed"])
