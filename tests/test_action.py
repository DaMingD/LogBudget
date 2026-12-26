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
