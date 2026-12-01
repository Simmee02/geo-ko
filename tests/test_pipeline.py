"""python3 -m unittest discover tests  — 네트워크 없이 전체 흐름을 점검합니다."""
import json
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "scripts"
Q = ROOT / "examples" / "queries.example.json"
sys.path.insert(0, str(S))


def run(*args):
    return subprocess.run([sys.executable, "-I", *map(str, args)], capture_output=True, text=True, check=True)


class Pipeline(unittest.TestCase):
    def test_readiness_fixture(self):
        out = run(S / "readiness_ko.py", "https://example-planner.kr/",
                  "--html-file", ROOT / "tests/fixtures/page_ko.html",
                  "--robots-file", ROOT / "tests/fixtures/robots.txt").stdout
        d = json.loads(out)
        self.assertEqual(d["summary"]["deterministic_max"], 76)
        self.assertFalse(d["crawlers"]["bots"]["GPTBot"]["allowed"])
        self.assertTrue(d["crawlers"]["bots"]["OAI-SearchBot"]["allowed"])
        self.assertTrue(d["page"]["definition_in_first_screen"])

    def test_parse_response(self):
        from probe_chatgpt import parse_response
        data = {"output": [
            {"type": "web_search_call"},
            {"type": "message", "content": [{"type": "output_text", "text": "답변",
             "annotations": [{"type": "url_citation", "url": "https://a.kr/x", "title": "A"},
                             {"type": "url_citation", "url": "https://a.kr/x", "title": "A"}]}]}]}
        text, cites, searched = parse_response(data)
        self.assertEqual(text, "답변")
        self.assertEqual(len(cites), 1)
        self.assertTrue(searched)

    def test_alias_matching(self):
        from extract import Entity
        e = Entity({"name": "하루플래너", "aliases": ["Haru Planner"], "domains": ["example-planner.kr"]})
        self.assertIsNotNone(e.first_pos("저는 하루 플래너를 써요"))
        self.assertIsNotNone(e.first_pos("Try haru planner today"))
        self.assertIsNone(e.first_pos("HaruPlannerX is different"))
        self.assertEqual(e.cited_in([{"url": "https://www.example-planner.kr/faq"}]),
                         ["https://www.example-planner.kr/faq"])

    def test_extract_and_stats(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            run(ROOT / "tests/make_mock.py", Q, t / "b.jsonl", t / "a.jsonl")
            for ph in "ba":
                run(S / "extract.py", "--queries", Q, "--raw", t / f"{ph}.jsonl", "--out", t / f"{ph}.r.jsonl")
            run(S / "stats.py", "summary", "--results", t / "b.r.jsonl", "--json-out", t / "s.json")
            s = json.loads((t / "s.json").read_text(encoding="utf-8"))
            self.assertIn("language_gap", s)
            self.assertEqual(s["overall"]["n"], 80)
            run(S / "stats.py", "compare", "--before", t / "b.r.jsonl", "--after", t / "a.r.jsonl",
                "--metric", "legacy-visibility", "--json-out", t / "c.json")
            c = json.loads((t / "c.json").read_text(encoding="utf-8"))
            self.assertGreater(c["diff_in_diff_visibility"], 0)


class Recommendation(unittest.TestCase):
    def setUp(self):
        from extract import Entity
        self.brand = Entity({"name": "Acme", "aliases": ["하루플래너"], "domains": ["acme.test"]})
        self.rivals = [Entity({"name": "Beta", "aliases": ["베타"]})]

    def extract(self, text, citations=None):
        from extract import recommendation
        return recommendation(text, citations or [], self.brand, self.rivals)

    def test_bilingual_labels(self):
        cases = {
            "recommended": ["하루플래너를 추천합니다.", "하루 플래너 서비스를 추천합니다.",
                            "저는 하루플래너를 추천드립니다.", "I recommend Acme.",
                            "We highly recommend Acme.", "Acme is recommended.",
                            "I recommend **Acme**.", "I recommend [Acme](https://acme.test)."],
            "neutral": ["하루플래너라는 서비스도 있습니다.", "하루플래너는 일정 관리 앱입니다.",
                        "Acme is a planning app.", "Acme is also available."],
            "negative": ["하루플래너는 추천하지 않습니다.", "하루플래너는 비추천입니다.",
                         "하루플래너는 좋지 않습니다.", "I do not recommend Acme.",
                         "I don't recommend Acme.", "I would not recommend Acme.",
                         "Acme is not recommended.", "Avoid Acme."],
            "conditional": ["학생이라면 하루플래너를 추천합니다.", "If you need a planner, I recommend Acme."],
            "mixed": ["하루플래너를 추천합니다. 하루플래너는 좋지 않습니다.",
                      "I recommend Acme. I do not recommend Acme."],
            "source_only": ["하루플래너 공식 홈페이지 참고", "Acme official website",
                            "https://acme.test/help", "## Sources\n- [Acme](https://acme.test)",
                            "출처: 하루플래너", "Source: Acme"],
            "absent": ["I recommend Beta.", "베타를 추천합니다.", "AcmePlus is a tool."],
        }
        for label, texts in cases.items():
            for text in texts:
                with self.subTest(text=text):
                    result = self.extract(text)
                    self.assertEqual(result["recommendation_label"], label)
                    self.assertEqual(result["body_mentioned"], label not in ("source_only", "absent"))
                    self.assertTrue(all(e in text for e in result["recommendation_evidence"]))
                    self.assertIsNone(result["recommendation_rank"])

    def test_conservative_unknown_and_other_brand_attribution(self):
        unknown = ["하루플래너", "Acme may be useful.", "Acme is not bad.",
                   "하루플래너를 추천하지 않는 것은 아닙니다.", "하루플래너를 추천할 수 없습니다.",
                   "하루플래너는 베타를 추천합니다.", "Acme recommends Beta.",
                   "Acme is an app; I recommend Beta.", "I recommend Beta over Acme.",
                   "I do not recommend Beta over Acme.", 'Users say: "I recommend Acme."',
                   '"I recommend Acme."', "> I recommend Acme.", "I recommend Acme?",
                   "I recommend Acme, but only for students.", "Acme is the best?", "",
                   "If you are a student:\nI recommend Acme.",
                   "For students only:\n\nI recommend Acme.",
                   "An example:\nI recommend Acme.", "```text\nI recommend Acme.\n```",
                   'The user said:\n"\nI recommend Acme.\n"',
                   "I recommend Acme. However, it is not suitable for you.",
                   "하루플래너는 추천하지 않지만 학생이라면 하루플래너를 추천합니다.",
                   "Use acme.test", "https://other.test/Acme"]
        for text in unknown:
            with self.subTest(text=text):
                self.assertEqual(self.extract(text)["recommendation_label"], "unknown")
        for text in ("하루플래너는 일정 관리 앱입니다. 베타를 추천합니다.",
                     "Acme is a planning app. I recommend Beta.",
                     "Acme is a planning app. I do not recommend Beta."):
            self.assertEqual(self.extract(text)["recommendation_label"], "neutral")
        self.assertEqual(self.extract("I recommend Acme. If you are a student, I recommend Acme.")
                         ["recommendation_label"], "conditional")

    def test_source_and_body_are_independent(self):
        citations = [{"url": "https://www.acme.test/help", "title": "Acme"}]
        source = self.extract("See documentation.", citations)
        self.assertEqual(source["recommendation_label"], "source_only")
        self.assertFalse(source["body_mentioned"])
        self.assertEqual(source["recommendation_evidence"], [citations[0]["url"]])
        self.assertEqual(self.extract("I do not recommend Acme.", citations)["recommendation_label"], "negative")
        self.assertEqual(self.extract("I recommend Beta.\nAcme official website")["recommendation_label"], "source_only")
        self.assertEqual(self.extract("## Sources\nAcme\n\n## Advice\nI recommend Acme.")
                         ["recommendation_label"], "recommended")
        self.assertEqual(self.extract("No relevant brand.", [{"url": "https://acme.test.evil.test"}])
                         ["recommendation_label"], "absent")

    def test_only_explicit_recommendation_ranks(self):
        for text in ("하루플래너를 2순위로 추천합니다.", "Acme is my #2 recommendation."):
            result = self.extract(text)
            self.assertEqual(result["recommendation_label"], "recommended")
            self.assertEqual(result["recommendation_rank"], 2)
        for text in ("1. I recommend Acme.", "1. Acme", "Acme is my #0 recommendation.",
                     "Acme is my #2 recommendation. Acme is my #3 recommendation.",
                     "Acme is my #2 recommendation. I do not recommend Acme."):
            self.assertIsNone(self.extract(text)["recommendation_rank"])

    def test_manual_labels_validation(self):
        from extract import load_recommendation_labels
        raws = [{"query_id": "q1", "lang": "en", "run": 1, "text": "Acme could suit a small team."},
                {"query_id": "q2", "lang": "en", "run": 1, "text": "No relevant brand."},
                {"query_id": "q3", "lang": "en", "run": 1, "text": "", "error": "failed"},
                {"query_id": "q4", "lang": "en", "run": 1, "text": "See docs.",
                 "citations": [{"url": "https://acme.test/docs"}]}]
        good = {"query_id": "q1", "lang": "en", "run": 1,
                "evidence": raws[0]["text"], "label": "conditional"}
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "recommendation_labels.jsonl"

            def load(items):
                path.write_text("\n".join(json.dumps(i) for i in items), encoding="utf-8")
                return load_recommendation_labels(str(path), raws, self.brand, self.rivals)

            valid = [good, {**good, "query_id": "q2", "evidence": "", "label": "absent"},
                     {**good, "query_id": "q4", "evidence": "https://acme.test/docs", "label": "source_only"}]
            self.assertEqual(len(load(valid)), 3)
            self.assertEqual(len(load([{**good, "evidence": "", "label": "unknown"}])), 1)
            invalid = [[], {k: v for k, v in good.items() if k != "label"},
                       {**good, "label": "positive"}, {**good, "label": []},
                       {**good, "query_id": "missing"}, {**good, "query_id": "q3"},
                       {**good, "lang": "ko"}, {**good, "lang": []}, {**good, "run": True},
                       {**good, "run": "1"}, {**good, "run": 0}, {**good, "evidence": "invented"},
                       {**good, "evidence": ""}, {**good, "evidence": 2},
                       {**good, "evidence": "a small team", "label": "recommended"},
                       {**good, "evidence": "", "label": "absent"},
                       {**good, "label": "source_only"}, {**good, "recommendation_rank": 1}]
            for item in invalid:
                with self.subTest(item=item), self.assertRaises(ValueError):
                    load([item])
            with self.assertRaises(ValueError):
                load([good, good])
            path.write_text("{bad json}")
            with self.assertRaises(ValueError):
                load_recommendation_labels(str(path), raws, self.brand, self.rivals)

    def test_cli_merge_deduplication_and_legacy_fields(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            q, raw, labels, auto, merged = [t / n for n in ("q.json", "raw.jsonl", "labels.jsonl", "auto.jsonl", "merged.jsonl")]
            q.write_text(json.dumps({"brand": {"name": "Acme", "domains": ["acme.test"]},
                                     "competitors": [{"name": "Beta"}],
                                     "queries": [{"id": "q1", "group": "control"}]}))
            rows = [{"query_id": "q1", "lang": "en", "run": 1, "text": "I recommend Acme."},
                    {"query_id": "q1", "lang": "en", "run": 1, "text": "Beta first. Acme could suit a small team."},
                    {"query_id": "q1", "lang": "en", "run": 1, "error": "later failure"},
                    {"query_id": "q1", "lang": "en", "run": 2, "error": "failed"},
                    {"query_id": "q1", "lang": "en", "run": 3, "text": "See docs.",
                     "citations": [{"url": "https://acme.test"}]}]
            raw.write_text("\n".join(json.dumps(row) for row in rows))
            command = [S / "extract.py", "--queries", q, "--raw", raw]
            run(*command, "--out", auto)
            before = [json.loads(line) for line in auto.read_text().splitlines()]
            self.assertEqual(len(before), 2)
            self.assertEqual(before[0]["rank"], 2)
            self.assertEqual(before[0]["recommendation_label"], "unknown")
            self.assertFalse(before[1]["mentioned"])
            self.assertTrue(before[1]["cited"])
            self.assertEqual(before[1]["recommendation_label"], "source_only")
            run(S / "stats.py", "summary", "--results", auto, "--json-out", t / "summary.json")
            summary = json.loads((t / "summary.json").read_text())["overall"]
            self.assertEqual(summary["n"], 2)
            self.assertEqual(summary["recommendation_coverage"], 0.5)
            manual = {"query_id": "q1", "lang": "en", "run": 1, "label": "conditional",
                      "evidence": "Acme could suit a small team."}
            labels.write_text(json.dumps(manual))
            run(*command, "--recommendation-labels", labels, "--out", merged)
            after = [json.loads(line) for line in merged.read_text().splitlines()]
            self.assertEqual(after[0]["recommendation_source"], "manual")
            self.assertEqual(after[0]["recommendation_label"], "conditional")
            self.assertEqual(after[0]["recommendation_regex"]["recommendation_label"], "unknown")
            self.assertIsNone(after[0]["recommendation_rank"])
            for a, b in zip(before, after):
                self.assertEqual({k: v for k, v in a.items() if not k.startswith("recommendation_")},
                                 {k: v for k, v in b.items() if not k.startswith("recommendation_")})
            previous = merged.read_bytes()
            labels.write_text(json.dumps({**manual, "evidence": "I recommend Acme."}))
            with self.assertRaises(subprocess.CalledProcessError):
                run(*command, "--recommendation-labels", labels, "--out", merged)
            self.assertEqual(merged.read_bytes(), previous)

    def test_aggregate_denominator_coverage_and_old_results(self):
        from extract import LABELS
        from stats import metrics, recommendation_metrics, summary
        rows = [{"query_id": f"q{i}", "lang": "ko" if i % 2 else "en", "run": 1,
                 "group": "control" if i < 4 else "treatment", "mentioned": True, "cited": False,
                 "rank": 2, "competitors_mentioned": [], "recommendation_label": label}
                for i, label in enumerate(LABELS)]
        counts = recommendation_metrics(rows)
        self.assertEqual(counts["explicit_recommendation_rate"], 1 / 8)
        self.assertEqual(counts["recommendation_coverage"], 7 / 8)
        self.assertEqual(counts["recommendation_counts"], dict.fromkeys(LABELS, 1))
        legacy = [{k: v for k, v in row.items() if k != "recommendation_label"} for row in rows]
        self.assertEqual(recommendation_metrics(legacy)["recommendation_counts"]["unknown"], 8)
        self.assertEqual(recommendation_metrics(legacy)["recommendation_coverage"], 0)
        self.assertEqual(metrics(rows, False), metrics(legacy, False))
        self.assertIsNone(recommendation_metrics([])["explicit_recommendation_rate"])
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "results.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in rows))
            s = summary(SimpleNamespace(results=str(path), accuracy=None))
            for scope in (s["overall"], *s["by_lang"].values(), *s["by_group_overall"].values(),
                          *(m for langs in s["by_group"].values() for m in langs.values())):
                self.assertEqual(sum(scope["recommendation_counts"].values()), scope["n"])
            self.assertEqual(s["by_lang"]["en"]["explicit_recommendation_rate"], 1 / 4)
            self.assertEqual(s["by_group_overall"]["control"]["explicit_recommendation_rate"], 1 / 4)

    def test_compare_unchanged_by_labels(self):
        from stats import compare
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            run(ROOT / "tests/make_mock.py", Q, t / "b.raw", t / "a.raw")
            for phase in "ba":
                run(S / "extract.py", "--queries", Q, "--raw", t / f"{phase}.raw", "--out", t / phase)
                rows = [json.loads(line) for line in (t / phase).read_text().splitlines()]
                (t / f"{phase}.old").write_text("\n".join(json.dumps({
                    k: v for k, v in row.items() if not k.startswith("recommendation_") and k != "body_mentioned"
                }) for row in rows))
            new = compare(SimpleNamespace(before=t / "b", after=t / "a", lang="ko", metric="legacy-visibility"))
            old = compare(SimpleNamespace(before=t / "b.old", after=t / "a.old", lang="ko", metric="legacy-visibility"))
            self.assertEqual(new, old)


if __name__ == "__main__":
    unittest.main()
