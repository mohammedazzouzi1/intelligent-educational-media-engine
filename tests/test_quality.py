import json
import unittest

import numpy as np

from edu_media_engine.quality.final import inspect_diagnostics, inspect_streams, parse_frame_events, parse_peak
from edu_media_engine.quality.motion import H, W
from edu_media_engine.quality.parsers import parse_loudness, parse_silences
from edu_media_engine.quality.scenes import inspect_scene
from edu_media_engine.quality.video import parse_ebur128


LOG = """
[Parsed_astats] Peak level dB: -2.5
[Parsed_astats] Peak level dB: -1.8
[Parsed_loudnorm]
{"input_i": "-14.1", "input_tp": "-1.3", "input_lra": "3.2", "input_thresh": "-24.1", "target_offset": "0.2"}
"""
PROBE = """
{
  "streams": [
    {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920,
     "pix_fmt": "yuv420p", "avg_frame_rate": "30/1", "r_frame_rate": "30/1", "nb_frames": "150"},
    {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "duration": "5.0"}
  ],
  "format": {"duration": "5.0"}
}
"""


class QualityTests(unittest.TestCase):
    def test_parses_black_freeze_and_open_ended_silence(self):
        log = "black_start:0.2 black_end:0.5\nfreeze_start:1\nfreeze_end:2\nfreeze_start:3.1\n"
        self.assertEqual(parse_frame_events(log, 5), ([(0.2, 0.5)], [(1.0, 2.0), (3.1, 5)]))
        self.assertEqual(parse_silences("silence_start: -0.01\nsilence_end: 1.2\nsilence_start: 4.2", 5),
                         [(0.0, 1.2), (4.2, 5)])
        self.assertEqual(parse_ebur128("I: -20.0 LUFS\nI: -14.2 LUFS"), -14.2)

    def test_parses_loudness_and_takes_the_highest_sample_peak(self):
        self.assertEqual(parse_loudness(LOG)["input_i"], -14.1)
        self.assertEqual(parse_peak(LOG), -1.8)
        self.assertTrue(inspect_diagnostics(LOG, 5)["passed"])
        self.assertFalse(inspect_diagnostics(LOG + "\nPeak level dB: 0.0", 5)["passed"])
        with self.assertRaises(ValueError):
            parse_loudness('{"input_i":"-14.0"}')

    def test_stream_constraints_and_preview_audio_option(self):
        info = json.loads(PROBE)
        self.assertEqual(inspect_streams(info, 5), ([], 5.0, 150))
        info["streams"].pop()
        self.assertTrue(inspect_streams(info, 5)[0])
        self.assertFalse(inspect_streams(info, 5, require_audio=False)[0])
        self.assertTrue(inspect_streams(info, 6, require_audio=False)[0])

    def test_scene_qc_detects_missing_black_and_low_detail_frames(self):
        report = inspect_scene(np.zeros((1, H, W)), {"scene_id": "S01", "duration": 1, "mode": "FULL"})
        self.assertFalse(report["passed"])
        self.assertEqual(report["black_frames"], 1)
        self.assertEqual(len(report["problems"]), 4)
