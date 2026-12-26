"""Compare log files for equivalent workloads. Python 3.9+, standard library only."""

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path


def scan(path, required, structured):
    counts = Counter()
    fields = Counter()
    total = lines = largest = 0
    with path.open("rb") as stream:
        for raw in stream:
            total += len(raw)
            lines += 1
            largest = max(largest, len(raw))
            if required or structured:
                text = raw.decode("utf-8")
                counts.update(key for key in required if key in text)
                if structured:
                    obj = json.loads(text)
                    if not isinstance(obj, dict):
                        raise ValueError(f"{path}:{lines}: expected JSON object")
                    for key, value in obj.items():
                        fields[key] += len(
                            json.dumps(
                                value, ensure_ascii=False, separators=(",", ":")
                            ).encode()
                        )
    return {
        "bytes": total,
        "lines": lines,
        "peak": largest,
        "signals": dict(counts),
        "fields": fields,
    }


def compare(a, b, units, growth, required, peak, tolerance, allow_empty):
    left, right = units
    issues = []
    for key in ("bytes", "lines"):
        if (
            key == "bytes"
            and b[key] * left - a[key] * right <= tolerance * left * right
        ):
            continue
        if b[key] * left > a[key] * right * (1 + growth / 100):
            issues.append(key + "_per_unit")
    if peak is not None and b["peak"] > peak:
        issues.append("max_line_bytes")
    if a["lines"] and not b["lines"] and not allow_empty:
        issues.append("empty_candidate")
    for key in required:
        n = a["signals"].get(key, 0)
        if not n:
            raise ValueError(f"required signal absent from baseline: {key!r}")
        if b["signals"].get(key, 0) * left < n * right:
            issues.append("signal_drop:" + key)
    delta = {
        k: round(v / right - a["fields"][k] / left, 3) for k, v in b["fields"].items()
    }
    return {
        "status": "fail" if issues else "pass",
        "issues": issues,
        "units": units,
        "baseline": {k: v for k, v in a.items() if k != "fields"},
        "candidate": {k: v for k, v in b.items() if k != "fields"},
        "added_value_bytes_per_unit": dict(
            sorted(((k, v) for k, v in delta.items() if v > 0), key=lambda p: -p[1])[:5]
        ),
    }


def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        epilog="Exit 0 pass, 1 regression, 2 invalid input. One physical line per event.",
    )
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument(
        "--units",
        nargs=2,
        type=int,
        default=[1, 1],
        metavar=("BEFORE", "AFTER"),
        help="Workload counts, e.g. requests. Default: equal runs.",
    )
    p.add_argument(
        "--growth",
        type=float,
        default=20,
        help="Allowed percent increase in bytes or lines per unit (default 20)",
    )
    p.add_argument(
        "--require",
        action="append",
        default=[],
        help="Literal substring whose matching lines per unit must not drop. Repeatable.",
    )
    p.add_argument("--max-line-bytes", type=int, help="Includes line terminator")
    p.add_argument(
        "--jsonl",
        action="store_true",
        help="Validate JSON objects and attribute growth to top-level values",
    )
    p.add_argument("--json", action="store_true")
    p.add_argument(
        "--byte-tolerance",
        type=int,
        default=0,
        help="Ignore byte increases up to this many bytes per workload unit",
    )
    p.add_argument(
        "--allow-empty",
        action="store_true",
        help="Allow intentional silence in candidate only; required signals still checked",
    )
    args = p.parse_args()
    if (
        min(args.units) <= 0
        or args.byte_tolerance < 0
        or not math.isfinite(args.growth)
        or args.growth < 0
        or (args.max_line_bytes is not None and args.max_line_bytes <= 0)
        or "" in args.require
    ):
        p.error("invalid workload, threshold or signal")
    required = sorted(set(args.require))
    try:
        a, b = [
            scan(path, required, args.jsonl) for path in (args.baseline, args.candidate)
        ]
        if not a["lines"] and not b["lines"]:
            raise ValueError("both logs empty: no evidence")
        result = compare(
            a,
            b,
            args.units,
            args.growth,
            required,
            args.max_line_bytes,
            args.byte_tolerance,
            args.allow_empty,
        )
    except (ValueError, OSError, OverflowError) as exc:
        p.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["status"].upper(), *result["issues"])
        for k in ("lines", "bytes", "peak"):
            print(f"{k:12} {a[k]:>12,} -> {b[k]:>12,}")
        print(
            "Bytes/unit: {:.2f} -> {:.2f}".format(
                a["bytes"] / args.units[0], b["bytes"] / args.units[1]
            )
        )
        for k, v in result["added_value_bytes_per_unit"].items():
            print(f"{k!r}: +{v:g} value bytes/unit")
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
