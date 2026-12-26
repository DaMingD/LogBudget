"""Run with uv run validation/verify.py. Downloads pinned upstream source into a temporary directory."""

# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest","structlog","starlette"]
# ///
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

here = Path(__file__).resolve().parent
sources = {}
for repo, n, path, base, head in [
    (
        "longhorn/longhorn-tests",
        3864,
        "e2e/libs/csi_volume_snapshot/csi_volume_snapshot.py",
        "6f057602d795307195a8e8c24765685689c70d2f",
        "8440e1a1062fce347afef34f396d27c08900505e",
    ),
    (
        "openSUSE/qem-bot",
        658,
        "openqabot/repodiff.py",
        "6458c42bf28c66dbb6a6e9c0358a75926310dbf4",
        "5a50f5588875c417d3e8052bb7e0140d72a6db65",
    ),
    (
        "edx/frontend-logging",
        50,
        "src/DatadogLoggingService.js",
        "2feb17c261d00d0f6434bef980b8c2b225d70b50",
        "4b68ed1a195bc991f44457f46163c6ca7ed7e278",
    ),
]:
    for tag, sha in [("base", base), ("head", head)]:
        sources[f"{n}{tag}{Path(path).suffix}"] = f"{repo}/{sha}/{path}"
for f in [
    "loggers/__init__.py",
    "loggers/handlers.py",
    "utils/native_path_leases.py",
    "tests/log_budget/__init__.py",
    "tests/log_budget/replay.py",
    "tests/log_budget/session.py",
    "tests/log_budget/policy.py",
]:
    sources["un/" + f] = (
        "unslothai/unsloth/b734b3aac31ac82b1dece53887cc87d1369b3ee8/studio/backend/" + f
    )


def get(name):
    Path(name).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "curl",
            "--retry",
            "2",
            "-fsSL",
            "https://raw.githubusercontent.com/" + sources[name],
            "-o",
            name,
        ],
        check=True,
    )


def generate():
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(get, sources))
    for cmd in [[sys.executable, here / "replay.py"], ["node", here / "replay.cjs"]]:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    for tag, before, after in [
        ("un", "", ""),
        ("large", '"request_completed",', '"request_completed", payload="x"*4096,'),
        ("silent", "not excluded\n", "not excluded and status_code < 500\n"),
    ]:
        if before:
            shutil.copytree("un", tag, ignore=shutil.ignore_patterns("__pycache__"))
            path = Path(tag) / "loggers/handlers.py"
            src = path.read_text()
            assert src.count(before) == 1
            path.write_text(src.replace(before, after))
        subprocess.run(
            [sys.executable, here / "studio.py", tag],
            env=dict(
                os.environ,
                PYTHONPATH=os.pathsep.join(
                    [str(Path(tag).resolve()), str(Path(tag, "tests").resolve())]
                ),
            ),
            check=True,
        )


def check(title, base, head, expected, *args):
    result = subprocess.run(
        [
            sys.executable,
            here.parent / "logbudget.py",
            base + ".log",
            head + ".log",
            "--json",
            *args,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected, (title, result.stdout, result.stderr)
    if expected == 2:
        print(title, "invalid input rejected")
        return
    obj = json.loads(result.stdout)
    print(
        title,
        obj["baseline"]["bytes"],
        "->",
        obj["candidate"]["bytes"],
        obj["status"],
        obj["issues"],
        obj["added_value_bytes_per_unit"],
    )


def verify():
    for name in ["snap2048", "q10-1000", "logstrue"]:
        opts = ["--jsonl", "--require", "checkout failed"] if name == "logstrue" else []
        check(name + " regression", name + "head", name + "base", 1, *opts)
        check(name + " fix", name + "base", name + "head", 0, *opts)
    check(
        "larger field", "idleun", "idlelarge", 1, "--jsonl", "--units", "4985", "4985"
    )
    check(
        "lost errors",
        "failureun",
        "failuresilent",
        1,
        "--jsonl",
        "--require",
        '"status_code":500',
    )
    check("unchanged filter", "logsfalsebase", "logsfalsehead", 0, "--jsonl")
    check("same template", "snap0base", "snap2048base", 1)
    data = Path("logstruehead.log").read_bytes()
    Path("twice.log").write_bytes(data * 2)
    check(
        "double load",
        "logstruehead",
        "twice",
        0,
        "--units",
        "100",
        "200",
        "--require",
        "checkout failed",
    )
    check("zero logs", "q20-1000head", "q20-1000head", 2)
    check("small debug fix", "q10-3base", "q10-3head", 1)
    check("intentional silence", "q20-1000base", "q20-1000head", 1)

    check(
        "small debug tolerated", "q10-3base", "q10-3head", 0, "--byte-tolerance", "128"
    )
    check(
        "large debug still caught",
        "q10-1000head",
        "q10-1000base",
        1,
        "--byte-tolerance",
        "128",
    )
    check("silence opted in", "q20-1000base", "q20-1000head", 0, "--allow-empty")
    check(
        "mandatory signal protected",
        "logstruehead",
        "q20-1000head",
        1,
        "--allow-empty",
        "--require",
        "checkout failed",
    )
    check("line ceiling", "snap2048head", "snap2048head", 1, "--max-line-bytes", "60")
    check("invalid workload", "snap2048head", "snap2048head", 2, "--units", "0", "100")
    check(
        "missing baseline signal",
        "logstruehead",
        "logstruehead",
        2,
        "--require",
        "missing",
    )
    check("malformed JSON", "snap0base", "snap0head", 2, "--jsonl")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        generate()
        verify()
