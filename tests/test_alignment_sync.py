import unittest

import numpy as np

from edu_media_engine.alignment.forced_align import STAR, align_audio, ctc_viterbi, windows
from edu_media_engine.alignment.subtitles import ass_text, coverage_errors, timestamp
from edu_media_engine.alignment.word_subtitles import build_cues
from edu_media_engine.demo import example_script, synthetic_words
from edu_media_engine.quality.sync import check_audio, check_cues
from edu_media_engine.rendering.sfx import RATE, mix_tracks


def emissions(labels, columns):
    scores = np.full((len(labels), columns), -12.0)
    scores[np.arange(len(labels)), labels] = 0.0
    return scores


class MockAcousticModel:
    """Return fixed log emissions and edges for the synthetic phrase."""

    def emissions(self, samples, sample_rate):
        scores = emissions([0, 1, 2, 3, 0], 4)
        return scores, np.arange(len(scores) + 1) * 0.1


class AlignmentTests(unittest.TestCase):
    def test_repeated_labels_require_a_blank(self):
        np.testing.assert_array_equal(ctc_viterbi(emissions([1, 0, 1], 2), [1, 1], 0), [0, STAR, 1])
        with self.assertRaises(ValueError):
            ctc_viterbi(emissions([1, 1], 2), [1, 1], 0)

    def test_wildcard_owns_frames(self):
        path = ctc_viterbi(emissions([1, 2, 2, 1], 3), [1, STAR, 1], 0)
        np.testing.assert_array_equal(path, [0, 1, 1, 2])

    def test_model_interface_keeps_original_words(self):
        words = align_audio(MockAcousticModel(), np.zeros(8000), 16000, "A B",
                            {"a": 1, "|": 2, "b": 3}, 0)
        self.assertEqual([word["word"] for word in words], ["A", "B"])
        self.assertAlmostEqual(words[0]["start"], 0.1)
        self.assertAlmostEqual(words[1]["end"], 0.4)

    def test_context_windows_own_nonoverlapping_frames(self):
        spans = list(windows(50 * 16000, [(22.9, 23.1)], 320))
        self.assertEqual(spans[0][3], 23 * 16000)
        self.assertEqual(spans[0][3], spans[1][2])
        self.assertGreater(spans[0][1], spans[1][0])
        self.assertEqual(spans[-1][-1], 50 * 16000)


class SyncTests(unittest.TestCase):
    def test_cues_keep_whole_words_and_reject_a_shift(self):
        words = list(synthetic_words(example_script()))
        cues = build_cues(words, 5.4, len, 34)
        errors, offset = check_cues(cues, words, 5.4)
        self.assertEqual(errors, [])
        self.assertAlmostEqual(offset, 0.05)
        self.assertEqual(coverage_errors(cues, 5.4, " ".join(word["word"] for word in words)), [])
        self.assertIn("Dialogue: 0,0:00:00.07", ass_text(cues))
        self.assertEqual(timestamp(59.999, ass=True), "0:01:00.00")
        cues[0]["start"] += 0.25
        self.assertTrue(check_cues(cues, words, 5.4)[0])

    def test_effects_are_only_placed_during_narration(self):
        narration_samples = RATE * 4
        source = np.zeros(RATE * 5, dtype=np.float32)
        source[:narration_samples] = 0.15 * np.sin(2 * np.pi * 220 * np.arange(narration_samples) / RATE)
        events = [{"kind": "hook", "t": 0.1}, {"kind": "transition", "t": 4.1}]
        mixed, tracks, placements = mix_tracks(source, narration_samples, events)
        self.assertEqual(len(placements), 1)
        np.testing.assert_array_equal(mixed[narration_samples:], source[narration_samples:])
        self.assertEqual(check_audio(tracks, placements, events, narration_samples, len(source))[0], [])

    def test_mixed_known_and_oov_word_alignment_and_near_zero_cues(self):
        from pathlib import Path
        from edu_media_engine.alignment.forced_align import align_words
        from edu_media_engine.alignment.subtitles import write_subtitles
        from tempfile import TemporaryDirectory

        # Vocab has 'a' (1) and 'b' (2), blank=0; 'a?' mixes known 'a' and OOV 'z' ('az').
        vocab = {"a": 1, "b": 2}
        lp = np.full((6, 3), -10.0, dtype=float)
        lp[0:2, 1] = -0.1  # 'a'
        lp[2:4, 2] = -0.2  # wildcard matches best non-blank ('b') cleanly
        lp[4:6, 0] = -0.1
        edges = np.linspace(0.0, 0.6, 7)
        rows = align_words(lp, edges, ["az"], vocab, blank=0)
        self.assertEqual(len(rows), 1)
        self.assertGreater(rows[0]["score"], -1.0)

        # Near t=0 cues must never collapse to zero duration.
        short_words = [
            {"word": "Hi.", "plain": "Hi.", "start": 0.0, "end": 0.02},
            {"word": "Go", "plain": "Go", "start": 0.03, "end": 0.20},
            {"word": "now.", "plain": "now.", "start": 0.21, "end": 0.40},
        ]
        cues = build_cues(short_words, 1.0, len, 20)
        self.assertEqual(coverage_errors(cues, 1.0, "Hi. Go now."), [])
        self.assertTrue(ass_text(cues))

        with TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                write_subtitles(Path(tmp), "../escape", cues)
