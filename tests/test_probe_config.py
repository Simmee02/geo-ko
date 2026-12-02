"""측정 설정·승인·재개·재측정을 네트워크 없이 검증한다."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_chatgpt as probe


class MeasurementConfig(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "config.json"
        self.queries = self.root / "queries.json"
        self.raw = self.root / "baseline" / "raw.jsonl"
        self.env = patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "GEO_KO_MODEL": "test-model"})
        self.env.start()
        self.addCleanup(self.env.stop)
        # 모든 테스트에서 실제 API 통신을 차단한다.
        self.network = patch.object(probe, "call_once", return_value={
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "답변입니다."}]}],
            "status": "completed", "model": "test-model", "usage": {"input_tokens": 12, "output_tokens": 4}})
        self.call = self.network.start()
        self.addCleanup(self.network.stop)

    def cli(self, *args, approved=False):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["probe_chatgpt.py", *map(str, args)]), \
                patch.object(sys.stdin, "isatty", return_value=approved), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                probe.main()
                code = 0
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def configure(self, *options):
        result = self.cli("--configure", "--config", self.config, *options)
        self.assertEqual(result[0], 0, result[2])
        return json.loads(self.config.read_text())

    def write_queries(self, count, langs=("ko", "en")):
        spec = {"queries": [{"id": f"q{i}", "group": "treatment" if i % 2 else "control",
                             **{lang: f"{lang} question {i}" for lang in langs}}
                            for i in range(count)]}
        self.queries.write_text(json.dumps(spec))
        return spec

    def measure(self, *options, out=None, approved=False):
        return self.cli("--queries", self.queries, "--out", out or self.raw,
                        "--sleep", "0", *options, approved=approved)

    def test_presets_and_default(self):
        for mode, count, runs in ((None, 10, 5), ("quick", 5, 3), ("research", 20, 10)):
            with self.subTest(mode=mode):
                self.config = self.root / f"{mode}.json"
                conf = self.configure(*(["--mode", mode] if mode else []))
                self.assertEqual((conf["question_count"], conf["runs"]), (count, runs))
                self.assertEqual(conf["langs"], ["ko", "en"])
                self.assertEqual(conf["purpose"], "baseline")
                self.write_queries(count)
                code, _, err = self.measure("--config", self.config, "--dry-run")
                self.assertEqual(code, 0, err)
                self.assertIn(f"전체 {count * runs * 2}회", err)
        self.call.assert_not_called()
        self.assertFalse(self.raw.parent.exists())

    def test_custom_single_language_and_experiment_total(self):
        self.configure("--mode", "custom", "--question-count", "3", "--runs", "4",
                       "--langs", "en", "--purpose", "experiment")
        self.write_queries(3, ("en",))
        before = self.config.read_bytes()
        code, _, err = self.measure("--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("전체 12회 중 남은 호출 12회", err)
        self.assertIn("목적 전체 예상 24회", err)
        self.assertEqual(before, self.config.read_bytes())
        self.assertFalse(self.raw.parent.exists())
        self.call.assert_not_called()

    def test_invalid_choices_do_not_write_config(self):
        cases = [
            ["--mode", "custom"],
            ["--mode", "custom", "--question-count", "2"],
            ["--question-count", "0"], ["--runs", "-1"], ["--runs", "1.5"],
            ["--langs", ""], ["--langs", "ko,ko"], ["--langs", "ja"], ["--langs", "ko,"],
            ["--purpose", "other"], ["--mode", "quick", "--runs", "4"],
        ]
        for options in cases:
            with self.subTest(options=options):
                code, _, _ = self.cli("--configure", "--config", self.config, *options)
                self.assertNotEqual(code, 0)
                self.assertFalse(self.config.exists())
        self.call.assert_not_called()

    def test_existing_config_and_user_fields_preserved(self):
        conf = self.configure()
        conf["user_notes"] = {"memo": "보존할 사용자 설정"}
        self.config.write_text(json.dumps(conf, ensure_ascii=False))
        original = self.config.read_bytes()
        self.configure()
        self.assertEqual(original, self.config.read_bytes())
        for options in (("--mode", "quick"), ("--runs", "9"), ("--langs", "ko"),
                        ("--purpose", "experiment"), ("--question-count", "5")):
            code, _, _ = self.cli("--configure", "--config", self.config, *options)
            self.assertNotEqual(code, 0)
            self.assertEqual(original, self.config.read_bytes())

    def test_query_mismatches_fail_before_calls(self):
        self.configure("--mode", "quick")
        cases = []
        cases.append(self.write_queries(4))
        cases.append(self.write_queries(5, ("ko",)))
        duplicate = self.write_queries(5)
        duplicate["queries"][1]["id"] = duplicate["queries"][0]["id"]
        cases.append(duplicate)
        blank = self.write_queries(5)
        blank["queries"][0]["en"] = "  "
        cases.append(blank)
        for spec in cases:
            self.queries.write_text(json.dumps(spec))
            code, _, _ = self.measure("--dry-run")
            self.assertNotEqual(code, 0)
        self.assertFalse(self.raw.parent.exists())
        self.call.assert_not_called()

    def test_missing_or_invalid_config_requires_setup(self):
        self.write_queries(10)
        self.assertNotEqual(self.measure("--dry-run")[0], 0)
        for config in ([], {}, {"mode": "quick", "question_count": True, "runs": 3,
                               "langs": ["ko"], "purpose": "baseline"}):
            self.config.write_text(json.dumps(config))
            self.assertNotEqual(self.measure("--dry-run")[0], 0)
        self.call.assert_not_called()

    def test_no_approval_means_no_calls_or_outputs(self):
        self.configure("--mode", "quick")
        self.write_queries(5)
        before = self.config.read_bytes()
        self.assertNotEqual(self.measure()[0], 0)
        with patch("builtins.input", return_value="n"):
            self.assertEqual(self.measure(approved=True)[0], 0)
        self.call.assert_not_called()
        self.assertEqual(before, self.config.read_bytes())
        self.assertFalse(self.raw.parent.exists())

    def test_approved_measurement_resume_and_remeasurement(self):
        conf = self.configure("--mode", "custom", "--question-count", "2", "--runs", "2",
                              "--langs", "ko", "--purpose", "experiment")
        conf["user_notes"] = "keep"
        self.config.write_text(json.dumps(conf))
        self.write_queries(2, ("ko",))
        code, _, err = self.measure("--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.call.call_count, 4)
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved["user_notes"], "keep")
        self.assertEqual(saved["model"], "test-model")
        meta = self.raw.with_name("meta.json").read_bytes()
        raw = self.raw.read_bytes()
        self.assertEqual(self.measure("--yes")[0], 0)
        self.assertEqual(self.call.call_count, 4)
        self.assertEqual(self.raw.read_bytes(), raw)
        self.assertEqual(self.raw.with_name("meta.json").read_bytes(), meta)
        after = self.root / "after" / "raw.jsonl"
        with patch.dict(os.environ, {"GEO_KO_MODEL": "different-env-model"}):
            self.assertEqual(self.measure("--yes", out=after)[0], 0)
        self.assertEqual(self.call.call_count, 8)
        self.assertTrue(all(json.loads(line)["model"] == "test-model"
                            for line in after.read_text().splitlines()))
        self.assertEqual(json.loads(self.config.read_text()), saved)

    def test_remaining_count_includes_failures(self):
        self.configure("--mode", "custom", "--question-count", "2", "--runs", "2", "--langs", "ko")
        self.write_queries(2, ("ko",))
        self.raw.parent.mkdir()
        self.raw.write_text(json.dumps({"query_id": "q0", "lang": "ko", "run": 1, "error": None})
                            + "\n" + json.dumps({"query_id": "q1", "lang": "ko", "run": 1,
                                                  "error": "failed"}) + "\n")
        code, _, err = self.measure("--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("전체 4회 중 남은 호출 3회", err)
        self.call.assert_not_called()
        self.assertEqual(self.measure("--yes")[0], 0)
        self.assertEqual(self.call.call_count, 3)
        self.assertIn("남은 호출 0회", self.measure("--dry-run")[2])

    def test_dry_run_needs_no_key_or_model(self):
        self.configure("--mode", "quick")
        self.write_queries(5)
        with patch.dict(os.environ, {}, clear=True):
            code, _, err = self.measure("--dry-run")
        self.assertEqual(code, 0, err)
        self.call.assert_not_called()

    def test_interactive_approval(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        self.write_queries(1, ("ko",))
        with patch("builtins.input", return_value="yes"):
            self.assertEqual(self.measure(approved=True)[0], 0)
        self.assertEqual(self.call.call_count, 1)

    def test_existing_output_conditions_must_match(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        self.write_queries(1, ("ko",))
        self.assertEqual(self.measure("--yes")[0], 0)
        conf = json.loads(self.config.read_text())
        conf["runs"] = 2
        self.config.write_text(json.dumps(conf))
        self.assertNotEqual(self.measure("--yes")[0], 0)
        self.assertEqual(self.call.call_count, 1)

    def test_changed_queries_or_model_rejected_after_baseline(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        spec = self.write_queries(1, ("ko",))
        self.assertEqual(self.measure("--yes")[0], 0)
        after = self.root / "after" / "raw.jsonl"
        self.assertNotEqual(self.measure("--yes", "--model", "changed", out=after)[0], 0)
        spec["queries"][0]["ko"] = "changed question"
        self.queries.write_text(json.dumps(spec))
        self.assertNotEqual(self.measure("--yes", out=after)[0], 0)
        self.assertEqual(self.call.call_count, 1)
        self.assertFalse(after.exists())

    def test_usage_and_response_are_saved_without_more_calls(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        self.write_queries(1, ("ko",))
        self.assertEqual(self.measure("--yes", "--max-attempts", "1")[0], 0)
        row = json.loads(self.raw.read_text())
        attempt = json.loads(self.raw.with_name("attempts.jsonl").read_text())
        self.assertEqual(row["usage"]["input_tokens"], 12)
        self.assertEqual(row["response"], attempt["response"])
        self.assertEqual(self.call.call_count, 1)

    def test_empty_or_incomplete_responses_are_failed_and_preserved(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        self.write_queries(1, ("ko",))
        for status, output in (("completed", []), ("incomplete", [{"type": "message", "content": [{"type": "output_text", "text": "partial"}]}])):
            with self.subTest(status=status):
                self.call.return_value = {"status": status, "output": output}
                self.measure("--yes", "--max-attempts", "1")
                self.assertTrue(json.loads(self.raw.read_text().splitlines()[-1])["error"])
                self.assertIn("남은 호출 1회", self.measure("--dry-run")[2])
        self.assertEqual(self.call.call_count, 2)
        self.assertEqual(len(self.raw.with_name("attempts.jsonl").read_text().splitlines()), 2)

    def test_attempt_limit_and_secret_redaction(self):
        self.configure("--mode", "custom", "--question-count", "1", "--runs", "1", "--langs", "ko")
        self.write_queries(1, ("ko",))
        self.call.side_effect = RuntimeError("failed test-key")
        self.measure("--yes", "--max-attempts", "1")
        self.assertEqual(self.call.call_count, 1)
        self.assertNotIn("test-key", self.raw.read_text())
        self.assertNotIn("test-key", self.raw.with_name("attempts.jsonl").read_text())


if __name__ == "__main__":
    unittest.main()
