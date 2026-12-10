"""Deterministic synthesized effects and narration-relative mixing."""

import numpy as np

RATE = 48_000
EVENT_ASSET = {"hook": "impact", "transition": "whoosh", "info": "pop",
               "number": "tick", "date": "tick", "comparison": "reveal"}
# Effect peak relative to the local narration RMS, per asset (all stay below the voice level).
RELATIVE_PEAK_DB = {"impact": -7.0, "whoosh": -9.0, "pop": -11.0, "tick": -11.0, "reveal": -11.0}
MIN_SMALL_SPACING = 3.0   # seconds between pops/ticks/reveals (avoid repetitive accents)
MIN_WHOOSH_SPACING = 4.0
SECONDS_PER_EFFECT = 4.0  # average density cap
RELATIVE_AMBIENCE = 10 ** (-30 / 20)


def band_noise(rng, length: int, low: float, high: float) -> np.ndarray:
    frequencies = np.fft.rfftfreq(length, 1 / RATE)
    response = (frequencies / (frequencies + low)) ** 4 / (1 + (frequencies / high) ** 6)
    return np.fft.irfft(np.fft.rfft(rng.normal(size=length)) * response, n=length)


def generate_assets() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(61206)

    def time(duration):
        return np.arange(round(RATE * duration)) / RATE

    def fade(t, attack, release):
        return np.sin(np.pi / 2 * np.minimum(1, t / attack)) ** 2 * (
            np.sin(np.pi / 2 * np.minimum(1, (t[-1] - t) / release)) ** 2)

    t = time(0.50)
    hz = 55 + 25 * np.exp(-t / 0.065)
    impact = np.sin(2 * np.pi * np.cumsum(hz) / RATE) * np.exp(-t / 0.11)
    impact += 0.12 * band_noise(rng, len(t), 230, 1100) * np.exp(-t / 0.014)
    impact *= fade(t, 0.004, 0.11)

    t = time(0.42)
    sweep = t / t[-1]
    whoosh = ((1 - sweep) * band_noise(rng, len(t), 220, 850)
              + sweep * band_noise(rng, len(t), 700, 2400))
    whoosh *= fade(t, 0.09, 0.15)

    t = time(0.072)
    pop = np.sin(2 * np.pi * 420 * t) * np.exp(-t / 0.024) * fade(t, 0.005, 0.026)
    t = time(0.015)
    tick = np.sin(2 * np.pi * 1450 * t) * np.exp(-t / 0.004) * fade(t, 0.001, 0.005)
    t = time(0.12)
    reveal = np.sin(2 * np.pi * (650 * t + 1500 * t**2)) * fade(t, 0.018, 0.070)
    t = time(8)
    ambience = band_noise(rng, len(t), 110, 850) * fade(t, 0.030, 0.030)

    raw = dict(impact=impact, whoosh=whoosh, pop=pop, tick=tick, reveal=reveal, ambience=ambience)
    return {name: (samples / np.max(np.abs(samples))).astype(np.float32) for name, samples in raw.items()}


def rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64)))) if samples.size else 0.0


def build_tracks(narration: np.ndarray, total_samples: int, events: list[dict],
                 enabled: bool = True) -> tuple[np.ndarray, list[dict]]:
    """Return 48 kHz effect and room-tone tracks, exactly zero beyond narration."""
    end = len(narration)
    tracks = np.zeros((total_samples, 2), dtype=np.float32)
    level = rms(narration)
    if not enabled or not level:
        return tracks, []
    assets = generate_assets()
    placements = []
    budget = int(end // (SECONDS_PER_EFFECT * RATE))
    # Two passes: structural events (hook, transitions) first so detail accents can never
    # crowd them out of the density budget; then details chronologically in the gaps left.
    priority = {"hook": 0, "transition": 1, "comparison": 2, "date": 3, "number": 4, "info": 5}
    structural = [i for i, e in enumerate(events) if e["kind"] in ("hook", "transition")]
    details = [i for i, e in enumerate(events) if e["kind"] not in ("hook", "transition")]
    order = (sorted(structural, key=lambda i: (events[i]["t"], priority[events[i]["kind"]]))
             + sorted(details, key=lambda i: (events[i]["t"], priority[events[i]["kind"]])))
    spans = []  # (start, stop, asset, t) of placed effects

    def conflicts(start, stop, asset, t):
        small = asset in {"pop", "tick", "reveal"}
        for other_start, other_stop, other_asset, other_t in spans:
            if start < other_stop and other_start < stop:
                return True
            if small and other_asset in {"pop", "tick", "reveal"} and abs(t - other_t) < MIN_SMALL_SPACING:
                return True
            if asset == "whoosh" and other_asset == "whoosh" and abs(t - other_t) < MIN_WHOOSH_SPACING:
                return True
        return False

    for event_index in order:
        if len(placements) >= budget:
            break
        event = events[event_index]
        kind = event["kind"]
        t = event["t"]
        asset = EVENT_ASSET[kind]
        start = round(t * RATE)
        samples = assets[asset]
        stop = start + len(samples)
        if start < 0 or stop > end or conflicts(start, stop, asset, t):
            continue
        peak = rms(narration[max(0, start - RATE // 10):min(end, start + RATE // 5)]) * 10 ** (RELATIVE_PEAK_DB[asset] / 20)
        if not peak:
            continue
        tracks[start:stop, 0] = samples * (peak / np.max(np.abs(samples)))
        nonzero = np.flatnonzero(tracks[start:stop, 0])
        onset = start + int(nonzero[0])
        spans.append((start, stop, asset, t))
        placements.append({"kind": kind, "t": onset / RATE, "event": event_index,
                           "samples": int(nonzero[-1] - nonzero[0] + 1)})
    placements.sort(key=lambda placement: placement["t"])

    room = assets["ambience"]
    hop = RATE // 10
    positions = list(range(0, end, hop))
    duck = [1 / (1 + 3 * rms(narration[max(0, pos - hop):min(end, pos + hop)]) / level)
            for pos in positions]
    tone = np.resize(room, end) * (level * RELATIVE_AMBIENCE / rms(room))
    tone *= np.interp(np.arange(end), positions, duck)
    fade = min(end // 2, RATE // 20)
    if fade:
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        tone[:fade] *= ramp
        tone[-fade:] *= ramp[::-1]
    tracks[:end, 1] = tone
    return tracks, placements


def mix_tracks(source: np.ndarray, narration_samples: int, events: list[dict], enabled: bool = True):
    tracks, placements = build_tracks(source[:narration_samples], len(source), events, enabled)
    mixed = np.asarray(source, dtype=np.float32).copy()
    mixed[:narration_samples] += tracks[:narration_samples].sum(axis=1)
    return mixed, tracks, placements
