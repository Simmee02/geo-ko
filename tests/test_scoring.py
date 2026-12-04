"""Primary recommendation score and legacy comparison compatibility, fully offline."""
import contextlib
import io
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


def row(label, qid="q1", lang="ko", group="treatment", **extra):
    return {"query_id": qid, "lang": lang, "run": 1, "group": group,
            "recommendation_label": label, "mentioned": True, "cited": True,
            "rank": 1, "competitors_mentioned": [], **extra}


class Scoring(unittest.TestCase):
    def test_only_explicit_recommendations_increase_primary_score(self):
        for label in stats.RECOMMENDATION_LABELS:
            with self.subTest(label=label):
                # A negative answer with first appearance and citation got 100 before.
                r = row(label)
                self.assertEqual(stats.metrics([r], False)["visibility"], 100)
                expected = None if label == "unknown" else 100 if label == "recommended" else 0
                self.assertEqual(stats.recommendation_metrics([r])["recommendation_score"], expected)
        rows = [row(label) for label in stats.RECOMMENDATION_LABELS]
        self.assertEqual(stats.recommendation_metrics(rows)["recommendation_score"], 12.5)
        complete = stats.recommendation_metrics([row("recommended"), row("negative"), row("neutral")])
        self.assertEqual(complete["recommendation_score_unknown_range"], [complete["recommendation_score"]] * 2)

    def test_unknowns_stay_in_denominator_and_bounds_are_not_ci(self):
        rows = [row("recommended"), row("recommended"), row("negative")] + [row("unknown")] * 7
        result = stats.describe_recommendation(rows)
        self.assertEqual(result["recommendation_score"], 20)
        self.assertEqual(result["explicit_recommendation_rate"], 0.2)
        self.assertEqual(result["recommendation_coverage"], 0.3)
        self.assertEqual(result["recommendation_score_unknown_range"], [20, 90])
        self.assertEqual(result["recommendation_score_status"], "partial")
        self.assertIsNone(result["recommendation_score_ci95"])
        # Resolving an unknown as recommended raises the score; resolving as neutral doesn't.
        rows[-1] = row("recommended")
        self.assertEqual(stats.recommendation_metrics(rows)["recommendation_score"], 30)
        rows[-1] = row("neutral")
        self.assertEqual(stats.recommendation_metrics(rows)["recommendation_score"], 20)

    def test_no_responses_or_no_labels_are_not_reported_as_zero_score(self):
        empty = stats.describe_recommendation([])
        self.assertEqual(empty["recommendation_score_status"], "no_responses")
        self.assertIsNone(empty["recommendation_score"])
        self.assertIsNone(empty["recommendation_score_unknown_range"])
        legacy = row("unknown")
        del legacy["recommendation_label"]
        for rows in ([legacy], [row("unknown")], [row("bad")], [row(None)], [row([])]):
            with self.subTest(rows=rows):
                result = stats.describe_recommendation(rows)
                self.assertEqual(result["recommendation_score_status"], "unclassified")
                self.assertIsNone(result["recommendation_score"])
                self.assertIsNone(result["recommendation_score_ci95"])
                self.assertEqual(result["recommendation_score_unknown_range"], [0, 100])
                self.assertEqual(result["recommendation_coverage"], 0)
        known_zero = stats.describe_recommendation([row("absent", mentioned=False, cited=False, rank=None)])
        self.assertEqual(known_zero["recommendation_score"], 0)
        self.assertEqual(known_zero["recommendation_score_status"], "complete")

    def test_citation_rank_and_accuracy_do_not_change_primary_score(self):
        baseline = stats.describe([row("recommended"), row("neutral")], False)
        for accurate in (True, False, None):
            rows = [row("recommended", cited=False, rank=8, recommendation_rank=5, accurate=accurate),
                    row("neutral", cited=False, rank=3, accurate=accurate)]
            result = stats.describe(rows, True)
            self.assertEqual(result["recommendation_score"], baseline["recommendation_score"])
            self.assertEqual(result["recommendation_score_unknown_range"], baseline["recommendation_score_unknown_range"])
            self.assertNotEqual(result["visibility"], baseline["visibility"])

    def test_question_cluster_bootstrap_and_insufficient_questions(self):
        rows = [row("recommended", qid="q1", run=i) for i in range(1, 11)]
        rows += [row("negative", qid="q2", run=i) for i in range(1, 11)]
        a = stats.describe_recommendation(rows)
        b = stats.describe_recommendation(rows)
        self.assertEqual(a, b)
        self.assertEqual(a["recommendation_score"], 50)
        self.assertEqual(a["recommendation_score_ci95"], (0, 100))
        self.assertEqual(a["recommendation_score_unknown_range"], [50, 50])
        self.assertIsNone(stats.describe_recommendation(rows[:10])["recommendation_score_ci95"])
        partial = stats.describe_recommendation([row("recommended", qid="q1"), row("unknown", qid="q2")])
        self.assertEqual(partial["recommendation_score_ci95"], (0, 100))

    def test_summary_groups_languages_and_accuracy_file(self):
        rows = [row("recommended", qid="q1", lang="en", group="control"),
                row("neutral", qid="q1", group="control"),
                row("recommended", qid="q2", lang="en"), row("unknown", qid="q2")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in rows))
            args = SimpleNamespace(results=path, accuracy=None)
            result = stats.summary(args)
            self.assertEqual(result["scoring"]["primary_metric"], "recommendation_score")
            self.assertEqual(result["scoring"]["primary_version"], stats.SCORE_VERSION)
            self.assertEqual(result["overall"]["recommendation_score"], 50)
            self.assertEqual(result["by_lang"]["en"]["recommendation_score"], 100)
            self.assertEqual(result["by_lang"]["ko"]["recommendation_score"], 0)
            self.assertEqual(result["language_gap"]["recommendation_score_en_minus_ko"], 100)
            self.assertEqual(result["by_group_overall"]["control"]["recommendation_score"], 50)
            self.assertIsNone(result["by_group"]["treatment"]["ko"]["recommendation_score"])
            acc = Path(tmp) / "accuracy.jsonl"
            acc.write_text(json.dumps({"query_id": "q1", "lang": "en", "run": 1, "accurate": False}))
            args.accuracy = acc
            with_accuracy = stats.summary(args)
            self.assertEqual(with_accuracy["overall"]["recommendation_score"], 50)
            self.assertEqual(with_accuracy["overall"]["accuracy_n"], 1)
            self.assertEqual(with_accuracy["overall"]["accuracy"], 0)
            # A whole language with no labels cannot produce a numerical primary gap.
            rows[1]["recommendation_label"] = "unknown"
            path.write_text("\n".join(json.dumps(r) for r in rows))
            self.assertIsNone(stats.summary(args)["language_gap"]["recommendation_score_en_minus_ko"])

    def test_cli_prioritizes_primary_score_and_labels_legacy_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            results, output = tmp / "results.jsonl", tmp / "summary.json"
            results.write_text(json.dumps(row("negative")))
            command = [sys.executable, "-I", str(ROOT / "scripts/stats.py")]
            summary = subprocess.run([*command, "summary", "--results", str(results), "--json-out", str(output)],
                                     capture_output=True, text=True, check=True)
            self.assertTrue(summary.stdout.startswith("명시적 추천 점수"))
            self.assertIn("기존 가중 노출도", summary.stdout)
            self.assertEqual(json.loads(output.read_text())["overall"]["recommendation_score"], 0)
            comparison = subprocess.run([*command, "compare", "--before", str(results), "--after", str(results),
                                         "--metric", "legacy-visibility", "--json-out", str(output)],
                                        capture_output=True, text=True, check=True)
            self.assertIn("새 명시적 추천 점수 비교가 아닙니다", comparison.stdout)
            self.assertEqual(json.loads(output.read_text())["score_version"], stats.LEGACY_SCORE_VERSION)
            results.write_text("")
            empty = stats.summary(SimpleNamespace(results=results, accuracy=None))
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                stats.print_summary(empty)
            self.assertIn("응답 없음", printed.getvalue())
            self.assertIn("산출 불가", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
