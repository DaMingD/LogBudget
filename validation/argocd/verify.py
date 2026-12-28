"""Run the Argo CD notification log replay from a LogBudget checkout."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parents[1] / "logbudget.py"
ENGINE = "argoproj/notifications-engine"
CONTROLLER = "pkg/controller/controller.go"
START, END = "Start processing", "Processing completed"


def source(repo, commit, path, digest):
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/{path}"
    raw = subprocess.check_output(
        ["curl", "-fsSL", "--retry", "2", "--max-time", "45", url]
    )
    if hashlib.sha256(raw).hexdigest() != digest:
        raise RuntimeError(f"Unexpected source checksum for {url}")
    return raw.decode()


def emitter(commit, digest, name):
    text = source(ENGINE, commit, CONTROLLER, digest)
    body = re.search(
        r"^func logTriggerResults\(.*?\n}", text, re.MULTILINE | re.DOTALL
    ).group()
    return body.replace("logTriggerResults", name).replace(
        "triggers.ConditionResult", "Result"
    )


def build(root):
    baseline = emitter(
        "adb8572f32ba5a8f411afb87bfeb6c5fb4d1258b",
        "6f88ace13a09bd569c0fe883f3a0fb76acf6ee7b909add17b4118c415e5b05d0",
        "baseline",
    )
    patched = emitter(
        "7e20d508a2e16c3831ed97a8c9be233e753c279c",
        "14800c8ece9538dc456b94082e77a90ea753764a3f50d9301bfb8e7959529b1a",
        "patched",
    )
    cli = source(
        "argoproj/argo-cd",
        "9faa15ee6a76bd05d8dbd0cd944833386192cce7",
        "util/cli/cli.go",
        "b1da2e0aed9d1a8a3e1992224741b4bfcb77173fb1a0ee28006076725f1868e1",
    )
    formatter = cli[
        cli.index("// NewNotificationTriggerResultFormatter") : cli.index(
            "// SetLogLevel parses"
        )
    ]
    template = (HERE / "replay.go.in").read_text()
    (root / "main.go").write_text(
        template.replace("// UPSTREAM", f"{baseline}\n{patched}\n{formatter}")
    )
    for filename in ("go.mod", "go.sum"):
        shutil.copyfile(HERE / filename, root / filename)
    binary = root / ("replay.exe" if os.name == "nt" else "replay")
    subprocess.run(
        ["go", "build", "-mod=readonly", "-o", binary, "."],
        cwd=root,
        env=dict(os.environ, GOWORK="off"),
        check=True,
    )
    return binary


def capture(binary, mode, level):
    args = [binary, mode, level]
    raw = subprocess.check_output(args)
    records = [json.loads(line) for line in raw.splitlines()]
    messages = [item["msg"] for item in records]
    visible = mode == "baseline" or level == "debug"
    trigger = "Trigger 'github-pr' FAILED | revision:  | templates: [github-pr-comment]"
    expected = [START] + [trigger] * (8 if visible else 0) + [END]
    severity = "info" if mode == "baseline" else "debug"
    if messages != expected or any(r["level"] != severity for r in records[1:-1]):
        raise RuntimeError(f"Unexpected trigger output for {mode}/{level}")
    extra = [
        json.loads(line)
        for line in subprocess.check_output([*args, "controls"]).splitlines()
    ]
    controls = [(r["level"], r["msg"]) for r in extra[len(records) :]]
    wanted = [("warning", "control warning"), ("error", "control error")]
    if mode != "formatter" or level == "debug":
        wanted.append(
            (
                severity if mode == "formatter" else "info",
                "Trigger 'control' FAILED | revision:  | templates: [test]",
            )
        )
    if visible:
        wanted.append(
            (
                severity,
                "Trigger 'github-pr' TRIGGERED | revision: 12345678 | templates: [test]",
            )
        )
    if controls != wanted:
        raise RuntimeError(f"Unexpected controls for {mode}/{level}: {controls}")
    path = binary.parent / f"{mode}-{level}.jsonl"
    path.write_bytes(raw)
    print(f"{path.stem:18} {len(records):2} lines  {len(raw):4} bytes")
    return path


def compare(before, after, regression):
    run = subprocess.run(
        [
            sys.executable,
            CLI,
            before,
            after,
            "--json",
            "--jsonl",
            "--duplicate-key",
            "msg",
            "--max-duplicate-count",
            "0",
            "--require",
            START,
            "--require",
            END,
        ],
        check=False,
        stdout=subprocess.PIPE,
    )
    if run.returncode != int(regression):
        raise RuntimeError(f"Unexpected exit code {run.returncode}")
    report = json.loads(run.stdout)
    expected = (
        {"max_duplicate_count", "bytes_per_unit", "lines_per_unit"}
        if regression
        else set()
    )
    repeats = report["candidate"]["duplicates"]["max"]
    if set(report["issues"]) != expected or repeats != (7 if regression else 0):
        raise RuntimeError(f"Unexpected comparison: {report['issues']}")
    print(f"{before.stem} -> {after.stem}: {report['status']}, {repeats} repeats")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        binary = build(Path(tmp))
        runs = {}
        for mode in ("baseline", "formatter", "engine"):
            runs[mode] = capture(binary, mode, "info")
            capture(binary, mode, "debug")
        for mode in ("formatter", "engine"):
            compare(runs["baseline"], runs[mode], False)
            compare(runs[mode], runs["baseline"], True)
    print("All checks passed, including both expected regressions.")


if __name__ == "__main__":
    main()
