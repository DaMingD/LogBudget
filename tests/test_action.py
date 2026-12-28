import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ACTION = Path(__file__).resolve().parents[1] / "action.py"


class ActionTest(unittest.TestCase):
    def compare(self, before, after, expected, **inputs):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(
                os.environ,
                GITHUB_OUTPUT=str(root / "output"),
                GITHUB_STEP_SUMMARY=str(root / "summary"),
                LB_BASELINE="base log",
                LB_CANDIDATE="-candidate",
                LB_BEFORE="1",
                LB_AFTER="1",
                LB_GROWTH="20",
                LB_TOLERANCE="0",
                LB_JSONL="false",
                LB_EMPTY="false",
                LB_FAIL="true",
                LB_REQUIRE="",
                LB_LIMIT="",
                LB_MAX_DUPLICATE_COUNT="",
                LB_DUPLICATE_KEY="",
                LB_MAX_ERRORS="",
                LB_MAX_WARNINGS="",
            )
            env.update(inputs)
            (root / "base log").write_bytes(before.encode())
            if after is not None:
                (root / "-candidate").write_bytes(after.encode())
            run = subprocess.run(
                [sys.executable, "-I", str(ACTION)],
                env=env,
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, expected, run.stderr + run.stdout)
            outputs = dict(
                line.split("=", 1)
                for line in (root / "output").read_text().splitlines()
            )
            code = int(outputs["exit-code"])
            self.assertEqual(
                code, 1 if expected == 0 and env["LB_FAIL"] == "false" else expected
            )
            self.assertEqual(outputs["status"], ["pass", "fail", "error"][code])
            summary = (root / "summary").read_text(encoding="utf-8")
            self.assertIn(outputs["status"].upper(), summary)
            return json.loads(outputs.get("report", "{}")), summary

    def test_repeat_only_regression(self):
        report, summary = self.compare(
            "secret1\nsecret2\nsecret3\n",
            "secret1\nsecret2\nsecret1\n",
            1,
            LB_MAX_DUPLICATE_COUNT="0",
        )
        self.assertEqual(report["issues"], ["max_duplicate_count"])
        self.assertEqual(report["candidate"]["duplicates"], {"total": 1, "max": 1})
        self.assertEqual(
            report["top_duplicates"], [{"first_line": 1, "baseline": 1, "candidate": 2}]
        )
        self.assertIn("| 1 | 1 | 2 | 1 |", summary)
        self.assertIn("Repeat limit exceeded", summary)
        self.assertNotIn("secret", summary + json.dumps(report))

    def test_duplicate_boundary_and_timestamp(self):
        data = (
            "2026-12-28 10:20:01.111 WARN slow\r\n"
            "2026-12-28T10:20:02Z INFO done\n"
            "[2026-12-28T10:20:03+01:00] WARN slow"
        )
        report, _ = self.compare(
            data, data, 0, LB_MAX_DUPLICATE_COUNT="1", LB_MAX_WARNINGS="2"
        )
        self.assertEqual(report["baseline"]["duplicates"]["max"], 1)
        self.assertEqual(report["candidate"]["levels"]["warnings"], 2)
        self.compare(data, data, 0, LB_MAX_DUPLICATE_COUNT="0", LB_FAIL="false")
        report, _ = self.compare(
            data, "", 0, LB_EMPTY="true", LB_MAX_DUPLICATE_COUNT="0"
        )
        self.assertEqual(report["candidate"]["duplicates"]["max"], 0)
        self.assertEqual(report["top_duplicates"], [])

    def test_duplicate_json_identity(self):
        data = (
            '{"timestamp":1,"message":"timeout","id":1}\n'
            '{"id":1, "message":"timeout","ts":2}\n'
            '{"id":2, "message":"timeout","time":3}\n'
        )
        options = {"LB_MAX_DUPLICATE_COUNT": "1", "LB_JSONL": "true"}
        report, _ = self.compare(data, data, 0, **options)
        self.assertEqual(report["candidate"]["duplicates"]["max"], 1)
        report, _ = self.compare(data, data, 1, LB_DUPLICATE_KEY="message", **options)
        self.assertEqual(report["candidate"]["duplicates"]["max"], 2)
        self.assertNotIn("timeout", json.dumps(report))

    def test_duplicate_top_five_and_default(self):
        data = "".join((str(i) + "\n") * i for i in range(2, 10))
        report, _ = self.compare(data, data, 0, LB_MAX_DUPLICATE_COUNT="8")
        self.assertEqual(
            [item["candidate"] for item in report["top_duplicates"]], [9, 8, 7, 6, 5]
        )
        self.assertEqual(report["candidate"]["duplicates"]["total"], 36)
        report, _ = self.compare(data, data, 0)
        self.assertNotIn("top_duplicates", report)
        self.assertNotIn("duplicates", report["baseline"])

    def test_duplicate_invalid_options(self):
        for inputs in [
            {"LB_MAX_DUPLICATE_COUNT": "-1"},
            {"LB_MAX_DUPLICATE_COUNT": "1.5"},
            {"LB_DUPLICATE_KEY": "message", "LB_JSONL": "true"},
            {"LB_DUPLICATE_KEY": "message", "LB_MAX_DUPLICATE_COUNT": "1"},
            {
                "LB_DUPLICATE_KEY": "message",
                "LB_MAX_DUPLICATE_COUNT": "1",
                "LB_JSONL": "true",
            },
        ]:
            self.compare("{}", "{}", 2, LB_FAIL="false", **inputs)

    def test_level_change_without_volume_growth(self):
        report, summary = self.compare("INFO ok!\n", "ERROR x!\n", 1, LB_MAX_ERRORS="0")
        self.assertEqual(report["issues"], ["max_errors"])
        self.assertEqual(report["level_limits"], {"errors": 0})
        self.assertIn("| Errors (max 0) | 0 | 1 | New |", summary)
        self.assertIn("Errors exceeded the limit", summary)

    def test_levels_json_and_aliases(self):
        data = "\n".join(
            json.dumps(item)
            for item in (
                {"level": "info", "msg": "WARN ERROR"},
                {"level": "Warning"},
                {"severity": "warn"},
                {"level": "ERROR", "severity": "ERROR"},
                {"level": "critical"},
                {"level": "FATAL"},
            )
        )
        report, _ = self.compare(
            data, data, 0, LB_JSONL="true", LB_MAX_ERRORS="3", LB_MAX_WARNINGS="2"
        )
        self.assertEqual(
            report["candidate"]["levels"], {"errors": 3, "warnings": 2, "other": 1}
        )
        report, summary = self.compare(
            data,
            data,
            0,
            LB_JSONL="true",
            LB_MAX_ERRORS="2",
            LB_MAX_WARNINGS="1",
            LB_FAIL="false",
        )
        self.assertEqual(report["issues"], ["max_errors", "max_warnings"])
        self.assertIn("Warnings exceeded the limit", summary)

    def test_level_limits_are_absolute(self):
        data = "2026-12-28T12:00:00.123Z [warn] network\n"
        report, _ = self.compare(data, data * 2, 1, LB_AFTER="2", LB_MAX_WARNINGS="1")
        self.assertEqual(report["issues"], ["max_warnings"])
        self.compare("ERROR: old", "INFO ok", 0, LB_MAX_ERRORS="0")
        self.compare("[INFO] old", "", 0, LB_MAX_ERRORS="0", LB_EMPTY="true")

    def test_level_input_errors(self):
        for value in ("-1", "0.5", "true"):
            self.compare("INFO ok", "INFO ok", 2, LB_MAX_ERRORS=value)
        for line in ("{}", '{"level":2}', '{"level":"unknown"}'):
            self.compare(
                '{"level":"info"}',
                line,
                2,
                LB_JSONL="true",
                LB_MAX_WARNINGS="1",
                LB_FAIL="false",
            )
        _, summary = self.compare(
            "INFO ok", "INFO ok\nprivate data", 2, LB_MAX_ERRORS="0"
        )
        self.assertIn(":2: missing or unsupported log level", summary)
        self.assertNotIn("private data", summary)
        report, _ = self.compare("unstructured", "unstructured", 0)
        self.assertNotIn("levels", report["candidate"])
        self.assertNotIn("level_limits", report)

    def test_traffic(self):
        self.compare("x\n", "x\nx\n", 0, LB_AFTER="2")

    def test_growth(self):
        self.compare("12345", "123456", 0)
        self.compare("12345", "1234567", 1)
        self.compare("12345", "1234567", 0, LB_TOLERANCE="2")

    def test_report_only(self):
        report, summary = self.compare(
            "{}",
            '{"</pre>\\nstatus=pass":"secret"}',
            0,
            LB_JSONL="true",
            LB_FAIL="false",
        )
        self.assertEqual(report["status"], "fail")
        self.assertNotIn("secret", summary)
        self.assertIn("&lt;/pre&gt;", summary)

    def test_signals(self):
        report, _ = self.compare("ok\nbad\n", "ok\n", 1, LB_REQUIRE="ok\nbad")
        self.assertEqual(report["issues"], ["signal_drop:bad"])

    def test_empty_and_peak(self):
        self.compare("ok", "", 1)
        self.compare("ok", "", 0, LB_EMPTY="true")
        self.compare("abc", "abc", 1, LB_LIMIT="2")

    def test_invalid_always_blocks(self):
        for after, inputs in [
            (None, {}),
            ("x", {"LB_JSONL": "true"}),
            ("x", {"LB_AFTER": "0"}),
            ("x", {"LB_EMPTY": "maybe"}),
            ("x", {"LB_GROWTH": "--help"}),
        ]:
            with self.subTest(inputs=inputs):
                self.compare("x", after, 2, LB_FAIL="false", **inputs)
