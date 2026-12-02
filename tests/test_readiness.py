"""Readiness scoring regressions and HTTP/robots status handling."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import readiness_ko


URL = "https://example.test/"


class ReadinessScoring(unittest.TestCase):
    def test_empty_html_has_no_sentence_length_points_or_content_diagnosis_claim(self):
        page = readiness_ko.analyse_html("")
        crawl = readiness_ko.check_crawlers(
            "User-agent: *\nAllow: /\n", URL, http_status=200,
            content_type="text/plain",
        )
        scored = readiness_ko.score(crawl, page, 200)
        items = {item["check"]: item for item in scored["items"]}

        self.assertEqual(page["text_chars"], 0)
        self.assertEqual(page["sentence_count"], 0)
        self.assertEqual(page["avg_sentence_chars"], 0)
        self.assertEqual(items["sentence_length"]["points"], 0)
        self.assertEqual(items["content_without_js"]["points"], 0)
        self.assertIn("CSR", page["static_content_diagnostic"])
        self.assertIn("구분할 수 없습니다", page["static_content_diagnostic"])

    def test_nonempty_html_without_analyzable_sentences_gets_no_length_points(self):
        page = readiness_ko.analyse_html("<html><body><p>짧다</p></body></html>")
        scored = readiness_ko.score(
            readiness_ko.check_crawlers("", URL, http_status=200, content_type="text/plain"),
            page,
            200,
        )
        item = next(item for item in scored["items"] if item["check"] == "sentence_length")
        self.assertEqual(page["sentence_count"], 0)
        self.assertEqual(page["avg_sentence_chars"], 0)
        self.assertEqual(item["points"], 0)

    def test_normal_korean_page_retains_its_existing_score(self):
        html = (ROOT / "tests/fixtures/page_ko.html").read_text(encoding="utf-8")
        robots = (ROOT / "tests/fixtures/robots.txt").read_text(encoding="utf-8")
        page = readiness_ko.analyse_html(html)
        scored = readiness_ko.score(
            readiness_ko.check_crawlers(
                robots, "https://example-planner.kr/", http_status=200,
                content_type="text/plain",
            ),
            page,
            200,
        )
        summary = readiness_ko.summarise(scored)
        items = {item["check"]: item["points"] for item in scored["items"]}

        self.assertEqual(page["sentence_count"], 13)
        self.assertEqual(page["avg_sentence_chars"], 26.6)
        self.assertEqual(summary["deterministic_points"], 65)
        self.assertEqual(summary["deterministic_max"], 76)
        self.assertEqual(items["sentence_length"], 4)
        self.assertEqual(items["definition_sentence"], 6)
        self.assertEqual(items["chatgpt_crawlers_allowed"], 8)

    def test_sentence_length_boundaries(self):
        for length, expected in ((19, 2), (20, 4), (80, 4), (81, 2)):
            with self.subTest(length=length):
                sentence = "가" * (length - 1) + "."
                page = readiness_ko.analyse_html(
                    f"<html><body><p>{sentence}</p></body></html>"
                )
                scored = readiness_ko.score(
                    readiness_ko.check_crawlers(
                        "", URL, http_status=200, content_type="text/plain"
                    ),
                    page,
                    200,
                )
                item = next(
                    item for item in scored["items"]
                    if item["check"] == "sentence_length"
                )
                self.assertEqual(page["avg_sentence_chars"], length)
                self.assertEqual(item["points"], expected)

    def test_no_body_only_scores_head_metadata_and_has_static_diagnostic(self):
        page = readiness_ko.analyse_html(
            "<html><head><title>한국 서비스</title>"
            '<meta name="description" content="한국어 서비스 설명"></head>'
            "<body></body></html>"
        )
        scored = readiness_ko.score(
            readiness_ko.check_crawlers("", URL, http_status=200, content_type="text/plain"),
            page,
            200,
        )
        items = {item["check"]: item["points"] for item in scored["items"]}

        self.assertEqual(page["text_chars"], 0)
        self.assertEqual(items["sentence_length"], 0)
        self.assertEqual(items["definition_sentence"], 0)
        self.assertEqual(items["numbers_with_units"], 0)
        self.assertEqual(items["question_headings"], 0)
        self.assertEqual(items["tables_or_lists"], 0)
        self.assertEqual(items["comparison_phrases"], 0)
        self.assertEqual(items["korean_title_and_description"], 3)
        self.assertIn("CSR", page["static_content_diagnostic"])


class RobotsStatus(unittest.TestCase):
    def check(self, text, status=200, content_type="text/plain", error=None):
        return readiness_ko.check_crawlers(
            text, URL, http_status=status, content_type=content_type, error=error
        )

    def test_valid_allow_and_block_rules(self):
        allowed = self.check("User-agent: *\nAllow: /\n")
        blocked = self.check("User-agent: *\nDisallow: /\n")

        self.assertEqual(allowed["robots_status"], "available")
        self.assertTrue(allowed["bots"]["OAI-SearchBot"]["allowed"])
        self.assertFalse(blocked["bots"]["OAI-SearchBot"]["allowed"])
        self.assertFalse(blocked["bots"]["ChatGPT-User"]["allowed"])
        self.assertEqual(
            readiness_ko.score(allowed, readiness_ko.analyse_html(""), 200)["items"][0]["points"],
            8,
        )
        self.assertEqual(
            readiness_ko.score(blocked, readiness_ko.analyse_html(""), 200)["items"][0]["points"],
            0,
        )

    def test_404_and_410_mean_robots_file_absent_not_fetch_failure(self):
        for status in (404, 410):
            with self.subTest(status=status):
                crawl = self.check("", status=status)
                self.assertEqual(crawl["robots_status"], "missing")
                self.assertFalse(crawl["robots_found"])
                self.assertTrue(crawl["bots"]["OAI-SearchBot"]["allowed"])
                self.assertEqual(crawl["sitemap_in_robots"], False)
                self.assertEqual(
                    readiness_ko.score(crawl, readiness_ko.analyse_html(""), 200)["items"][0]["points"],
                    8,
                )

    def test_failure_statuses_are_unknown_and_never_awarded_as_allowed(self):
        for status, error in ((None, "timeout"), (403, None), (500, None), (503, None)):
            with self.subTest(status=status, error=error):
                crawl = self.check("", status=status, error=error)
                self.assertEqual(crawl["robots_status"], "unavailable")
                self.assertIsNone(crawl["bots"]["OAI-SearchBot"]["allowed"])
                self.assertEqual(
                    readiness_ko.score(crawl, readiness_ko.analyse_html(""), 200)["items"][0]["points"],
                    0,
                )

    def test_http_200_html_response_is_not_parsed_as_robots(self):
        body = "\n <!doctype html><html><body>Application shell</body></html>"
        for content_type in ("text/html; charset=utf-8", "text/plain"):
            with self.subTest(content_type=content_type):
                crawl = self.check(body, content_type=content_type)
                self.assertEqual(crawl["robots_status"], "html_response")
                self.assertIsNone(crawl["bots"]["OAI-SearchBot"]["allowed"])
                self.assertFalse(crawl["sitemap_in_robots"])

    def test_offline_missing_robots_is_not_treated_as_online_absence(self):
        crawl = readiness_ko.check_crawlers(
            None, URL, source="offline",
        )
        self.assertEqual(crawl["robots_status"], "not_provided")
        self.assertFalse(crawl["robots_found"])
        self.assertIsNone(crawl["bots"]["OAI-SearchBot"]["allowed"])
        self.assertEqual(
            readiness_ko.score(crawl, readiness_ko.analyse_html(""), 200)["items"][0]["points"],
            0,
        )

    def test_blocking_only_gptbot_does_not_reduce_chatgpt_search_score(self):
        crawl = self.check("User-agent: GPTBot\nDisallow: /\n")
        scored = readiness_ko.score(crawl, readiness_ko.analyse_html(""), 200)
        items = {item["check"]: item["points"] for item in scored["items"]}

        self.assertFalse(crawl["bots"]["GPTBot"]["allowed"])
        self.assertTrue(crawl["bots"]["OAI-SearchBot"]["allowed"])
        self.assertTrue(crawl["bots"]["ChatGPT-User"]["allowed"])
        self.assertEqual(items["chatgpt_crawlers_allowed"], 8)


class ResponseHandling(unittest.TestCase):
    def test_http_error_page_is_not_analyzed_or_scored(self):
        with patch.object(readiness_ko, "fetch", return_value=(503, "<h1>Error</h1>", {})):
            with patch.object(readiness_ko, "analyse_html", side_effect=AssertionError):
                output, exit_code = self._run_main(URL)
        result = json.loads(output)

        self.assertEqual(result["measurement_status"], "http_error")
        self.assertEqual(result["http_status"], 503)
        self.assertIsNone(result["page"])
        self.assertEqual(result["score_status"], "not_scored")
        self.assertIsNone(result["summary"]["deterministic_points"])
        self.assertEqual(exit_code, 0)

    def test_fetch_failure_is_a_measurement_failure_not_a_zero_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "readiness.json"
            with patch.object(
                readiness_ko, "fetch",
                return_value=(None, "__ERROR__ timed out", {}),
            ):
                output, exit_code = self._run_main(URL, "--out", str(output_path))
            result = json.loads(output)
            saved = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(result["measurement_status"], "failed")
        self.assertEqual(result["score_status"], "not_scored")
        self.assertIn("timed out", result["error"])
        self.assertEqual(saved, result)
        self.assertEqual(exit_code, 2)

    def test_noindex_meta_and_x_robots_tag_are_both_detected(self):
        meta = readiness_ko.analyse_html(
            '<html><head><meta name="robots" content="noindex"></head><body>내용입니다.</body></html>'
        )
        meta_none = readiness_ko.analyse_html(
            '<html><head><meta name="robots" content="none"></head><body>내용입니다.</body></html>'
        )
        header = readiness_ko.analyse_html(
            "<html><body>내용입니다.</body></html>",
            {"X-Robots-Tag": "noindex, nofollow"},
        )
        self.assertTrue(meta["noindex"])
        self.assertIn("meta", meta["noindex_sources"])
        self.assertTrue(meta_none["noindex"])
        self.assertTrue(header["noindex"])
        self.assertIn("x_robots_tag", header["noindex_sources"])
        self.assertFalse(header["index_inclusion_verified"])

    def test_http_200_without_noindex_is_not_claimed_as_confirmed_indexing(self):
        page = readiness_ko.analyse_html("<html><body>본문입니다.</body></html>")
        scored = readiness_ko.score(
            self._allowed_crawl(), page, 200
        )
        item = next(item for item in scored["items"] if item["check"] == "http_ok_and_indexable")
        self.assertEqual(item["points"], 4)
        self.assertIn("색인 여부를 확인한 것은 아닙니다", item["evidence"])
        self.assertEqual(page["indexing_directive"], "not_observed")
        self.assertFalse(page["index_inclusion_verified"])

    def _allowed_crawl(self):
        return readiness_ko.check_crawlers(
            "User-agent: *\nAllow: /\n", URL, http_status=200,
            content_type="text/plain",
        )

    def _run_main(self, *args):
        argv = ["readiness_ko.py", *args]
        exit_code = 0
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as stdout:
            try:
                readiness_ko.main()
            except SystemExit as error:
                exit_code = error.code
        return stdout.getvalue(), exit_code


if __name__ == "__main__":
    unittest.main()
