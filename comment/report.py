"""Render compact Markdown from comparison statistics, never raw log lines."""

import html
import math
import re


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid metric")
    return value


def fmt(value):
    return (
        f"{value:,.3f}".rstrip("0").rstrip(".")
        if isinstance(value, float)
        else f"{value:,}"
    )


def change(a, b):
    if a == b:
        return "0%"
    if not a:
        return "New"
    return f"{(b / a - 1) * 100:+,.1f}%"


def label(text):
    # Keep dynamic names inside inline code, even with Markdown punctuation.
    return (
        html.escape(" ".join(text.split())[:100])
        .replace("|", "&#124;")
        .replace("`", "&#96;")
        .replace("@", "&#64;")
    )


def summary(report):
    a, b = report["baseline"], report["candidate"]
    x, y = map(number, report["units"])
    issues = report["issues"]
    policy = report["budget"]
    result = "FAIL" if issues else "PASS"
    rows = [("Workload units", x, y)]
    for key, name in (
        ("bytes", "Bytes"),
        ("lines", "Lines"),
        ("peak", "Largest line (bytes)"),
    ):
        rows.append((name, number(a[key]), number(b[key])))
    rows.extend(
        [
            ("Bytes / unit", a["bytes"] / x, b["bytes"] / y),
            ("Lines / unit", a["lines"] / x, b["lines"] / y),
        ]
    )
    if a["lines"] and b["lines"]:
        rows.append(("Bytes / line", a["bytes"] / a["lines"], b["bytes"] / b["lines"]))
    if "duplicate_limit" in report:
        cap = fmt(number(report["duplicate_limit"]))
        for key, name in (
            ("total", "Total repeats"),
            ("max", f"Most repeats of one event (max {cap})"),
        ):
            rows.append(
                (name, number(a["duplicates"][key]), number(b["duplicates"][key]))
            )
    mode = "Blocking" if policy["blocking"] else "Report only"
    lines = [
        f"## LogBudget · {result}",
        "",
        f"**{mode}** · Growth limit {fmt(number(policy['growth']))}% per unit",
    ]
    grouping = {
        "klog": "klog severity, source and message",
        "ignore_fields": "JSON excluding configured fields",
        "selected_fields": "selected JSON fields",
    }.get(report.get("normalization"))
    if grouping:
        lines[-1] += f" · Duplicate grouping: {grouping}"
    if policy["tolerance"]:
        lines[-1] += f" · Byte tolerance {fmt(number(policy['tolerance']))} per unit"
    if policy["limit"]:
        lines[-1] += f" · Line cap {fmt(number(policy['limit']))} bytes"
    lines += ["", "| Metric | Baseline | Candidate | Change |", "|---|---:|---:|---:|"]
    for name, left, right in rows:
        lines.append(f"| {name} | {fmt(left)} | {fmt(right)} | {change(left, right)} |")
    tips = []
    if "max_duplicate_count" in issues:
        tips.append(
            "**Repeat limit exceeded.** Check the candidate lines below for retries or duplicate log handlers."
        )
    for name in ("errors", "warnings"):
        if name in report.get("level_limits", {}):
            limit = number(report["level_limits"][name])
            before, after = number(a["levels"][name]), number(b["levels"][name])
            lines.append(
                f"| {name.title()} (max {fmt(limit)}) | {fmt(before)} | {fmt(after)} | {change(before, after)} |"
            )
            if "max_" + name in issues:
                tips.append(
                    f"**{name.title()} exceeded the limit.** Found {fmt(after)} events in the candidate, allowed {fmt(limit)}."
                )
    if "bytes_per_unit" in issues:
        tips.append(
            "**Bytes per unit exceeded the budget.** Compare message sizes and repeated payloads."
        )
    if "lines_per_unit" in issues:
        tips.append(
            "**Lines per unit exceeded the budget.** Check loops, retries and duplicated handlers."
        )
    if "max_line_bytes" in issues:
        tips.append(
            "**Single-line cap exceeded.** Check large serialized objects and log only essential fields."
        )
    if "empty_candidate" in issues:
        tips.append(
            "**No candidate output.** Verify the workload and log capture before allowing silence."
        )
    if any(i.startswith("signal_drop:") for i in issues):
        tips.append(
            "**Required signal rate fell.** Check log filters and whether the workload exercised the same paths."
        )
    if not issues and b["bytes"] > a["bytes"] and b["bytes"] / y <= a["bytes"] / x:
        tips.append("Total bytes increased, but bytes per workload unit did not.")
    if tips:
        lines += ["", "### Findings", ""] + ["- " + tip for tip in tips]
    if report.get("top_duplicates"):
        lines += [
            "",
            "### Most repeated candidate events",
            "",
            "| First candidate line | Baseline occurrences | Candidate occurrences | Candidate repeats |",
            "|---:|---:|---:|---:|",
        ]
        for item in report["top_duplicates"][:5]:
            line, baseline, candidate = (
                number(item[k]) for k in ("first_line", "baseline", "candidate")
            )
            lines.append(
                f"| {fmt(line)} | {fmt(baseline)} | {fmt(candidate)} | {fmt(candidate - 1)} |"
            )
    fields = report["added_value_bytes_per_unit"]
    if fields:
        lines += [
            "",
            "### Growing JSON fields",
            "",
            "| Top-level field | Added value bytes / unit |",
            "|---|---:|",
        ]
        for key, delta in list(fields.items())[:5]:
            lines.append(f"| <code>{label(key)}</code> | +{fmt(number(delta))} |")
        lines += [
            "",
            "Estimates exclude keys and separators. More events can also increase these totals.",
        ]
    signals = a["signals"]
    if signals:
        lines += [
            "",
            "### Required signals",
            "",
            "| Literal | Baseline hits | Candidate hits | Rate change |",
            "|---|---:|---:|---:|",
        ]
        ordered = sorted(signals, key=lambda k: "signal_drop:" + k not in issues)
        for key in ordered[:20]:
            before, after = number(signals[key]), number(b["signals"].get(key, 0))
            lines.append(
                f"| <code>{label(key)}</code> | {before:,} | {after:,} | {change(before / x, after / y)} |"
            )
        if len(ordered) > 20:
            lines.append(f"\nShowing 20 of {len(ordered)} signals, drops first.")
    if "commits" in report:
        base, head = (report["commits"][k] for k in ("baseline", "candidate"))
        if all(re.fullmatch("[0-9a-f]{40,64}", s) for s in (base, head)):
            lines += ["", f"Captured `{base[:12]}` → `{head[:12]}`"]
    return "\n".join(lines)
