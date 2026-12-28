# Kubernetes: seven kubelet errors, two recurring messages

[Kubernetes issue #135996](https://github.com/kubernetes/kubernetes/issues/135996) contains seven kubelet records from different Pods. Plain text matching found no repeats. Grouping the **same seven records** by severity, source location and message found five.

| Message group | Source | Occurrences | Repeats |
| --- | --- | ---: | ---: |
| Startup probe already exists for container | `prober_manager.go:197` | 4 | 3 |
| Readiness probe already exists for container | `prober_manager.go:209` | 3 | 2 |

The first occurrence of each message is free. The busiest group has three repeats, so a per-event limit of two fails and a limit of three passes. All seven records still count as errors. The original sample occupies 1,451 bytes with LF line endings in both modes.

## Run it

From a checkout of LogBudget v0.3.0 or later, use Python 3.9+ with the standard library. No cluster, credentials or Go installation are needed.

```sh
# Offline fixture with synthetic Pod names, also run by CI
python3 validation/kubernetes/verify.py

# Original public records from the GitHub issue
python3 validation/kubernetes/verify.py --upstream
```

The [runner](verify.py) checks a SHA-256 digest of the extracted upstream records before using them. If the issue changes or the GitHub API is unavailable, the offline fixture still works. Its byte count differs from the original. Both runs should print these four results.

```text
text limit=0 pass groups=[] repeats=0
klog limit=0 fail groups=[4, 3] repeats=5
klog limit=2 fail groups=[4, 3] repeats=5
klog limit=3 pass groups=[4, 3] repeats=5
```

The runner exits successfully only when all four outcomes match. It passes one file as both baseline and candidate to isolate absolute repeat limits. This experiment measures grouping on a historical sample. It does not test a live cluster, compare Kubernetes releases or imply upstream adoption. The original kubelet logging bug was addressed in [Kubernetes PR #136028](https://github.com/kubernetes/kubernetes/pull/136028).

## Apply it to your logs

```sh
python3 logbudget.py before.log after.log --normalize klog --max-duplicate-count 2
```

Use comparable workloads at the same verbosity. The example threshold applies to the whole candidate run. For a checked-out copy of the Action, start in report-only mode.

```yaml
- uses: ./
  with:
    baseline: before.log
    candidate: after.log
    normalize: klog
    max-duplicate-count: '2'
    fail-on-regression: 'false'
```

For quoted klog messages, the matcher discards the journal prefix, timestamp, PID and trailing structured context, including Pod, container and any error details in those fields. It retains severity, source file, line number and message. A source line change therefore changes the group. Split the input by Pod first if you need per-Pod budgets. See [normalization options](../../README.md#normalize-dynamic-fields) for JSON logs and format limits.
