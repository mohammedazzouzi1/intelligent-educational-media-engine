"""Choose quiet narration cuts and verify segment edges with optional transcripts."""

from difflib import SequenceMatcher
from math import isfinite
from typing import Protocol

import numpy as np

from ..alignment.text import normalized_words, spoken_text


CUT_WINDOW = 0.120
MIN_MATCH = 0.60
SILENCE_LIMIT = 0.01


class EdgeTranscriber(Protocol):
    """Optional source of transcripts for the beginning and end of a segment."""

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str: ...


def choose_boundaries(pauses, lengths, duration, *, measured_midpoints=None):
    """Select increasing silent cuts near measured anchors or text estimates."""
    if not lengths or min(lengths) <= 0 or not isfinite(duration) or duration <= 0:
        raise ValueError("Expected positive narration duration and text lengths.")
    if measured_midpoints is not None and len(measured_midpoints) != len(lengths) - 1:
        raise ValueError("Expected one measured midpoint per cut.")
    cuts = sorted((start, end) for start, end in pauses
                  if 0 <= start < end <= duration and end - start >= 2 * CUT_WINDOW)
    # Keep the best path at each pause so an early cut cannot consume a later cut's sole candidate.
    paths = {0.0: (0.0, [])}
    total = sum(lengths)
    consumed = 0
    for index, length in enumerate(lengths[:-1]):
        consumed += length
        expected = duration * consumed / total
        measured = measured_midpoints[index] if measured_midpoints is not None else expected
        limit = 2.0 if measured_midpoints is not None else 20.0
        next_paths = {}
        for start, end in cuts:
            mid = (start + end) / 2
            if abs(mid - measured) > limit or abs(mid - expected) > 20.0:
                continue
            candidates = [row for stop, row in paths.items() if stop < start]
            if candidates:
                score, path = min(candidates, key=lambda row: row[0])
                score += abs(mid - measured) + 0.04 * abs(mid - expected)
                if end not in next_paths or score < next_paths[end][0]:
                    next_paths[end] = (score, [*path, (start, end)])
        if not next_paths:
            raise ValueError(f"No ordered quiet cut near {measured:.2f}s for segment {index + 1}.")
        paths = next_paths
    return min(paths.values(), key=lambda row: row[0])[1]


def edge_match(script, transcript, *, tail=False):
    expected = normalized_words(spoken_text(script))
    observed = normalized_words(transcript)
    if tail:
        expected.reverse()
        observed.reverse()
    expected = expected[:6]
    if len(observed) < min(4, len(expected)) or not expected:
        return 0.0
    reference = " ".join(expected)
    return max(
        SequenceMatcher(None, reference, " ".join(observed[skip:skip + width]), autojunk=False).ratio()
        - 0.025 * skip
        for skip in range(min(2, len(observed) - 1) + 1)
        for width in range(max(1, len(expected) - 2), len(expected) + 3)
    )


def verify_edges(script, head, tail, cut_peaks):
    head_score = edge_match(script, head)
    tail_score = edge_match(script, tail, tail=True)
    silent = all(0 <= value <= SILENCE_LIMIT for value in cut_peaks.values())
    return {"head_match": round(head_score, 4), "tail_match": round(tail_score, 4),
            "silent_cuts": silent, "passed": min(head_score, tail_score) >= MIN_MATCH and silent}


def segment(samples, sample_rate, scripts, pauses, *, measured_midpoints=None, transcriber=None):
    """Split normalized mono PCM at quiet cut midpoints and optionally verify edges."""
    samples = np.asarray(samples, dtype=np.float32)
    if sample_rate <= 0 or samples.ndim != 1 or not np.isfinite(samples).all():
        raise ValueError("Expected finite mono PCM and a positive sample rate.")
    pauses = choose_boundaries(pauses, [len(spoken_text(script).split()) for script in scripts],
                               len(samples) / sample_rate, measured_midpoints=measured_midpoints)
    indices = [0, *(round((start + end) / 2 * sample_rate) for start, end in pauses), len(samples)]
    reports = []
    for index, script in enumerate(scripts):
        start, end = indices[index:index + 2]
        if start >= end:
            raise ValueError("Segment boundaries must be at least one sample apart.")
        half = max(1, round(CUT_WINDOW * sample_rate))
        peaks = {side: float(np.max(np.abs(samples[max(0, point - half):point + half])))
                 for side, point in (("start", start), ("end", end)) if 0 < point < len(samples)}
        clip = samples[start:end].copy()
        fade = min(len(clip) // 2, max(1, round(0.01 * sample_rate)))
        if fade:
            ramp = np.linspace(0, 1, fade)
            clip[:fade] = clip[:fade] * ramp
            clip[-fade:] = clip[-fade:] * ramp[::-1]
        report = {"cut_peaks": peaks, "silent_cuts": all(value <= SILENCE_LIMIT for value in peaks.values())}
        if transcriber is not None:
            window = max(1, round(6.5 * sample_rate))
            report.update(verify_edges(script, transcriber.transcribe(clip[:window], sample_rate),
                                       transcriber.transcribe(clip[-window:], sample_rate), peaks))
        reports.append({"start": start / sample_rate, "end": end / sample_rate,
                        "samples": clip, "quality": report})
    return reports
