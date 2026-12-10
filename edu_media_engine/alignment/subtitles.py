"""Serialize and validate subtitle sidecars."""

from ..rendering.common import atomic_text
from .text import plain_text, script_words


def timestamp(seconds: float, ass: bool = False) -> str:
    scale = 100 if ass else 1000
    whole, frac = divmod(round(seconds * scale), scale)
    hours, rest = divmod(whole, 3600)
    minutes, sec = divmod(rest, 60)
    if ass:
        return f"{hours}:{minutes:02}:{sec:02}.{frac:02}"
    return f"{hours:02}:{minutes:02}:{sec:02},{frac:03}"


def srt_text(cues: list[dict]) -> str:
    return "\n".join(f"{i}\n{timestamp(cue['start'])} --> {timestamp(cue['end'])}\n{cue['text']}\n"
                     for i, cue in enumerate(cues, 1))


def ass_text(cues: list[dict]) -> str:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
Language: en
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial,44,&H00DEF4FF,&H00DEF4FF,&H001E2606,&H001E2606,-1,0,0,0,100,100,0,0,1,3,0,2,76,152,340,-1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for cue in cues:
        if round(cue["end"] * 100) <= round(cue["start"] * 100):
            raise ValueError("ASS cue must occupy at least one centisecond.")
        text = cue["text"].replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")
        events.append(f"Dialogue: 0,{timestamp(cue['start'], True)},{timestamp(cue['end'], True)},"
                      f"Caption,,0,0,0,,{text}\n")
    return header + "".join(events)


def coverage_errors(cues, duration, script=None):
    """Check ordering and script coverage while allowing gaps between spoken cues."""
    if not cues or duration <= 0:
        return ["Subtitle coverage is empty."]
    errors = []
    previous_end = 0.0
    for index, cue in enumerate(cues, 1):
        start, end, text = cue["start"], cue["end"], cue["text"]
        if not previous_end <= start < end <= duration:
            errors.append(f"Subtitle {index} has overlapping or invalid timing.")
        lines = text.splitlines()
        if not 1 <= len(lines) <= 2 or any(not line.strip() for line in lines):
            errors.append(f"Subtitle {index} must contain one or two nonempty lines.")
        previous_end = end
    if script is not None:
        shown = [word for cue in cues for word in cue["text"].split()]
        if shown != [plain_text(word) for word in script_words(script)]:
            errors.append("Subtitle text differs from the script.")
    return errors


def write_subtitles(directory, stem, cues):
    """Write matching ASS and SRT files after serializing both sidecars."""
    if not isinstance(stem, str) or not stem or "/" in stem or "\\" in stem or ".." in stem:
        raise ValueError("Subtitle stem must be a plain filename without path separators.")
    ass, srt = ass_text(cues), srt_text(cues)
    atomic_text(directory / f"{stem}.ass", ass)
    atomic_text(directory / f"{stem}.srt", srt)
