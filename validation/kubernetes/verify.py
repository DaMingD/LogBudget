"""Replay the probe log pattern from kubernetes/kubernetes#135996."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

CLI = Path(__file__).resolve().parents[2] / "logbudget.py"
ISSUE = "https://api.github.com/repos/kubernetes/kubernetes/issues/135996"
SHA256 = "0e54fe59987f175e02fef45ff5d983ac0275a38d9f809575d8d45ce06d055962"


def upstream():
    with urlopen(ISSUE, timeout=30) as response:
        body = json.load(response)["body"]
    lines = [line for line in body.splitlines() if "kubelet[" in line]
    data = ("\n".join(lines) + "\n").encode()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit("Upstream sample changed. Review the issue before replaying.")
    return data


def fixture():
    lines = []
    for i in range(7):
        kind, line = ("Readiness", 209) if i in (2, 3, 5) else ("Startup", 197)
        lines.append(
            f"Jan 02 17:14:0{i} node kubelet[123]: E0102 17:14:0{i}.123456 "
            f'  123 prober_manager.go:{line}] "{kind} probe already exists for container" '
            f'pod="demo/pod-{i}" containerName="worker-{i}"\n'
        )
    return "".join(lines).encode()


def check(path, limit, normalized, expected_exit):
    command = [
        sys.executable,
        CLI,
        path,
        path,
        "--json",
        "--max-duplicate-count",
        str(limit),
    ]
    if normalized:
        command.extend(["--normalize", "klog", "--max-errors", "7"])
    run = subprocess.run(command, stdout=subprocess.PIPE, check=False)
    if run.returncode != expected_exit:
        raise RuntimeError(f"Expected exit {expected_exit}, got {run.returncode}")
    report = json.loads(run.stdout)
    candidate = report["candidate"]
    groups = [row["candidate"] for row in report["top_duplicates"]]
    expected = ["max_duplicate_count"] if expected_exit else []
    if (
        report["issues"] != expected
        or groups != ([4, 3] if normalized else [])
        or candidate["duplicates"]
        != ({"total": 5, "max": 3} if normalized else {"total": 0, "max": 0})
        or candidate["lines"] != 7
        or candidate["bytes"] != path.stat().st_size
        or (normalized and candidate["levels"]["errors"] != 7)
    ):
        raise RuntimeError("Unexpected replay metrics")
    mode = "klog" if normalized else "text"
    print(
        f"{mode} limit={limit} {report['status']} groups={groups} repeats={candidate['duplicates']['total']}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upstream",
        action="store_true",
        help="Fetch and verify the public GitHub issue sample",
    )
    args = parser.parse_args()
    data = upstream() if args.upstream else fixture()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kubelet.log"
        path.write_bytes(data)
        print(f"{len(data)} bytes, 7 lines")
        check(path, 0, False, 0)
        check(path, 0, True, 1)
        check(path, 2, True, 1)
        check(path, 3, True, 0)
    print("All checks passed, including both expected budget failures.")


if __name__ == "__main__":
    main()
