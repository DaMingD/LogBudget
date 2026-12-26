import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from comment.publish import main, publish
from comment.report import summary


class ReportTest(unittest.TestCase):
    def test_growth_and_signal(self):
        a = {"lines": 1, "bytes": 12, "peak": 12, "signals": {"checkout": 1}}
        b = {"lines": 1, "bytes": 48, "peak": 48, "signals": {}}
        body = summary(
            {
                "baseline": a,
                "candidate": b,
                "units": [1, 1],
                "issues": ["bytes_per_unit", "signal_drop:checkout"],
                "budget": {
                    "growth": 20,
                    "blocking": False,
                    "tolerance": 0,
                    "limit": None,
                },
                "added_value_bytes_per_unit": {"payload": 23},
            }
        )
        for term in [
            "FAIL",
            "Report only",
            "+300.0%",
            "payload",
            "-100.0%",
            "checkout",
            "Required signal rate fell",
        ]:
            self.assertIn(term, body)

    def test_traffic_and_zero(self):
        a = {"lines": 1, "bytes": 12, "peak": 12, "signals": {}}
        b = {"lines": 2, "bytes": 24, "peak": 12, "signals": {}}
        data = {
            "baseline": a,
            "candidate": b,
            "units": [1, 2],
            "issues": [],
            "budget": {"growth": 20, "blocking": True, "tolerance": 0, "limit": None},
            "added_value_bytes_per_unit": {},
        }
        self.assertIn("Total bytes increased", summary(data))
        a.update(lines=0, bytes=0, peak=0)
        self.assertIn("New", summary(data))

    def publish(self, api):
        return publish(api, 7, "abc", "default", 30, "https://example.org", "report")

    def test_create_update_and_stale(self):
        pull = {"state": "open", "head": {"sha": "abc"}}
        result = {"html_url": "url"}
        api = Mock(side_effect=[[], pull, result])
        self.publish(api)
        path, method, text = api.call_args.args
        self.assertEqual((path, method), ("issues/7/comments", "POST"))
        bot = {"id": 8, "user": {"login": "github-actions[bot]"}, "body": text}
        other = dict(bot, user={"login": "contributor"})
        api = Mock(side_effect=[[other] * 100, [bot], pull, result])
        self.publish(api)
        self.assertEqual(api.call_args.args[:2], ("issues/comments/8", "PATCH"))
        self.assertIn(
            "Skipped", self.publish(Mock(side_effect=[[], dict(pull, state="closed")]))
        )
        self.assertIn(
            "Skipped",
            self.publish(Mock(side_effect=[[], dict(pull, head={"sha": "new"})])),
        )
        bot["body"] = text.replace("run:30", "run:31")
        self.assertIn("Skipped", self.publish(Mock(side_effect=[[bot]])))

    def test_permission_failure_warns(self):
        with (
            patch.dict(
                os.environ,
                GITHUB_RUN_ID="2",
                GITHUB_SERVER_URL="https://github.com",
                GITHUB_REPOSITORY="owner/repo",
                LB_REPORT="",
                LB_PR="7",
                LB_SHA="abc",
                LB_KEY="default",
            ),
            patch(
                "comment.publish.request", side_effect=HTTPError("", 403, "", {}, None)
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            main()
        self.assertIn("::warning::", output.getvalue())
