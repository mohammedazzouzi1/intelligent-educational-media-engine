"""Partition aligned words into measured caption pages."""

from functools import lru_cache
import re

PHRASE_END = re.compile(r'[،.؟?:؛!]["»”’\])}]*$')
SENTENCE_END = re.compile(r'[.؟?!]["»”’\])}]*$')
CAPTION_BAND_TOP = 1450
CAPTION_BAND_BOTTOM = 1616
CAPTION_FONT_SIZE = 50
CAPTION_LINE_GAP = 8
CAPTION_PADDING = 8
MAX_PAGE_SECONDS = 3.2
MAX_PAGE_WORDS = 8


def timed_pages(words, first, stop, width, max_width):
    """Choose a legal partition before ranking its cuts by conjunction and pause."""
    best = {stop: []}
    minimum = min(2, stop - first)
    for start in range(stop - minimum, first - 1, -1):
        options = []
        for end in range(start + minimum, min(stop, start + MAX_PAGE_WORDS) + 1):
            if end not in best or words[end - 1]["end"] - words[start]["start"] > MAX_PAGE_SECONDS + 1e-9:
                continue
            phrase = [word["plain"] for word in words[start:end]]
            # Prefer balanced lines when both lines fit. A short line is legal
            # when the page as a whole still contains at least two words.
            splits = [*range(len(phrase) - 2, 1, -1), len(phrase), len(phrase) - 1, 1]
            for middle in splits:
                lines = [" ".join(part) for part in (phrase[:middle], phrase[middle:]) if part]
                if all(width(line) <= max_width for line in lines):
                    break
            else:
                continue
            tail = best[end]
            conjunction = end < stop and words[end]["plain"].casefold().strip(",") in {"and", "but", "or"}
            gap = words[end]["start"] - words[end - 1]["end"] if end < stop else 0.0
            options.append((len(tail) + 1, not conjunction, -round(gap, 6), -end, [
                {"first_word": start, "last_word": end - 1, "text": "\n".join(lines)}, *tail,
            ]))
        if options:
            best[start] = min(options, key=lambda option: option[:4])[-1]
    return best.get(first)


def build_cues(words: list[dict], duration: float, width, max_width: float) -> list[dict]:
    if not duration > 0 or not max_width > 0:
        raise ValueError("Caption duration and width must be positive.")
    previous_end = 0.0
    for word in words:
        if not previous_end <= word["start"] < word["end"] <= duration:
            raise ValueError("Word timings must be ordered and stay inside the narration.")
        previous_end = word["end"]
    measured_width = lru_cache(maxsize=None)(width)
    groups = []
    start = 0
    for index, word in enumerate(words, 1):
        if SENTENCE_END.search(word["plain"]) or index == len(words):
            groups.append((start, index))
            start = index

    pages = []
    for start, stop in groups:
        cuts = [start]
        for index in range(start + 1, stop):
            previous = words[index - 1]
            if PHRASE_END.search(previous["plain"]) or words[index]["start"] - previous["end"] >= 0.25:
                cuts.append(index)
        cuts.append(stop)
        # Merge single-word fragments with adjacent words.
        # Longer fragments retain their punctuation and pause breaks.
        for index in range(len(cuts) - 2, -1, -1):
            if cuts[index + 1] - cuts[index] == 1 and len(cuts) > 2:
                del cuts[max(1, index)]
        sentence_pages = []
        for first, last in zip(cuts, cuts[1:]):
            split = timed_pages(words, first, last, measured_width, max_width)
            if split is None:
                # Reconsider optional phrase cuts if they made a legal partition impossible.
                sentence_pages = timed_pages(words, start, stop, measured_width, max_width)
                if sentence_pages is None:
                    raise ValueError(f"Caption sentence cannot fit from word {start} through {stop - 1}.")
                break
            sentence_pages.extend(split)
        pages.extend(sentence_pages)

    for index, cue in enumerate(pages):
        first = words[cue["first_word"]]["start"]
        last = min(duration, words[cue["last_word"]]["end"])
        next_start = words[pages[index + 1]["first_word"]]["start"] if index + 1 < len(pages) else duration
        start = max(0.0, first - 0.05)
        if index:
            previous = pages[index - 1]
            # Keep previous cue positive-duration even when cues begin near t=0.
            prev_min_end = max(previous["start"] + 0.01, words[previous["last_word"]]["end"])
            if start < prev_min_end:
                start = max(first, prev_min_end)
            # End the outgoing page at the incoming page's aligned lead-in.
            if start - previous["end"] < 0.20:
                previous["end"] = start
        cue.update(start=start, end=min(duration, last + min(0.25, max(0.0, next_start - last))))
    return pages
