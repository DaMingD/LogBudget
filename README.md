# LogBudget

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

## Use in CI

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
