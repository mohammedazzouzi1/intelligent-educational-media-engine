"""Easing and cue-relative clocks shared by procedural scenes."""


REVEAL_SECONDS = 0.32


def clamp(value, low=0.0, high=1.0):
    return min(high, max(low, value))


def sm(value):
    u = clamp(value)
    return u * u * (3 - 2 * u)


def eout(value):
    return 1 - (1 - clamp(value)) ** 3


def pop(elapsed, duration=REVEAL_SECONDS):
    """Ease opacity and slide distance into a stable resting position."""
    progress = elapsed / duration
    return sm(progress), 18 * (1 - eout(progress))


def reveal_clock(t, starts=None):
    """Return a function that computes elapsed time from named reveal cues."""
    return lambda label, default: t - (starts or {}).get(label, default)
