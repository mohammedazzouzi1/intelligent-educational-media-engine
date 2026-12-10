"""Turn measured narration clauses into a motion-directed scene plan."""

from copy import deepcopy
from math import isfinite
import re

from ..animation.arabic_norm import plain
from . import motion_director as director


MIN_SEG = 1.0
TAIL = 0.6


def match_event(text, events):
    for event in events:
        if any(re.search(pattern, plain(text), re.IGNORECASE) for pattern in event["patterns"]):
            return event
    return None


def segments(script):
    """Split ellipses proportionally within measured clauses and merge short pieces."""
    result = []
    previous = 0.0
    for line in script["narration"]:
        pieces = []
        for clause in line["clauses"]:
            start, end = clause["start"], clause["end"]
            parts = [part.strip() for part in re.split(r"…|\.\.\.", clause["text"]) if part.strip()]
            if not parts or not previous <= start < end or not isfinite(end):
                raise ValueError("Narration clauses need text and ordered, finite timings.")
            previous = end
            weights = [max(1, len(plain(part))) for part in parts]
            total = sum(weights)
            consumed = 0
            for part, weight in zip(parts, weights):
                begin = start + (end - start) * consumed / total
                consumed += weight
                stop = end if consumed == total else start + (end - start) * consumed / total
                pieces.append(dict(line=line["id"], kind=line.get("kind", "fact"),
                                   text=part, start=begin, end=stop))
        index = 0
        while index < len(pieces):
            piece = pieces[index]
            if piece["end"] - piece["start"] >= MIN_SEG or len(pieces) == 1:
                index += 1
                continue
            left = min(index, len(pieces) - 2)
            first, second = pieces[left:left + 2]
            first.update(text=f"{first['text']} {second['text']}", end=second["end"])
            del pieces[left + 1]
            index = left
        result.extend(pieces)
    return result


def plan_storyboard(script, storyboard):
    """Use an explicit scene-to-clause map with each clause assigned once in order."""
    segments = {
        f"{line['id']}.{index}": (line, clause)
        for line in script["narration"]
        for index, clause in enumerate(line["clauses"])
    }
    scenes = storyboard["scenes"]
    used = [key for scene in scenes for key in scene["clauses"]]
    if not scenes or any(not scene["clauses"] for scene in scenes) or used != list(segments):
        raise ValueError("Storyboard scenes must cover all narration clauses in order.")
    final_end = script.get("audio", {}).get("end", segments[used[-1]][1]["end"] + TAIL)
    output = []
    for index, shot in enumerate(scenes):
        keys = shot["clauses"]
        line, clause = segments[keys[0]]
        start = clause["start"] if index else 0.0
        end = segments[scenes[index + 1]["clauses"][0]][1]["start"] if index + 1 < len(scenes) else final_end
        if not 0 <= start < end or not isfinite(end) or end < segments[keys[-1]][1]["end"]:
            raise ValueError("Invalid storyboard scene timing.")
        scene = deepcopy(shot)
        scene.update(scene_id=scene.pop("id"), line=line["id"], line_kind=line.get("kind", "fact"),
                     narration=" ".join(segments[key][1]["text"] for key in keys),
                     start=start, end=end, duration=end - start, camera_fixed=True,
                     mode=scene.get("mode", director.CINE))
        output.append(scene)
    return director.direct(dict(story_id=script["id"], duration=final_end, scenes=output))


def plan(script, events=(), *, storyboard=None):
    """Match clause text to the ordered visual lexicon and direct the resulting scenes."""
    pieces = segments(script)
    if not pieces:
        raise ValueError("A scene plan needs timed narration.")
    if storyboard is not None:
        return plan_storyboard(script, storyboard)
    events = tuple(events)
    final_end = max(script.get("audio", {}).get("end", 0), pieces[-1]["end"] + TAIL)
    if not isfinite(final_end):
        raise ValueError("Plan duration must be finite.")
    scenes = []
    for index, piece in enumerate(pieces):
        start = piece["start"] if index else 0.0
        end = pieces[index + 1]["start"] if index + 1 < len(pieces) else final_end
        match = match_event(piece["text"], events)
        event = deepcopy(match) if match else {}
        if piece["text"].endswith(("?", "؟")):
            event.update(event.get("question_variant", {}))
        scene = {key: value for key, value in event.items() if key not in {"id", "patterns", "question_variant"}}
        scene.update(scene_id=f"S{index + 1:02d}", line=piece["line"], line_kind=piece["kind"],
                     narration=piece["text"], start=start, end=end, duration=end - start,
                     mode=event.get("mode", director.CINE), event=event.get("id"),
                     needs_direction=match is None, recipe=event.get("recipe"),
                     params=event.get("params", {}))
        scenes.append(scene)
    return director.direct(dict(story_id=script["id"], duration=final_end, scenes=scenes))
