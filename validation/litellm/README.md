# Does a LiteLLM proxy upgrade change log volume?

We ran 100 requests per scenario against [LiteLLM 1.115.0](https://pypi.org/project/litellm/1.115.0/) and [1.115.1](https://pypi.org/project/litellm/1.115.1/), then repeated the newer version. LogBudget found **no volume regression** in these runs. A separate test doubled the captured records and triggered both the line and byte budgets in every scenario.

## Observed results

Each cell shows the captured bytes for 100 requests at INFO level. The last column is a synthetic control made from the repeat run.

| Request | 1.115.0 | 1.115.1 | Repeat | Duplicated logs |
|---|---:|---:|---:|---:|
| Chat completion | 57,500 | 57,500 | 57,500 | 115,000 |
| Unknown model (HTTP 400) | 81,600 | 81,600 | 81,600 | 163,200 |
| Streaming completion | 57,500 | 57,500 | 57,500 | 115,000 |

The rejection path emitted just two lines per request, compared with three for successful requests. Yet it produced **42% more bytes per request** (816 vs 575). One of its two records was an expected ERROR. Keep the three workloads separate so a change in the proportion of rejected requests cannot distort the comparison.

## Reproduce from the LogBudget root

Install Python 3 and [uv](https://docs.astral.sh/uv/). The first run needs network access to download Python 3.12 and the proxy packages. No provider key or listening server is needed.

```sh
python3 validation/litellm/verify.py
```

The runner checks nine comparisons. Six should pass the default 20% per-request growth budget. Three should fail with both `bytes_per_unit` and `lines_per_unit`. The runner exits successfully only when all nine results match. Exact byte counts can vary with platform and dependencies. The two LiteLLM versions are pinned, transitive dependencies are resolved by uv.

## What this measures

- [workload.py](workload.py) sends requests directly to the proxy ASGI application through HTTPX. The [model configuration](models.yaml) returns a fixed mock completion. The client checks the response text, HTTP 400 rejection and reassembled stream with its final marker.
- [verify.py](verify.py) captures stdout and stderr between scenario markers, drops HTTPX client records and compares JSON lines in temporary files. It excludes startup and shutdown. The duplicate control copies the measured output once without sending more requests.
- This setup exercises routing and logging with a mock model. It excludes live provider traffic, a production server lifecycle and external access logs. The results describe this workload only. This independent test does not imply upstream adoption or a defect in either release.
