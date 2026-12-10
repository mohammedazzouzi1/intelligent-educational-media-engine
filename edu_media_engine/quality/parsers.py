"""Pure parsers for FFmpeg diagnostics."""

import json
import re

NUMBER = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
SILENCE_EVENT = re.compile(rf"silence_(start|end):\s*({NUMBER})")
LOUDNESS_FIELDS = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")


def parse_silences(log: str, duration: float) -> list[tuple[float, float]]:
    pauses = []
    start = None
    for match in SILENCE_EVENT.finditer(log):
        event, value = match.groups()
        time = min(duration, max(0.0, float(value)))
        if event == "start":
            start = time
        elif start is not None:
            if time > start:
                pauses.append((start, time))
            start = None
    if start is not None and duration > start:
        pauses.append((start, duration))
    return pauses


def parse_loudness(log: str) -> dict[str, float]:
    decoder = json.JSONDecoder()
    for match in reversed(list(re.finditer(r'\{\s*"input_i"\s*:', log))):
        try:
            value, _ = decoder.raw_decode(log[match.start():])
            return {key: float(value[key]) for key in LOUDNESS_FIELDS}
        except (ValueError, KeyError, TypeError):
            continue
    raise ValueError("FFmpeg loudnorm measurements are missing or incomplete.")
