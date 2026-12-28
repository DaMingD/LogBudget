# Argo CD notifications: eight repeated checks, two ways to cut the noise

[Argo CD issue #28089](https://github.com/argoproj/argo-cd/issues/28089) shows a notification controller evaluating eight conditions for a single application. One processing cycle produces ten INFO records. Eight repeat the same trigger result. Here, `FAILED` means the condition evaluated to false. The logger still emits it at INFO.

We replayed that pattern with two proposed changes. **Both reduced INFO output by 85.6%** and kept the start and completion messages. Both made the eight condition results available at DEBUG.

| Implementation | INFO lines | INFO bytes | Repeats after the first | Lines with DEBUG enabled |
| --- | ---: | ---: | ---: | ---: |
| [Original emitter](https://github.com/argoproj/notifications-engine/blob/adb8572f32ba5a8f411afb87bfeb6c5fb4d1258b/pkg/controller/controller.go#L414-L429) | 10 | 1,542 | 7 | 10 |
| [Argo CD #31495](https://github.com/argoproj/argo-cd/pull/31495) · filter in the formatter | 2 | 222 | 0 | 10 |
| [Notifications Engine #489](https://github.com/argoproj/notifications-engine/pull/489) · emit at DEBUG | 2 | 222 | 0 | 10 |

The table measures one controlled cycle with a fixed timestamp offset and JSON formatting. The issue supplied the scenario. The harness generated fresh records, so their byte counts differ from the pasted logs. These numbers describe this fixture only. Both PRs were open at the time of testing. This independent replay makes no claim about changes shipped by Argo CD or upstream adoption of LogBudget.

## Reproduce the comparison

From a LogBudget checkout containing this directory, use Python 3.9+, Go 1.23+, curl and internet access. No cluster or credentials are required.

```sh
python3 validation/argocd/verify.py
```

The [runner](verify.py) downloads three Go files from pinned commits, verifies their SHA-256 checksums, then compiles and runs selected functions in a temporary directory. Go downloads dependencies using the included module checksums. The runner removes the temporary files at exit.

The last four comparisons should read as follows. The two failures deliberately simulate the old behavior returning. The runner exits successfully only if both regressions are caught and the other checks pass.

```text
baseline-info -> formatter-info: pass, 0 repeats
formatter-info -> baseline-info: fail, 7 repeats
baseline-info -> engine-info: pass, 0 repeats
engine-info -> baseline-info: fail, 7 repeats
```

## What the budgets catch

For your own pair of single-cycle JSONL files, run this command with LogBudget v0.2.0 or later.

```sh
python3 logbudget.py before.jsonl after.jsonl --jsonl \
  --duplicate-key msg --max-duplicate-count 0 \
  --require 'Start processing' --require 'Processing completed'
```

Grouping by `msg` ignores the timestamp and resource. The first occurrence is allowed. The next seven breach the duplicate limit. The reverse replay also exceeds the default 20% growth limit for both bytes and lines. Requiring the two boundary messages prevents silent output from passing as an improvement.

Use this zero-repeat limit for **one application and one cycle**. In a larger capture, different applications may legitimately emit identical messages. Split runs by resource or choose a budget appropriate for the workload.

## Why the two approaches differ

The [formatter](https://github.com/argoproj/argo-cd/blob/9faa15ee6a76bd05d8dbd0cd944833386192cce7/util/cli/cli.go#L236-L275) matches the shape of an INFO message with a resource field. The [engine change](https://github.com/argoproj/notifications-engine/blob/7e20d508a2e16c3831ed97a8c9be233e753c279c/pkg/controller/controller.go#L414-L429) changes the logging call itself.

In a separate synthetic control, the harness sends a matching INFO message directly from outside the trigger function. The formatter suppresses it at INFO. The engine change leaves it visible. This illustrates a difference in scope. We did not observe a production collision. Both approaches preserve the test warning and error, and the harness also checks a successful trigger at DEBUG.

## Scope and source

The [Go harness](replay.go.in) supplies a minimal result type, eight false conditions and two boundary records. It exercises the upstream trigger functions and formatter with Logrus v1.10.2 from the [Argo CD dependency set](https://github.com/argoproj/argo-cd/blob/9faa15ee6a76bd05d8dbd0cd944833386192cce7/go.mod). It does not run the controller, scheduling, delivery or a Kubernetes cluster. Downloaded code remains subject to its upstream licenses.
