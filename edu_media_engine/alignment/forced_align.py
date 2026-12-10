"""CTC forced alignment over caller-provided log emissions."""

from typing import Protocol
from unicodedata import normalize

import numpy as np

from .text import plain_text, script_words


RATE = 16_000
STAR = -1


class AcousticModel(Protocol):
    """Optional provider of log emissions and frame-edge times in seconds."""

    def emissions(self, samples: np.ndarray, sample_rate: int) -> tuple[np.ndarray, np.ndarray]: ...


def align_audio(model: AcousticModel, samples: np.ndarray, sample_rate: int,
                script: str, vocab: dict[str, int], blank: int) -> list[dict]:
    log_probs, edges = model.emissions(samples, sample_rate)
    return align_words(log_probs, edges, script_words(script), vocab, blank)


def word_tokens(word: str, vocab: dict[str, int]) -> list[int]:
    text = normalize("NFKC", word)
    letters = [char for char in text if char != "ـ" and char.isalnum()]
    return [vocab.get(char, vocab.get(char.casefold(), STAR)) for char in letters] or [STAR]


def ctc_viterbi(log_probs: np.ndarray, tokens: list[int], blank: int) -> np.ndarray:
    """Return a transcript token index per frame, or STAR for a CTC blank frame."""
    log_probs = np.asarray(log_probs, dtype=float)
    if log_probs.ndim != 2 or np.isnan(log_probs).any() or np.isposinf(log_probs).any():
        raise ValueError("Expected a matrix of finite or negative-infinite log scores.")
    frame_count, vocab_size = log_probs.shape
    if not tokens or not frame_count or not 0 <= blank < vocab_size:
        raise ValueError("CTC alignment requires frames and transcript tokens.")
    if any(token != STAR and (token == blank or not 0 <= token < vocab_size) for token in tokens):
        raise ValueError("Transcript labels must be nonblank vocabulary indices.")
    if STAR in tokens and vocab_size < 2:
        raise ValueError("Wildcard alignment needs at least one nonblank label.")
    labels = np.full(2 * len(tokens) + 1, blank, dtype=np.int32)
    labels[1::2] = tokens
    # Distinct labels can skip the intervening blank. Consecutive wildcards are
    # separate script words, so each can consume its own contiguous frames.
    skip = np.zeros(len(labels), dtype=bool)
    skip[3::2] = (labels[3::2] != labels[1:-2:2]) | (labels[3::2] == STAR)
    wildcard = labels == STAR
    safe_labels = np.where(wildcard, blank, labels)
    star_scores = None
    if wildcard.any():
        nonblank = np.arange(vocab_size) != blank
        star_scores = np.maximum(log_probs[:, nonblank].max(axis=1), log_probs[:, blank] - 1.0) - 0.15
    history = np.empty((frame_count, len(labels)), dtype=np.uint8)
    previous = np.full(len(labels), -np.inf, dtype=np.float32)
    previous[0] = 0
    incoming = np.full((3, len(labels)), -np.inf, dtype=np.float32)
    for frame, weights in enumerate(log_probs):
        incoming[0] = previous
        incoming[1, 1:] = previous[:-1]
        incoming[2, 2:] = np.where(skip[2:], previous[:-2], -np.inf)
        history[frame] = incoming.argmax(axis=0)
        emission = weights[safe_labels]
        if star_scores is not None:
            emission[wildcard] = star_scores[frame]
        previous = incoming.max(axis=0) + emission
    state = int(previous[-2:].argmax()) + len(labels) - 2
    if not np.isfinite(previous[state]):
        raise ValueError("The full script cannot be aligned to the available CTC frames.")
    path = np.full(frame_count, STAR, dtype=np.int32)
    for frame in range(frame_count - 1, -1, -1):
        if state % 2:
            path[frame] = state // 2
        state -= int(history[frame, state])
    return path


def align_words(log_probs: np.ndarray, edges: np.ndarray, words: list[str],
                vocab: dict[str, int], blank: int) -> list[dict]:
    tokens = []
    owners = []
    log_probs, edges = np.asarray(log_probs), np.asarray(edges)
    if (log_probs.ndim != 2 or edges.shape != (len(log_probs) + 1,)
            or not np.isfinite(edges).all() or edges[0] < 0 or not np.all(np.diff(edges) > 0)):
        raise ValueError("Frame edges must be finite, nonnegative, and strictly increasing.")
    delimiter = vocab.get("|")
    for index, word in enumerate(words):
        if index and delimiter is not None:
            tokens.append(delimiter)
            owners.append(STAR)
        labels = word_tokens(word, vocab)
        tokens.extend(labels)
        owners.extend([index] * len(labels))
    path = ctc_viterbi(log_probs, tokens, blank)
    token_frames = np.flatnonzero(path != STAR)
    word_ids = np.asarray(owners)[path[token_frames]]
    rows = []
    for index, word in enumerate(words):
        frames = token_frames[word_ids == index]
        labels = np.asarray(tokens)[path[frames]]
        wildcard_mask = labels == STAR
        safe = np.where(wildcard_mask, blank, labels)
        scores = log_probs[frames, safe].astype(float, copy=True)
        if wildcard_mask.any():
            nonblank = np.arange(log_probs.shape[1]) != blank
            wf = frames[wildcard_mask]
            speech = log_probs[wf][:, nonblank].max(axis=1)
            silence = log_probs[wf, blank]
            scores[wildcard_mask] = np.where(speech >= silence - 1, speech, silence)
        rows.append({"word": word, "plain": plain_text(word), "start": float(edges[frames[0]]),
                     "end": float(edges[frames[-1] + 1]), "score": float(scores.mean())})
    return rows


def windows(length: int, pauses, hop: int):
    """Yield overlapped input windows with disjoint output ownership intervals."""
    if not 1 <= hop <= RATE:
        raise ValueError("Invalid CTC frame hop.")
    context = round(0.6 * RATE / hop) * hop
    max_core = (25 * RATE - 2 * context) // hop * hop
    min_core = (max_core - 4 * RATE) // hop * hop
    silence = sorted(round((a + b) / 2 * RATE / hop) * hop for a, b in pauses)
    start = 0
    while start < length:
        end = length
        if end - start > max_core:
            end = max((mid for mid in silence if start + min_core <= mid <= start + max_core),
                      default=start + max_core)
        yield max(0, start - context), min(length, end + context), start, end
        start = end
