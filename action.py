"""GitHub Actions adapter. Keep comparison policy in the CLI."""

import html
import json
import os
import subprocess
import sys
from pathlib import Path

# The adapter runs with python -I, outside the caller's import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture import sources
from comment.report import summary


def flag(name, label):
    value = os.environ[name].lower()
    if value not in ("true", "false"):
        raise ValueError(f"{label} must be true or false")
    return value == "true"


def compare(paths):
    env = os.environ
    for label, path in zip(("baseline", "candidate"), paths):
        if not path or not Path(path).is_file():
            raise ValueError(f"{label} must point to an existing file")
    args = [
        sys.executable,
        "-I",
        str(Path(__file__).with_name("logbudget.py")),
        "--json",
    ]
    for key, option in (("LB_JSONL", "jsonl"), ("LB_EMPTY", "allow-empty")):
        if flag(key, option):
            args.append("--" + option)
    args.extend(
        ["--growth=" + env["LB_GROWTH"], "--byte-tolerance=" + env["LB_TOLERANCE"]]
    )
    if env.get("LB_LIMIT"):
        args.append("--max-line-bytes=" + env["LB_LIMIT"])
    for name in ("errors", "warnings"):
        value = env.get("LB_MAX_" + name.upper())
        if value:
            args.append(f"--max-{name}={value}")
    if env.get("LB_MAX_DUPLICATE_COUNT"):
        args.append("--max-duplicate-count=" + env["LB_MAX_DUPLICATE_COUNT"])
    if env.get("LB_NORMALIZE"):
        args.append("--normalize=" + env["LB_NORMALIZE"])
    for key, option in (
        ("LB_DUPLICATE_KEY", "duplicate-key"),
        ("LB_IGNORE_FIELD", "ignore-field"),
    ):
        if env.get(key) and not env[key].strip():
            raise ValueError(f"{option} requires a field name")
        for field in env.get(key, "").splitlines():
            if field.strip():
                args.append(f"--{option}={field}")
    for signal in env.get("LB_REQUIRE", "").splitlines():
        if signal.strip():
            args.append("--require=" + signal)
    try:
        counts = [str(int(env[key])) for key in ("LB_BEFORE", "LB_AFTER")]
    except ValueError:
        raise ValueError("Workload counts must be integers") from None
    args.extend(["--units", *counts, "--", *paths])
    run = subprocess.run(args, capture_output=True, encoding="utf-8", check=False)
    if run.returncode == 2:
        raise ValueError(run.stderr.strip().splitlines()[-1])
    if run.returncode not in (0, 1):
        raise ValueError("The LogBudget CLI could not complete the comparison")
    return run.returncode, json.loads(run.stdout)


def main():
    outputs = {}
    try:
        block = flag("LB_FAIL", "fail-on-regression")
        with sources() as (paths, commits):
            code, report = compare(paths)
        if commits:
            report["commits"] = dict(zip(("baseline", "candidate"), commits))
        report["budget"] = {
            "growth": float(os.environ["LB_GROWTH"]),
            "tolerance": int(os.environ["LB_TOLERANCE"]),
            "limit": int(os.environ["LB_LIMIT"])
            if os.environ.get("LB_LIMIT")
            else None,
            "blocking": block,
        }
        outputs["report"] = json.dumps(report, separators=(",", ":"))
        status = report["status"]
        body = summary(report)
        message = f"LogBudget {status} ({len(report['issues'])} budget violations)"
    except (ValueError, OSError) as exc:
        code, status, block = 2, "error", True
        message = str(exc)
        body = "## LogBudget · ERROR\n\n<pre>" + html.escape(message) + "</pre>"
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for key, value in {"status": status, "exit-code": code, **outputs}.items():
            print(f"{key}={value}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print(body, file=out)
    if code:
        level = "error" if block else "warning"
        safe = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level}::{safe}")
    else:
        print(message)
    return code if block else 0


if __name__ == "__main__":
    sys.exit(main())
