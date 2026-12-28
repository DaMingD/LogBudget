# LogBudget

**Catch logging regressions before you merge.** Run the same workload on both sides of a pull request. See which JSON fields grew, flag oversized lines, and check that critical events still appear.

[![CI](https://github.com/DaMingD/LogBudget/actions/workflows/ci.yml/badge.svg)](https://github.com/DaMingD/LogBudget/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/DaMingD/LogBudget?color=2563eb)](https://github.com/DaMingD/LogBudget/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-16806a)](https://github.com/DaMingD/LogBudget/blob/main/LICENSE)

[Set up GitHub Actions](#github-actions) · [Try the CLI](#try-it) · [View a real PR report](https://github.com/DaMingD/LogBudget/pull/2#issuecomment-8096982483)

![LogBudget example showing one line in each run, growing from 21 to 41 bytes against a 20% limit](https://raw.githubusercontent.com/DaMingD/LogBudget/main/assets/budget-example.svg)

One extra field nearly doubled the size of this checkout event. A line-count check would have missed it. Reproduce the result below, or start in [report-only mode](#compare-existing-files) to see changes without blocking merges.

## Try it

The CLI uses Python 3.9+ and the standard library. It reads files locally and counts each physical line as one event.

```sh
git clone https://github.com/DaMingD/LogBudget.git
cd LogBudget
printf '%s\n' '{"event":"checkout"}' > before.jsonl
printf '%s\n' '{"event":"checkout","payload":"example"}' > after.jsonl
python3 logbudget.py before.jsonl after.jsonl --jsonl
```

The example exceeds the default 20% budget and exits with code 1.

```text
FAIL bytes_per_unit
lines                   1 ->            1
bytes                  21 ->           41
peak                   21 ->           41
Bytes/unit: 21.00 -> 41.00
'payload': +9 value bytes/unit
```

The file grew by 20 bytes. The value alone accounts for 9 bytes, including quotes. Field estimates use compact JSON and exclude keys and separators.

## GitHub Actions

### Capture a workload on both sides of a pull request

Save this as `.github/workflows/logbudget.yml`. Replace `python3 tests/workload.py` with a deterministic command that works on **both** commits. The action captures combined stdout and stderr, compares the runs and publishes a job summary. No log files or artifact storage are required.

```yaml
name: Log budget
on: pull_request
permissions:
  contents: read
jobs:
  compare:
    outputs:
      report: ${{ steps.budget.outputs.report }}
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
          persist-credentials: false
      - id: budget
        uses: DaMingD/LogBudget@73286127769f58586d47fe85cdcc28b81bb981ed
        with:
          command: python3 tests/workload.py
          growth: '20'
```

The action runs the baseline first and the candidate second. Each starts in a fresh detached Git worktree at the repository root. The summary and `report.commits` identify both revisions.

| Event | Baseline | Candidate |
| --- | --- | --- |
| `pull_request` | PR base SHA | PR head SHA, excluding the temporary merge commit |
| `push` | Previous tip (`before`) | Pushed SHA |
| Other, including manual runs | Candidate's first parent | Checked-out HEAD |

- Set `baseline-ref` or `candidate-ref` to override a revision. Both must be distinct and available locally. On a new branch or after a force push, the previous tip may be unavailable. Supply a known baseline in that case.
- Use `setup` for preparation such as `npm ci`. Setup runs in each worktree in a separate Bash process. Its output is discarded. Installed files persist within that worktree, shell exports do not.
- Each setup and workload has a `timeout-seconds` limit (default 300). Nonzero exits, timeouts and unavailable commits fail the step even in report-only mode. Raw logs are temporary. Reproduce failures locally to see command output.
- Use `jsonl: 'true'` only when every captured line is a JSON object. For applications that write to a file, use a command that prints only that file after the test succeeds.
- Use an ephemeral Linux runner with Git, Bash and Python 3.9+. Worktrees share the runner, caches and network. Treat PR code as untrusted. Avoid secrets and privileged tokens, keep the command fixed, and never interpolate PR titles or branch names into shell code. Capture rejects `pull_request_target`.

### Post an updatable PR report

[![Summary of PR 2 showing 213 bytes and one required signal on both commits](https://raw.githubusercontent.com/DaMingD/LogBudget/main/assets/pr-report.svg)](https://github.com/DaMingD/LogBudget/pull/2#issuecomment-8096982483)

This condensed view uses the results from LogBudget’s own PR #2. The bot updates its existing Markdown comment when you push another commit.

[See a live report](https://github.com/DaMingD/LogBudget/pull/2#issuecomment-8096982483). The comparison always writes an Actions summary. To also show it in the PR conversation, append this second job under `jobs`, alongside `compare` above.

```yaml
  report:
    needs: compare
    if: >-
      always() && !cancelled() && github.event_name == 'pull_request' &&
      github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    timeout-minutes: 3
    permissions:
      contents: read
      pull-requests: write
    concurrency:
      group: logbudget-report-${{ github.event.pull_request.number }}
    steps:
      - uses: DaMingD/LogBudget/comment@73286127769f58586d47fe85cdcc28b81bb981ed
        with:
          report: ${{ needs.compare.outputs.report }}
```

Only the publishing job gets write access. It runs without checkout and updates one GitHub Actions bot comment per PR. For multiple workloads, give each publisher a distinct `key` such as `api` or `worker` and include it in the concurrency group. Fork PRs keep the read-only summary. If posting is denied, the publisher warns and the comparison keeps its original outcome.

The table compares raw totals, per-unit rates, peak line length and average line size. A zero baseline followed by a positive value appears as **New**. When a budget fails, the report suggests checks based on the failing metrics. With `jsonl`, up to five growing fields are shown. With `require`, up to 20 signal counts are shown, drops first. Field names and signal literals are visible to repository readers. Keep them free of sensitive data.

### Compare existing files

Add this step after your tests produce two log files on the same runner. The action compares those files locally and writes a job summary. It needs Bash and Python 3.9+ (tested on `ubuntu-latest`). No write permissions or API token are required.

```yaml
- name: Check log budget
  id: logbudget
  uses: DaMingD/LogBudget@73286127769f58586d47fe85cdcc28b81bb981ed
  with:
    baseline: logs/baseline.log
    candidate: logs/candidate.log
    growth: '20'
    fail-on-regression: 'false'
```

This example starts in report-only mode. Remove `fail-on-regression: 'false'` to block regressions. Missing files, malformed input and invalid options always fail the step. Generate both files with comparable workloads or download them from your own artifacts before this step.

| Input | Default | Meaning |
| --- | --- | --- |
| `baseline`, `candidate` | Required without `command` | Log paths relative to the workspace or absolute paths |
| `baseline-units`, `candidate-units` | `1` each | Number of requests or other workload units in each run |
| `growth` | `20` | Allowed percentage increase in lines and bytes per unit |
| `byte-tolerance` | `0` | Absolute allowance in bytes per unit |
| `max-line-bytes` | Unset | Maximum candidate line size |
| `require` | Unset | One literal signal per line, each checked independently |
| `jsonl` | `false` | Validate JSON objects and report growing fields |
| `allow-empty` | `false` | Allow an empty candidate, subject to signal checks |
| `fail-on-regression` | `true` | Fail the step on budget violations |

Use `${{ steps.logbudget.outputs.status }}` to branch on `pass`, `fail` or `error`. The `exit-code` output keeps the original comparison code even in report-only mode. The `report` output contains compact JSON for completed comparisons. Field names and required signal text can appear in the summary, so keep secrets out of both.

See the [CI workflow](https://github.com/DaMingD/LogBudget/blob/main/.github/workflows/ci.yml) for runnable examples. Manual runs also check the two expected failure paths.

## CLI options

Capture logs from a baseline and a candidate using comparable inputs and the same logging settings. Supply workload counts separately if the runs differ in size.

```sh
python3 logbudget.py baseline.log candidate.log \
  --units 1000 1200 --growth 20 --max-line-bytes 8192 \
  --require payment_failed --json
```

Here one unit is a request. A run with twice the requests and twice the log volume has the same bytes per request. By default each file represents one run.

| Option | Behavior |
| --- | --- |
| `--growth N` | Fail when bytes or lines per unit increase by more than N percent. Default 20. |
| `--byte-tolerance N` | Ignore byte increases up to N bytes per unit. Line checks still apply. |
| `--require TEXT` | Check that the rate of lines containing this literal text does not fall. Repeat for multiple signals. The baseline must contain each signal. |
| `--max-line-bytes N` | Cap the largest candidate line, including its line ending. |
| `--allow-empty` | Permit intentional silence in the candidate. Required signals still apply. |
| `--jsonl` | Read UTF-8 JSON objects and rank the top five increases in top-level value size. |
| `--json` | Print a machine-readable comparison. |

Exit codes are **0** for pass, **1** for regression, and **2** for invalid input, including two empty files. Choose thresholds for your workload. A small change can look large in percentage terms. LogBudget measures captured output and does not estimate a cloud bill.

## Case study

[Comparing two LiteLLM proxy releases](validation/litellm/README.md) · In a controlled run, rejected requests produced 42% more log bytes than successful requests despite emitting fewer lines. Replay the comparison and a duplicate-log control without a provider key.

## Reproduce the validation

The optional replay suite requires uv, Node.js, curl and network access. It downloads and runs selected upstream code at pinned commits in a temporary directory. Review [the runner](https://github.com/DaMingD/LogBudget/blob/main/validation/verify.py) before running it.

```sh
uv run validation/verify.py
```

The suite compares functions before and after logging changes in [Longhorn](https://github.com/longhorn/longhorn-tests/pull/3864), [openSUSE](https://github.com/openSUSE/qem-bot/pull/658) and [edX](https://github.com/edx/frontend-logging/pull/50). It also replays [Unsloth Studio](https://github.com/unslothai/unsloth/pull/9665) middleware with injected faults. These are controlled workloads with simulated inputs. Individual checks print `fail` for expected regressions. The runner exits successfully when all expected outcomes match.

## License

LogBudget is available under the [MIT License](https://github.com/DaMingD/LogBudget/blob/main/LICENSE). Third-party code downloaded by the optional validation suite remains subject to its respective licenses.
