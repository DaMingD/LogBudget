# LogBudget

[![CI](https://github.com/DaMingD/LogBudget/actions/workflows/ci.yml/badge.svg)](https://github.com/DaMingD/LogBudget/actions/workflows/ci.yml)

Catch logging regressions in CI. Compare two runs of the same workload to see whether logs grew, which JSON fields contributed, and whether important events disappeared.

**Prototype · Python 3.9+ · Standard library only.** The CLI reads local files offline. Each physical line counts as one event.

## Try it

```sh
git clone https://github.com/DaMingD/LogBudget.git
cd LogBudget
printf '%s\n' '{"event":"checkout"}' > before.jsonl
printf '%s\n' '{"event":"checkout","payload":"example"}' > after.jsonl
python3 logbudget.py before.jsonl after.jsonl --jsonl
```

This example intentionally exits with code 1. The event count stayed constant, but the extra field nearly doubled the log size.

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

Add this step after your tests produce two log files on the same runner. The action compares those files locally and writes a job summary. It needs Bash and Python 3.9+ (tested on `ubuntu-latest`). No write permissions or API token are required.

```yaml
- name: Check log budget
  id: logbudget
  uses: DaMingD/LogBudget@a6566a06fef6b35d6f7a7878cd18538fa4580d7c
  with:
    baseline: logs/baseline.log
    candidate: logs/candidate.log
    growth: '20'
    fail-on-regression: 'false'
```

This example starts in report-only mode. Remove `fail-on-regression: 'false'` to block regressions. Missing files, malformed input and invalid options always fail the step. Generate both files with comparable workloads or download them from your own artifacts before this step.

| Input | Default | Meaning |
| --- | --- | --- |
| `baseline`, `candidate` | Required | Log paths relative to the workspace or absolute paths |
| `baseline-units`, `candidate-units` | `1` each | Number of requests or other workload units in each run |
| `growth` | `20` | Allowed percentage increase in lines and bytes per unit |
| `byte-tolerance` | `0` | Absolute allowance in bytes per unit |
| `max-line-bytes` | Unset | Maximum candidate line size |
| `require` | Unset | One literal signal per line, each checked independently |
| `jsonl` | `false` | Validate JSON objects and report growing fields |
| `allow-empty` | `false` | Allow an empty candidate, subject to signal checks |
| `fail-on-regression` | `true` | Fail the step on budget violations |

Use `${{ steps.logbudget.outputs.status }}` to branch on `pass`, `fail` or `error`. The `exit-code` output keeps the original comparison code even in report-only mode. The `report` output contains compact JSON for completed comparisons. Field names and required signal text can appear in the summary, so keep secrets out of both.

See the [CI workflow](.github/workflows/ci.yml) for runnable examples. Manual runs also check the two expected failure paths.

## CLI options

Capture logs from a baseline and a candidate using comparable inputs and the same logging settings. Supply workload counts separately if the runs differ in size.

```sh
python3 logbudget.py baseline.log candidate.log \
  --units 1000 1200 --growth 20 --max-line-bytes 8192 \
  --require payment_failed --json
```

Here one unit is a request. By default each file represents one run.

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

## Reproduce the validation

The optional replay suite requires uv, Node.js, curl and network access. It downloads and runs selected upstream code at pinned commits in a temporary directory. Review [the runner](validation/verify.py) before running it.

```sh
uv run validation/verify.py
```

The suite compares functions before and after logging changes in [Longhorn](https://github.com/longhorn/longhorn-tests/pull/3864), [openSUSE](https://github.com/openSUSE/qem-bot/pull/658) and [edX](https://github.com/edx/frontend-logging/pull/50). It also replays [Unsloth Studio](https://github.com/unslothai/unsloth/pull/9665) middleware with injected faults. These are controlled workloads with simulated inputs. Individual checks print `fail` for expected regressions. The runner exits successfully when all expected outcomes match.

## License

LogBudget is available under the [MIT License](LICENSE). Third-party code downloaded by the optional validation suite remains subject to its respective licenses.
