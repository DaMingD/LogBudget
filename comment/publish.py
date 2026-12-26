"""Publish a best-effort report from a separate job with no workload checkout."""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report import summary


def request(path, method="GET", body=None):
    url = (
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    )
    headers = {
        "Authorization": "Bearer " + os.environ["LB_TOKEN"],
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    data = json.dumps({"body": body}).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.load(response)


def publish(api, pr, head, key, run, link, body):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", key):
        raise ValueError("Invalid report key")
    marker = f"<!-- logbudget:{key} -->"
    content = f"{marker}\n<!-- run:{run} -->\n{body}\n\n[View workflow run]({link}) · PR head `{head[:12]}`"
    listing = f"issues/{pr}/comments"
    target = None
    page = 1
    while not target:
        comments = api(f"{listing}?per_page=100&page={page}")
        for comment in comments:
            if comment["user"]["login"] != "github-actions[bot]":
                continue
            text = comment["body"]
            if not text.startswith(marker + "\n"):
                continue
            previous = re.search(r"<!-- run:(\d+) -->", text)
            if previous and int(previous[1]) > run:
                return "Skipped older run"
            target = "issues/comments/" + str(int(comment["id"]))
            break
        if len(comments) < 100:
            break
        page += 1
    pull = api(f"pulls/{pr}")
    if pull["state"] != "open" or pull["head"]["sha"] != head:
        return "Skipped closed or outdated PR"
    result = api(target or listing, "PATCH" if target else "POST", content)
    return "Published " + result["html_url"]


def main():
    env = os.environ
    try:
        run = int(env["GITHUB_RUN_ID"])
        link = (
            f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{run}"
        )
        raw = env.get("LB_REPORT", "")
        body = (
            summary(json.loads(raw))
            if raw
            else "## LogBudget · ERROR\n\nNo comparison was produced. Check the workflow run for input or workload failures."
        )
        print(
            publish(
                request,
                int(env["LB_PR"]),
                env["LB_SHA"],
                env["LB_KEY"],
                run,
                link,
                body,
            )
        )
    except urllib.error.HTTPError as exc:
        print(
            f"::warning::LogBudget comment unavailable (HTTP {exc.code}). See the job summary."
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
        AttributeError,
    ) as exc:
        print(
            f"::warning::LogBudget comment unavailable ({type(exc).__name__}). See the job summary."
        )


if __name__ == "__main__":
    main()
