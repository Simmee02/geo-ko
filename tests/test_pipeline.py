"""python3 -m unittest discover tests  — 네트워크 없이 전체 흐름을 점검합니다."""
import json
import subprocess
import sys
import tempfile
import unittest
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
                "--json-out", t / "c.json")
            c = json.loads((t / "c.json").read_text(encoding="utf-8"))
            self.assertGreater(c["diff_in_diff_visibility"], 0)


if __name__ == "__main__":
    unittest.main()
