import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ACTION = Path(__file__).resolve().parents[1] / "action.py"


class CaptureTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def commit(self, payload):
        (self.repo / "event").write_text(payload)
        self.git("add", "event")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "fixture",
        )
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "-q")
        self.base = self.commit("x\n")
        self.head = self.commit("xxxx\n")
        self.commit("unrelated checkout\n")
        (self.repo / "event").write_text("dirty\n")
        self.trees = self.git("worktree", "list")

    def invoke(self, expected, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("LB_")}
        env.update(
            GITHUB_EVENT_NAME="pull_request",
            LB_PR_BASE=self.base,
            LB_PR_HEAD=self.head,
            GITHUB_OUTPUT=str(self.repo / "outputs"),
            GITHUB_STEP_SUMMARY=str(self.repo / "summary"),
            LB_SETUP="echo do-not-collect; touch ready",
            LB_COMMAND="test -e ready; cat event; echo e >&2",
            LB_BEFORE="1",
            LB_AFTER="1",
            LB_JSONL="false",
            LB_EMPTY="false",
            LB_FAIL="false",
            LB_TOLERANCE="0",
            LB_GROWTH="20",
        )
        env.update(extra)
        result = subprocess.run(
            [sys.executable, "-I", str(ACTION)],
            cwd=self.repo,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("do-not-collect", result.stdout + result.stderr)
        self.assertEqual(self.git("worktree", "list"), self.trees)
        self.assertEqual((self.repo / "event").read_text(), "dirty\n")
        return dict(
            line.split("=", 1)
            for line in (self.repo / "outputs").read_text().splitlines()
        )

    def test_pull_request_ignores_checkout_and_setup(self):
        data = self.invoke(0)
        self.assertEqual(data["status"], "fail")
        report = json.loads(data["report"])
        self.assertEqual(
            report["commits"], {"baseline": self.base, "candidate": self.head}
        )
        self.assertEqual(report["baseline"]["bytes"], 4)
        self.assertEqual(report["candidate"]["bytes"], 7)
        self.assertEqual(report["candidate"]["lines"], 2)

    def test_push(self):
        data = self.invoke(
            1,
            GITHUB_EVENT_NAME="push",
            LB_PREVIOUS=self.base,
            GITHUB_SHA=self.head,
            LB_FAIL="true",
        )
        self.assertEqual(data["exit-code"], "1")

    def test_explicit_refs(self):
        data = self.invoke(0, LB_BASE=self.head, LB_HEAD=self.base)
        self.assertEqual(data["status"], "pass")

    def test_invalid_capture(self):
        cases = [
            {"LB_SETUP": "exit 9"},
            {"LB_COMMAND": "false | cat"},
            {"LB_COMMAND": "sleep 5", "LB_TIMEOUT": "1"},
            {"GITHUB_EVENT_NAME": "pull_request_target"},
            {"LB_BASE": "not-a-ref"},
            {"LB_BASE": self.head},
            {"LB_BASELINE": "event"},
            {"LB_COMMAND": "if grep -q xxxx event; then exit 1; fi; cat event"},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.invoke(2, **case)["status"], "error")
