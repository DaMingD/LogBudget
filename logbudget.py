"""Compare log files for equivalent workloads. Python 3.9+, standard library only."""

import argparse
import hashlib
import heapq
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

TIMESTAMP = r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"
TEXT_LEVEL = re.compile(
    r"^\s*"
    r"(?:\[([a-zA-Z]+)\]|([a-zA-Z]+)(?=[:\s]|$))"
)
TIME_PREFIX = re.compile(rf"^\s*(?:{TIMESTAMP}|\[{TIMESTAMP}\])\s+")
TIME_FIELDS = {"timestamp", "@timestamp", "time", "ts"}


KLOG_HEADER = re.compile(
    r"^(?:(?:[A-Za-z]{3}\s+\d{1,2} \d\d:\d\d:\d\d|"
    rf"{TIMESTAMP})\s+\S+\s+[^\s:]+:\s+)?"
    r"(?P<level>[IWEF])\d{4}\s+\d\d:\d\d:\d\d(?:\.\d+)?\s+"
    r"(?:\d+\s+)?(?P<source>[^\s\]]+:\d+)\]\s+(?P<body>.+)$"
)
KLOG_LEVELS = {"I": "INFO", "W": "WARNING", "E": "ERROR", "F": "FATAL"}


def parse_klog(text):
    match = KLOG_HEADER.fullmatch(text.rstrip("\r\n"))
    if not match:
        raise ValueError("expected a single klog record")
    message = match["body"]
    if message.startswith('"'):
        try:
            message, end = json.JSONDecoder().raw_decode(message)
        except ValueError:
            raise ValueError("invalid quoted klog message") from None
        tail = match["body"][end:]
        if tail.strip() and not re.match(r"\s+[\w./-]+=", tail):
            raise ValueError("unexpected text after klog message")
    if not message.strip():
        raise ValueError("empty klog message")
    return {
        "level": KLOG_LEVELS[match["level"]],
        "source": match["source"],
        "msg": message,
    }


def fingerprint(text, obj, keys, ignored):
    if obj is None:
        value = TIME_PREFIX.sub("", text.rstrip("\r\n"))
    else:
        if keys:
            payload = {k: obj.get(k) for k in keys}
            if any(not isinstance(v, str) or not v.strip() for v in payload.values()):
                raise ValueError("duplicate key must contain a nonempty string")
        else:
            payload = {
                k: v
                for k, v in obj.items()
                if k not in TIME_FIELDS and k not in ignored
            }
            if ignored and not payload:
                raise ValueError("no fields left for duplicate detection")
        value = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).digest()


class Repetitions:
    def __init__(self, keys, ignored, klog):
        self.keys = keys
        self.ignored = ignored
        self.klog = klog
        self.counts = Counter()
        self.first = {}

    def add(self, text, obj, line):
        digest = fingerprint(text, obj, self.keys, self.ignored)
        self.first.setdefault(digest, line)
        self.counts[digest] += 1

    def stats(self):
        return {
            "total": sum(self.counts.values()) - len(self.counts),
            "max": max(self.counts.values(), default=1) - 1,
        }

    def top(self, baseline):
        ranked = heapq.nlargest(5, self.counts, key=self.counts.get)
        return [
            {
                "first_line": self.first[digest],
                "baseline": baseline.counts[digest],
                "candidate": self.counts[digest],
            }
            for digest in ranked
            if self.counts[digest] > 1
        ]


def severity(text, obj):
    if obj is None:
        match = TEXT_LEVEL.match(TIME_PREFIX.sub("", text))
        value = (match[1] or match[2]) if match else None
    else:
        value = obj.get("level", obj.get("severity"))
    if isinstance(value, str):
        level = value.strip().upper()
        if level in ("ERROR", "CRITICAL", "FATAL"):
            return "errors"
        if level in ("WARN", "WARNING"):
            return "warnings"
        if level in ("TRACE", "DEBUG", "INFO", "NOTICE"):
            return "other"
    raise ValueError("missing or unsupported log level")


def scan(path, required, structured, limits=None, repetitions=None):
    levels = {"errors": 0, "warnings": 0, "other": 0}
    counts = Counter()
    fields = Counter()
    total = lines = largest = 0
    with path.open("rb") as stream:
        for raw in stream:
            total += len(raw)
            lines += 1
            largest = max(largest, len(raw))
            if required or structured or limits or repetitions:
                obj = None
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
                try:
                    if repetitions and repetitions.klog:
                        obj = parse_klog(text)
                    if limits:
                        levels[severity(text, obj)] += 1
                    if repetitions:
                        repetitions.add(text, obj, lines)
                except ValueError as exc:
                    raise ValueError(f"{path}:{lines}: {exc}") from exc
    return {
        **({"duplicates": repetitions.stats()} if repetitions else {}),
        **({"levels": levels} if limits else {}),
        "bytes": total,
        "lines": lines,
        "peak": largest,
        "signals": dict(counts),
        "fields": fields,
    }


