"""Paired recommendation comparison: missingness, clustering, inference guards, CLI."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stats


def row(qid, label="absent", group="treatment", lang="ko", run=1, **extra):
    return {"query_id": qid, "lang": lang, "run": run, "group": group,
            "recommendation_label": label, "model": "model-1", "mentioned": label != "absent",
            "cited": False, "rank": 1 if label != "absent" else None, "competitors_mentioned": [], **extra}


class Comparison(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.before = self.root / "before.jsonl"
        self.after = self.root / "after.jsonl"

    def write(self, before, after):
        for path, rows in ((self.before, before), (self.after, after)):
            path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

    def compare(self, before, after, lang="ko"):
        self.write(before, after)
        result = stats.compare(SimpleNamespace(before=self.before, after=self.after, lang=lang))
        # The new schema must serialize without NaN or Infinity, including empty cases.
        json.dumps(result, allow_nan=False)
        return result

    def cohorts(self, count=5):
        before, after = [], []
        for group in ("treatment", "control"):
            for i in range(count):
                qid = f"{group}{i}"
                before.append(row(qid, group=group))
                after.append(row(qid, "recommended" if group == "treatment" else "absent", group=group))
        return before, after

    def test_known_increase_decrease_and_zero_difference(self):
        before, after = self.cohorts()
        result = self.compare(before, after)
        self.assertEqual(result["score_version"], stats.SCORE_VERSION)
        self.assertEqual(result["comparison_version"], stats.COMPARISON_VERSION)
        self.assertEqual(result["diff_in_diff_recommendation_score"], 100)
        self.assertEqual(result["diff_in_diff_ci95"], (100, 100))
        self.assertEqual(result["inference_status"], "increase")
        self.assertEqual(result["diff_in_diff_unknown_range"], [100, 100])
        self.assertNotIn("diff_in_diff_visibility", result)
        reverse = self.compare(after, before)
        self.assertEqual(reverse["diff_in_diff_recommendation_score"], -100)
        self.assertEqual(reverse["inference_status"], "decrease")
        equal = self.compare(before, before)
        self.assertEqual(equal["diff_in_diff_recommendation_score"], 0)
        self.assertEqual(equal["inference_status"], "inconclusive")

    def test_same_matched_cohort_for_point_estimate_and_ci(self):
        before = [row("q1"), row("q2"), row("before-only", "recommended")]
        after = [row("q1"), row("q2"), row("after-only")]
        result = self.compare(before, after)
        group = result["by_group"]["treatment"]
        self.assertEqual(group["delta_recommendation_score"], 0)
        self.assertEqual(group["delta_recommendation_score_ci95"], (0, 0))
        self.assertEqual((group["n_available_before"], group["n_pairs"], group["n_queries"]), (3, 2, 2))
        self.assertEqual(result["excluded"]["before"]["unmatched"],
                         [{"query_id": "before-only", "lang": "ko", "run": 1}])
        self.assertIn("unmatched_responses", group["inference_reasons"])
        before, after = self.cohorts()
        before.append(row("extra"))
        self.assertEqual(self.compare(before, after)["inference_status"], "review_required")

    def test_run_and_language_must_match_and_all_clusters_by_query(self):
        before = [row("q", "recommended", run=1), row("q", run=2), row("q", lang="en")]
        after = [row("q", "recommended", run=2), row("q", run=3), row("q", lang="en")]
        result = self.compare(before, after, lang="all")
        group = result["by_group"]["treatment"]
        self.assertEqual(group["n_pairs"], 2)
        self.assertEqual(group["n_queries"], 1)  # translated variants are not independent questions
        self.assertEqual(group["delta_recommendation_score"], 50)
        self.assertIsNone(group["delta_recommendation_score_ci95"])
        self.assertEqual(self.compare(before, after, lang="en")["n_pairs"], 1)
        self.assertEqual(self.compare(before, after, lang="ko")["by_group"]["treatment"]["delta_recommendation_score"], 100)

    def test_response_weighting_and_deterministic_cluster_sampling(self):
        before = [row("q1")] + [row("q2", run=i) for i in range(1, 4)]
        after = [row("q1", "recommended")] + [row("q2", run=i) for i in range(1, 4)]
        result = self.compare(before, after)
        group = result["by_group"]["treatment"]
        self.assertEqual(group["delta_recommendation_score"], 25)
        self.assertEqual(group["delta_recommendation_score_ci95"], (0, 100))
        self.assertEqual(result, self.compare(list(reversed(before)), list(reversed(after))))

    def test_did_subtracts_control_and_preserves_bootstrap_variation(self):
        before, after = self.cohorts()
        # Both groups improve by 20 points; DiD is zero, but neither bootstrap is constant.
        for i, r in enumerate(after):
            r["recommendation_label"] = "recommended" if i in (0, 5) else "absent"
        result = self.compare(before, after)
        self.assertEqual(result["diff_in_diff_recommendation_score"], 0)
        self.assertLess(result["diff_in_diff_ci95"][0], 0)
        self.assertGreater(result["diff_in_diff_ci95"][1], 0)
        self.assertEqual(result["inference_status"], "inconclusive")

    def test_unknown_coverage_changes_do_not_claim_improvement(self):
        before, after = self.cohorts()
        before[0]["recommendation_label"] = "unknown"
        result = self.compare(before, after)
        group = result["by_group"]["treatment"]
        self.assertEqual(group["before"]["recommendation_coverage"], 0.8)
        self.assertAlmostEqual(group["coverage_delta"], 0.2)
        self.assertEqual(group["delta_recommendation_score_unknown_range"], [80, 100])
        self.assertEqual(result["diff_in_diff_unknown_range"], [80, 100])
        self.assertEqual(result["inference_status"], "review_required")
        self.assertIn("unknown_labels", result["inference_reasons"])
        # Equal coverage is not proof that ambiguous responses are comparable either.
        after[0]["recommendation_label"] = "unknown"
        equal_coverage = self.compare(before, after)
        self.assertEqual(equal_coverage["inference_status"], "review_required")

    def test_all_unknown_old_results_and_empty_are_not_zero(self):
        before, after = self.cohorts()
        for r in before:
            r.pop("recommendation_label")
        result = self.compare(before, after)
        for group in result["by_group"].values():
            self.assertIsNone(group["before"]["recommendation_score"])
            self.assertIsNone(group["delta_recommendation_score"])
            self.assertIsNone(group["delta_recommendation_score_ci95"])
        self.assertIsNone(result["diff_in_diff_recommendation_score"])
        self.assertIsNone(result["diff_in_diff_ci95"])
        for b, a in (([], []), ([], after), ([row("old")], [row("new")])):
            empty = self.compare(b, a)
            self.assertEqual(empty["n_pairs"], 0)
            self.assertIsNone(empty["diff_in_diff_recommendation_score"])
            self.assertEqual(empty["inference_status"], "insufficient_data")

    def test_error_exclusion_and_no_silent_duplicates(self):
        failed = {"query_id": "failed", "lang": "ko", "run": 1, "error": "HTTP 500"}
        result = self.compare([row("q"), failed], [row("q"), row("failed")])
        self.assertEqual(result["n_pairs"], 1)
        self.assertEqual(len(result["excluded"]["before"]["errors"]), 1)
        self.assertEqual(len(result["excluded"]["after"]["unmatched"]), 1)
        self.assertIn("error_responses", result["by_group"]["treatment"]["inference_reasons"])
        with self.assertRaisesRegex(ValueError, "중복"):
            self.compare([row("q"), row("q")], [row("q")])
        with self.assertRaisesRegex(ValueError, "중복"):
            self.compare([failed, row("failed")], [row("failed")])

    def test_reject_group_drift_and_invalid_keys(self):
        with self.assertRaisesRegex(ValueError, "group"):
            self.compare([row("q")], [row("q", group="control")])
        with self.assertRaisesRegex(ValueError, "group"):
            self.compare([row("q"), row("q", lang="en", group="control")], [], lang="all")
        for bad in ({"run": True}, {"run": 0}, {"run": "1"}, {"query_id": []},
                    {"lang": "kr"}, {"group": None}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.compare([{**row("q"), **bad}], [row("q")])

    def test_model_missing_mixed_and_swapped_with_identical_model_sets(self):
        before, after = self.cohorts()
        after[0]["model"] = "model-2"
        before[1]["model"] = "model-2"
        result = self.compare(before, after)
        group = result["by_group"]["treatment"]
        self.assertEqual(group["models_before"], group["models_after"])
        self.assertEqual(group["model_changed_pairs"], 2)
        self.assertEqual(result["inference_status"], "review_required")
        self.assertIn("model_changed", result["inference_reasons"])
        before, after = self.cohorts()
        before[0].pop("model")
        self.assertIn("model_missing", self.compare(before, after)["inference_reasons"])
        before, after = self.cohorts()
        for r in before + after:
            if r["group"] == "control":
                r["model"] = "model-2"
        self.assertIn("mixed_models", self.compare(before, after)["inference_reasons"])

    def test_small_samples_and_missing_control_do_not_invent_ci(self):
        before, after = self.cohorts(count=1)
        result = self.compare(before, after)
        self.assertEqual(result["diff_in_diff_recommendation_score"], 100)
        self.assertIsNone(result["diff_in_diff_ci95"])
        self.assertEqual(result["inference_status"], "insufficient_data")
        before, after = self.cohorts(count=2)
        result = self.compare(before, after)
        self.assertIsNotNone(result["diff_in_diff_ci95"])
        self.assertEqual(result["inference_status"], "insufficient_data")
        single = self.compare(before[:2], after[:2])
        self.assertIsNone(single["diff_in_diff_recommendation_score"])
        self.assertEqual(single["inference_reasons"], ["missing_treatment_or_control"])

    def test_cli_default_and_validation_preserve_existing_output(self):
        before, after = self.cohorts()
        self.write(before, after)
        output = self.root / "compare.json"
        command = [sys.executable, "-I", str(ROOT / "scripts/stats.py"), "compare", "--before", str(self.before),
                   "--after", str(self.after), "--json-out", str(output)]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("명시적 추천 점수", result.stdout)
        self.assertEqual(json.loads(output.read_text())["metric"], "recommendation_score")
        previous = output.read_bytes()
        self.before.write_text("{bad json}\n")
        failure = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn("before.jsonl:1", failure.stderr)
        self.assertEqual(output.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
