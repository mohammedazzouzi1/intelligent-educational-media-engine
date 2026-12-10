import copy
from pathlib import Path
import unittest

from edu_media_engine.demo import example_script
from edu_media_engine.planning import motion_director as md
from edu_media_engine.planning.scene_planner import plan, segments
from edu_media_engine.verification.gate import load_policy, verify


EVENTS = (
    {"id": "comparison", "patterns": ["planet sizes", "wider"], "mode": md.FULL, "recipe": "table"},
    {"id": "mass", "patterns": ["heavier"], "mode": md.CINE, "recipe": "table"},
)
POLICY = Path(__file__).resolve().parents[1] / "config" / "policy.example.json"


class PlannerTests(unittest.TestCase):
    def test_timeline_is_contiguous_and_narration_is_preserved(self):
        script = example_script()
        result = plan(script, EVENTS)
        scenes = result["scenes"]
        self.assertEqual(len(scenes), 3)
        self.assertEqual([s["start"] for s in scenes], [0, 1.62, 3.28])
        self.assertEqual([s["end"] for s in scenes], [1.62, 3.28, 5.4])
        self.assertEqual([s["narration"] for s in scenes],
                         [line["clauses"][0]["text"] for line in script["narration"]])
        self.assertTrue(result["director_report"]["ok"])
        self.assertTrue(all(a["camera_movement"] != b["camera_movement"] for a, b in zip(scenes, scenes[1:])))

    def test_ellipses_merge_short_segments_in_the_same_line(self):
        script = {"narration": [{"id": "opening", "clauses": [
            {"text": "Go... Count the inner planets", "start": 0, "end": 3}
        ]}]}
        self.assertEqual(segments(script), [{"line": "opening", "kind": "fact",
                                            "text": "Go Count the inner planets", "start": 0, "end": 3}])

    def test_storyboard_keeps_fixed_camera_and_rejects_missing_clauses(self):
        script = example_script()
        storyboard = {"scenes": [
            {"id": "intro", "clauses": ["opening.0"], "camera_movement": "orbit", "recipe": "table"},
            {"id": "facts", "clauses": ["sizes.0", "mass.0"], "recipe": "table"},
        ]}
        scenes = plan(script, storyboard=storyboard)["scenes"]
        self.assertEqual(scenes[0]["camera_movement"], "orbit")
        self.assertEqual(scenes[1]["start"], 1.62)
        storyboard["scenes"][1]["clauses"].pop()
        with self.assertRaises(ValueError):
            plan(script, storyboard=storyboard)

    def test_unmatched_fact_requires_direction(self):
        result = plan(example_script(), EVENTS[:1])
        self.assertTrue(result["scenes"][-1]["needs_direction"])
        self.assertFalse(result["director_report"]["ok"])

    def test_director_forces_actions_and_prevents_long_stills(self):
        actions = [{"scene_id": "A", "duration": 3, "mode": md.STILL, "must_animate": True},
                   {"scene_id": "B", "duration": 7, "mode": md.STILL}]
        md.direct({"scenes": actions})
        self.assertEqual([scene["mode"] for scene in actions], [md.FULL, md.CINE])
        slideshow = md.direct({"scenes": [{"scene_id": "A", "duration": 4, "mode": md.STILL}]})
        self.assertFalse(slideshow["director_report"]["ok"])


class GateTests(unittest.TestCase):
    def setUp(self):
        self.script = example_script()
        self.policy = load_policy(POLICY)
        self.sources = {"fixture-reference-a": {"independence_group": "A"},
                        "fixture-reference-b": {"independence_group": "B"},
                        "fixture-copy": {"independence_group": " a "}}

    def test_requires_independent_origins_and_reports_both_claims(self):
        report = verify(self.script, self.policy, self.sources)
        self.assertFalse(report["passed"])
        claims = [row for row in report["findings"] if row["code"] == "claim_sources"]
        self.assertEqual([(row["passed"], row["source_count"]) for row in claims], [(True, 2), (False, 0)])
        self.script["claims"][0]["support"] = ["fixture-reference-a", "fixture-copy", "fixture-copy"]
        self.assertEqual(verify(self.script, self.policy, self.sources)["findings"][0]["source_count"], 1)

    def test_flags_unknown_references_uncovered_facts_and_depictions(self):
        self.script["claims"].pop()
        self.script["claims"][0]["support"].append("unknown")
        report = verify(self.script, self.policy, self.sources,
                        [{"scene_id": "S01", "depiction_tags": ["real_private_individual"]}])
        failed = {row["code"] for row in report["findings"] if not row["passed"]}
        self.assertEqual(failed, {"unknown_source", "uncovered_line", "private_individual"})

    def test_restricted_narration_applies_stricter_policy_even_if_claim_is_untagged(self):
        policy = copy.deepcopy(self.policy)
        self.script["claims"][1]["support"] = self.script["claims"][0]["support"].copy()
        self.assertTrue(verify(self.script, policy, self.sources)["passed"])
        policy["restricted_topics"][0]["minimum_independent_sources"] = 3
        self.script["narration"][2]["tags"] = ["medical_advice"]
        failures = [row["code"] for row in verify(self.script, policy, self.sources)["findings"] if not row["passed"]]
        self.assertEqual(failures, ["medical_advice"])