def compare(
    a,
    b,
    units,
    growth,
    required,
    peak,
    tolerance,
    allow_empty,
    limits=None,
    duplicate_limit=None,
):
    left, right = units
    issues = []
    if duplicate_limit is not None and b["duplicates"]["max"] > duplicate_limit:
        issues.append("max_duplicate_count")
    for name, limit in (limits or {}).items():
        if b["levels"][name] > limit:
            issues.append("max_" + name)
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
        **({"level_limits": limits} if limits else {}),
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
    p.add_argument(
        "--max-errors",
        type=int,
        help="Maximum candidate ERROR, CRITICAL and FATAL events combined",
    )
    p.add_argument(
        "--max-warnings",
        type=int,
        help="Maximum candidate WARN and WARNING events combined",
    )
    p.add_argument(
        "--max-duplicate-count",
        type=int,
        help="Allowed repetitions per candidate event after its first occurrence",
    )
    p.add_argument(
        "--duplicate-key",
        action="append",
        default=[],
        help="Group JSON events by selected top-level string fields. Repeatable.",
    )
    p.add_argument(
        "--ignore-field",
        action="append",
        default=[],
        help="Ignore a top-level JSON field for duplicate matching only. Repeatable.",
    )
    p.add_argument(
        "--normalize",
        choices=["klog"],
        help="Group klog text by severity, source location and message",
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
    keys, ignored = set(args.duplicate_key), set(args.ignore_field)
    tracking = args.max_duplicate_count is not None
    if args.normalize and (args.jsonl or not tracking):
        p.error("--normalize klog requires --max-duplicate-count and text input")
    if keys or ignored:
        if not args.jsonl or not tracking:
            p.error(
                "--duplicate-key and --ignore-field require --jsonl and --max-duplicate-count"
            )
        if keys and ignored:
            p.error("choose either --duplicate-key or --ignore-field")
        if any(not field.strip() for field in keys | ignored):
            p.error("expected nonempty field names")
    limits = {
        name: value
        for name, value in (
            ("errors", args.max_errors),
            ("warnings", args.max_warnings),
        )
        if value is not None
    }
    if (
        any(value < 0 for value in limits.values())
        or (args.max_duplicate_count is not None and args.max_duplicate_count < 0)
        or min(args.units) <= 0
        or args.byte_tolerance < 0
        or not math.isfinite(args.growth)
        or args.growth < 0
        or (args.max_line_bytes is not None and args.max_line_bytes <= 0)
        or "" in args.require
    ):
        p.error("invalid workload, threshold or signal")
    required = sorted(set(args.require))
    try:
        before = (
            Repetitions(keys, ignored, args.normalize == "klog") if tracking else None
        )
        after = (
            Repetitions(keys, ignored, args.normalize == "klog") if tracking else None
        )
        a = scan(args.baseline, required, args.jsonl, limits, before)
        b = scan(args.candidate, required, args.jsonl, limits, after)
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
            limits,
            args.max_duplicate_count,
        )
        if tracking:
            if args.normalize or ignored or len(keys) > 1:
                result["normalization"] = (
                    "klog"
                    if args.normalize
                    else ("ignore_fields" if ignored else "selected_fields")
                )
            result["duplicate_limit"] = args.max_duplicate_count
            result["top_duplicates"] = after.top(before)
    except (ValueError, OSError, OverflowError) as exc:
        p.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["status"].upper(), *result["issues"])
        if "normalization" in result:
            print("Duplicate grouping:", result["normalization"])
        for k in ("lines", "bytes", "peak"):
            print(f"{k:12} {a[k]:>12,} -> {b[k]:>12,}")
        print(
            "Bytes/unit: {:.2f} -> {:.2f}".format(
                a["bytes"] / args.units[0], b["bytes"] / args.units[1]
            )
        )
        for name, limit in limits.items():
            print(
                f"{name:12} {a['levels'][name]:>12,} -> {b['levels'][name]:>12,} (max {limit})"
            )
        if tracking:
            print(
                f"Max repeats: {a['duplicates']['max']} -> {b['duplicates']['max']} (limit {args.max_duplicate_count})"
            )
            for row in result["top_duplicates"]:
                print(
                    f"Candidate line {row['first_line']}: {row['baseline']} -> {row['candidate']} occurrences"
                )
        for k, v in result["added_value_bytes_per_unit"].items():
            print(f"{k!r}: +{v:g} value bytes/unit")
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
