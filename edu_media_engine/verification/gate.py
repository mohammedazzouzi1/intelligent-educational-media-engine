"""Evaluate human-annotated claims and depictions against a local policy."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re


@dataclass(frozen=True)
class Finding:
    subject: str
    code: str
    passed: bool
    detail: str
    source_count: int | None = None


def _minimum(value):
    if type(value) is not int or value < 1:
        raise ValueError("Source thresholds must be positive integers.")
    return value


def load_policy(path: Path) -> dict:
    """Load a UTF-8 JSON policy and validate its thresholds and selectors."""
    policy = json.loads(Path(path).read_text(encoding="utf-8"))
    _minimum(policy["minimum_independent_sources"])
    for section in ("restricted_topics", "forbidden_depictions"):
        for rule in policy.get(section, []):
            if not rule["id"] or not (rule.get("tag") or rule.get("pattern")):
                raise ValueError("Each rule needs an ID and a tag or pattern.")
            if "pattern" in rule:
                re.compile(rule["pattern"], re.IGNORECASE)
            if section == "restricted_topics":
                _minimum(rule["minimum_independent_sources"])
    return policy


def _matches(rule, tags, text):
    tag = rule.get("tag")
    tag_match = bool(tag) and not isinstance(tags, str) and (tag in tags)
    return tag_match or bool(
        rule.get("pattern") and re.search(rule["pattern"], text, re.IGNORECASE)
    )


def verify(script: dict, policy: dict, sources: dict, scenes=()) -> dict:
    """Return per-item findings. The source registry groups citations by origin."""
    minimum = _minimum(policy["minimum_independent_sources"])
    findings = []
    line_counts = {}
    for claim in script.get("claims", []):
        subject = claim["id"]
        groups = set()
        for reference in dict.fromkeys(claim.get("support", [])):
            source = sources.get(reference, {})
            origin = source.get("independence_group", "").strip().casefold()
            if origin:
                groups.add(origin)
            else:
                findings.append(Finding(subject, "unknown_source", False, f"Unregistered source {reference!r}."))
        count = len(groups)
        for line_id in claim.get("lines", []):
            line_counts[line_id] = min(count, line_counts.get(line_id, count))
        findings.append(Finding(subject, "claim_sources", count >= minimum,
                                f"Found {count} independent sources. Required {minimum}.", count))
        for rule in policy.get("restricted_topics", []):
            if _matches(rule, claim.get("tags", ()), claim["text"]):
                needed = _minimum(rule["minimum_independent_sources"])
                findings.append(Finding(subject, rule["id"], count >= needed,
                                        f"Found {count} independent sources. Required {needed}.", count))

    for line in script.get("narration", []):
        subject = line["id"]
        text = " ".join(clause["text"] for clause in line.get("clauses", []))
        rules = [rule for rule in policy.get("restricted_topics", ())
                 if _matches(rule, line.get("tags", ()), text)]
        if (line.get("kind", "fact") == "fact" or rules) and subject not in line_counts:
            findings.append(Finding(subject, "uncovered_line", False, "Narration needs a registered claim."))
        for rule in rules:
            needed = _minimum(rule["minimum_independent_sources"])
            count = line_counts.get(subject, 0)
            findings.append(Finding(subject, rule["id"], count >= needed,
                                    f"Found {count} independent sources. Required {needed}.", count))
    for index, detail in enumerate(script.get("unverified_details", []), 1):
        findings.append(Finding(str(index), "unverified_detail", False, detail))
    for scene in scenes:
        for rule in policy.get("forbidden_depictions", []):
            if _matches(rule, scene.get("depiction_tags", ()), scene.get("visual_description", "")):
                findings.append(Finding(scene["scene_id"], rule["id"], False, "Depiction forbidden by policy."))
    return {"passed": all(finding.passed for finding in findings),
            "findings": [asdict(finding) for finding in findings]}
