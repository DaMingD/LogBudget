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


def summary(report):
    a, b = report["baseline"], report["candidate"]
    x, y = report["units"]
    rows = [
        ("Workload units", x, y),
        ("Lines", a["lines"], b["lines"]),
        ("Bytes", a["bytes"], b["bytes"]),
        ("Largest line (bytes)", a["peak"], b["peak"]),
        ("Lines / unit", a["lines"] / x, b["lines"] / y),
        ("Bytes / unit", a["bytes"] / x, b["bytes"] / y),
    ]
    lines = [
        "## LogBudget · " + report["status"].upper(),
        "",
        "| Metric | Baseline | Candidate |",
        "|---|---:|---:|",
    ]
    for name, left, right in rows:
        fmt = ",.3f" if isinstance(left, float) else ","
        lines.append(f"| {name} | {left:{fmt}} | {right:{fmt}} |")
    details = list(report["issues"])
    for key, delta in report["added_value_bytes_per_unit"].items():
        details.append(f"{key!r} +{delta:g} value bytes/unit")
    if details:
        lines.extend(["", "<pre>" + html.escape("\n".join(details)) + "</pre>"])
    return "\n".join(lines)


def main():
    outputs = {}
    try:
        block = flag("LB_FAIL", "fail-on-regression")
        with sources() as (paths, commits):
            code, report = compare(paths)
        if commits:
            report["commits"] = dict(zip(("baseline", "candidate"), commits))
        outputs["report"] = json.dumps(report, separators=(",", ":"))
        status = report["status"]
        body = summary(report)
        if commits:
            body += f"\n\nCaptured `{commits[0][:12]}` → `{commits[1][:12]}`"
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
