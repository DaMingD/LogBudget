"""Run the same trusted workload in two disposable Git worktrees."""

import os
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path


def revisions(env):
    event = env.get("GITHUB_EVENT_NAME", "")
    if event == "pull_request_target":
        raise ValueError("Use pull_request instead of pull_request_target for capture")
    base, head = env.get("LB_BASE"), env.get("LB_HEAD")
    if event == "pull_request":
        base = base or env.get("LB_PR_BASE")
        head = head or env.get("LB_PR_HEAD")
    elif event == "push":
        base = base or env.get("LB_PREVIOUS")
        head = head or env.get("GITHUB_SHA")
    else:
        head = head or "HEAD"
        base = base or head + "^"
    commits = []
    for name, ref in (("baseline", base), ("candidate", head)):
        if not ref or not ref.strip("0"):
            raise ValueError(f"No {name} revision. Supply {name}-ref explicitly")
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            raise ValueError(
                f"Cannot resolve {name} revision. Check {name}-ref and use fetch-depth: 0"
            )
        commits.append(result.stdout.strip())
    if commits[0] == commits[1]:
        raise ValueError("Baseline and candidate resolve to the same commit")
    return commits


def run(script, cwd, env, output, timeout, stage):
    proc = subprocess.Popen(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=output,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        result = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError(f"{stage} timed out after {timeout}s") from None
    finally:
        # Stop background writers before measuring or removing their files.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
    if result:
        raise ValueError(
            f"{stage} exited with code {result}. Run the same command locally to inspect its output"
        )


def collect(root, role, sha, timeout):
    tree = root / role
    log = root / (role + ".log")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("LB_")
        and k
        not in {
            "GITHUB_OUTPUT",
            "GITHUB_ENV",
            "GITHUB_PATH",
            "GITHUB_STATE",
            "GITHUB_STEP_SUMMARY",
            "GITHUB_TOKEN",
            "GH_TOKEN",
            "BASH_ENV",
        }
    }
    env.update(GITHUB_WORKSPACE=str(tree), GITHUB_SHA=sha)
    print(f"Capturing {role} at {sha[:12]}", flush=True)
    added = subprocess.run(
        ["git", "worktree", "add", "--detach", "--quiet", str(tree), sha],
        capture_output=True,
        check=False,
    )
    if added.returncode:
        raise ValueError(f"Could not create {role} worktree")
    try:
        if os.environ.get("LB_SETUP", "").strip():
            run(
                os.environ["LB_SETUP"],
                tree,
                env,
                subprocess.DEVNULL,
                timeout,
                role + " setup",
            )
        with log.open("wb") as out:
            run(os.environ["LB_COMMAND"], tree, env, out, timeout, role + " command")
    finally:
        removed = subprocess.run(
            ["git", "worktree", "remove", "--force", str(tree)],
            capture_output=True,
            check=False,
        )
        if removed.returncode:
            raise ValueError(f"Could not remove {role} worktree")
    return str(log)


@contextmanager
def sources():
    env = os.environ
    paths = [env.get("LB_BASELINE", ""), env.get("LB_CANDIDATE", "")]
    if not env.get("LB_COMMAND", "").strip():
        if any(env.get(k) for k in ("LB_BASE", "LB_HEAD", "LB_SETUP")):
            raise ValueError("Set command to use capture options")
        yield paths, None
        return
    if any(paths):
        raise ValueError("Choose command or baseline/candidate files, not both")
    if os.name != "posix":
        raise ValueError("Command capture requires a POSIX runner with Bash")
    timeout = int(env.get("LB_TIMEOUT", "300"))
    if timeout <= 0:
        raise ValueError("timeout-seconds must be positive")
    commits = revisions(env)
    with tempfile.TemporaryDirectory(prefix="logbudget-") as tmp:
        logs = [
            collect(Path(tmp), role, sha, timeout)
            for role, sha in zip(("baseline", "candidate"), commits)
        ]
        yield logs, commits
