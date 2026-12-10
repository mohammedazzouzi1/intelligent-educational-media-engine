"""Check cue timing and compare measured effect onsets with planned events."""

import numpy as np

from ..rendering.sfx import RATE


def check_cues(cues, words, duration):
    errors = []
    max_offset = 0.0
    next_word = 0
    previous_end = 0.0
    for index, cue in enumerate(cues, 1):
        first, last = cue["first_word"], cue["last_word"]
        if not 0 <= first <= last < len(words):
            errors.append(f"Cue {index} has invalid word indices.")
            continue
        start, end = cue["start"], cue["end"]
        offset = abs(start - words[first]["start"])
        max_offset = max(max_offset, offset)
        next_start = cues[index]["start"] if index < len(cues) else duration
        if (offset > 0.12 or end < min(words[last]["end"], next_start) - 0.02
                or not previous_end <= start < end <= duration):
            errors.append(f"Cue {index} misses its word timing at {words[first]['start']:.3f}s.")
        shown = cue["text"].split()
        if first != next_word or shown != [word["plain"] for word in words[first:last + 1]]:
            errors.append(f"Cue {index} differs from its aligned script words.")
        next_word, previous_end = last + 1, end
    if next_word != len(words):
        errors.append("The cues do not cover every aligned word.")
    return errors, max_offset


def check_audio(tracks, placements, events, narration_samples, audio_samples):
    errors = []
    if (tracks.shape != (audio_samples, 2) or not 0 < narration_samples <= audio_samples
            or not np.isfinite(tracks).all()):
        raise ValueError("The SFX QC track has the wrong sample count, channels, or values.")
    protected = tracks[narration_samples:]
    energy = float(np.sum(np.square(protected, dtype=np.float64)))
    if np.any(protected):
        errors.append("The SFX track has nonzero samples after narration.")
    used = set()
    covered = np.zeros(len(tracks), dtype=bool)
    max_offset = 0.0
    for placement in placements:
        index = placement["event"]
        if not 0 <= index < len(events) or index in used:
            errors.append("An SFX placement has no unique matching event.")
            continue
        used.add(index)
        event = events[index]
        kind = placement["kind"]
        if kind != event["kind"]:
            errors.append(f"SFX kind differs from event {index}.")
            continue
        # Recover the actual onset from the rendered effect channel. Room
        # tone has its own channel in the QC WAV and is checked above.
        start = round(placement["t"] * RATE)
        stop = start + placement["samples"]
        if not 0 <= start < stop <= narration_samples:
            errors.append(f"SFX placement is outside narration at {event['t']:.3f}s.")
            continue
        onset = np.flatnonzero(tracks[start:stop, 0])
        if not len(onset):
            errors.append(f"Missing SFX for {kind} at {event['t']:.3f}s.")
            continue
        actual = (start + int(onset[0])) / RATE
        offset = abs(actual - event["t"])
        max_offset = max(max_offset, offset)
        if offset > 0.020 or abs(actual - placement["t"]) > 1 / RATE:
            errors.append(f"SFX onset misses {kind} at {event['t']:.3f}s.")
        covered[start:stop] = True
    if np.any(tracks[~covered, 0]):
        errors.append("The rendered effect channel contains unlogged placements.")
    return errors, max_offset, energy
