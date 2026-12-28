"""Replay two LiteLLM releases and check a synthetic duplicate-log control."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CLI = HERE.parents[1] / "logbudget.py"
MODES = ("normal", "rejected", "stream")
REQUESTS = 100


def capture(directory, version):
    directory.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(Path.home())}
    run = subprocess.run(
        [
            "uv",
            "run",
            "--no-project",
            "--isolated",
            "--python",
            "3.12",
            "--with",
            f"litellm[proxy]=={version}",
            "python",
            "-u",
            str(HERE / "workload.py"),
            str(REQUESTS),
        ],
        cwd=directory,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=600,
    )
    if run.returncode:
        sys.stderr.buffer.write(run.stdout[-3000:])
        raise RuntimeError(f"LiteLLM {version} workload failed")
    lines = iter(run.stdout.splitlines(keepends=True))
    for mode in MODES:
        for raw in lines:
            if raw.strip() == f"BEGIN {mode}".encode():
                break
        else:
            raise ValueError(f"Missing start of {mode}")
        with (directory / mode).open("wb") as out:
            for raw in lines:
                if raw.strip() == f"END {mode}".encode():
                    break
                if json.loads(raw).get("component") != "httpx":
                    out.write(raw)
            else:
                raise ValueError(f"Incomplete {mode}")
        if not (directory / mode).stat().st_size:
            raise ValueError(f"No proxy logs for {mode}")


def compare(left, right, duplicate=False):
    run = subprocess.run(
        [
            sys.executable,
            str(CLI),
            str(left),
            str(right),
            "--jsonl",
            "--json",
            "--units",
            str(REQUESTS),
            str(REQUESTS),
        ],
        stdout=subprocess.PIPE,
    )
    if run.returncode not in (0, 1):
        raise RuntimeError("Invalid comparison")
    report = json.loads(run.stdout)
    a, b = report["baseline"], report["candidate"]
    print(
        f"{left.name:9} {left.parent.name} -> {right.parent.name}: "
        f"{a['lines']} -> {b['lines']} lines, {a['bytes']} -> {b['bytes']} bytes, "
        f"{report['status']} {report['issues']}",
        flush=True,
    )
    expected = ["bytes_per_unit", "lines_per_unit"] if duplicate else []
    if report["issues"] != expected or run.returncode != int(duplicate):
        raise RuntimeError("Unexpected LogBudget result")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        old, new, repeat, fault = (
            Path(tmp) / name for name in ("1.115.0", "1.115.1", "repeat", "duplicates")
        )
        for path, version in ((old, old.name), (new, new.name), (repeat, new.name)):
            print(f"Running LiteLLM {version} ({path.name})", flush=True)
            capture(path, version)
        fault.mkdir()
        for mode in MODES:
            compare(old / mode, new / mode)
            compare(new / mode, repeat / mode)
            data = (repeat / mode).read_bytes()
            (fault / mode).write_bytes(data + data)
            compare(repeat / mode, fault / mode, duplicate=True)
    print("All nine checks matched expectations.")


if __name__ == "__main__":
    main()
