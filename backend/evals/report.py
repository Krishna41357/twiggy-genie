"""Turn results into a table. Every failure is listed; nothing is dropped from the averages."""

import re
from collections import Counter
from pathlib import Path
from statistics import mean, quantiles
from typing import Any

README = Path(__file__).resolve().parents[2] / "README.md"


def _latency(seconds: list[float]) -> str:
    cuts = quantiles(seconds, n=100, method="inclusive") if len(seconds) > 1 else seconds * 99
    return " / ".join(f"{cuts[p - 1]:.1f} s" for p in (50, 95, 99))


def _group(title: str, results: list[dict[str, Any]]) -> str:
    turns = [r["turns"] for r in results]
    per_task = [sum(t["ms"] for t in ts) / 1000 for ts in turns]
    asked_model = [t["ms"] / 1000 for ts in turns for t in ts if t["output_tokens"]]
    by_code = [
        t["ms"] / 1000 for ts in turns for t in ts if not t["output_tokens"] and not t["error"]
    ]
    costs = [sum(t["cost_usd"] for t in ts) for ts in turns]
    tokens = [sum(t["input_tokens"] + t["output_tokens"] for t in ts) for ts in turns]
    passed = sum(r["success"] for r in results)
    violations = Counter(v.split(":")[0] for r in results for v in r["violations"])
    detail = f" ({', '.join(f'{k} {n}' for k, n in violations.items())})" if violations else ""
    errors = sum(any(t["error"] for t in ts) for ts in turns)
    rows = [
        ("Task success", f"{passed} of {len(results)} ({passed / len(results):.0%})"),
        ("Constraint violations", f"{violations.total()}{detail}"),
        ("Tasks with a wrong price in chat", str(sum(bool(r["misquotes"]) for r in results))),
        ("Tasks stopped by a technical error", f"{errors} (counted as failures)"),
        ("Average tool calls", f"{mean(sum(t['tool_calls'] for t in ts) for ts in turns):.1f}"),
        (f"Latency per task, p50 / p95 / p99 ({len(per_task)} tasks)", _latency(per_task)),
        *(
            (f"Latency per {name}, p50 / p95 / p99 ({len(values)})", _latency(values))
            for name, values in (
                ("message the model answers", asked_model),
                ("message code answers, such as a yes", by_code),
            )
            if values
        ),
        ("Average tokens per task", f"{mean(tokens):,.0f}"),
        ("Cost per task / total", f"${mean(costs):.4f} / ${sum(costs):.4f}"),
    ]
    lines = [f"**{title}**", "", "| Metric | Result |", "| --- | --- |"]
    lines += [f"| {name} | {value} |" for name, value in rows]
    if failures := [r for r in results if not r["success"]]:
        lines += ["", "Failures:", ""]
        lines += [
            f'- {r["id"]}, "{r["turns"][0]["said"]}": {"; ".join(r["reasons"])}' for r in failures
        ]
    return "\n".join(lines)


def markdown(run: dict[str, Any]) -> str:
    target = {"genie": "Genie", "mcp": "Bare agent on /mcp"}[run["target"]]
    header = (
        f"### {target}\n\nModel `{run['model']}`, {run['started'][:10]}. "
        "Latency is measured on the server, covers all turns of a task and excludes the simulated user. "
        "With this few samples, p99 is close to the single slowest one."
    )
    samples = [r for r in run["results"] if not r["id"].startswith("x")]
    extras = [r for r in run["results"] if r["id"].startswith("x")]
    parts = [header]
    if samples:
        parts.append(_group("Sample intents", samples))
    if extras:
        parts.append(_group("Extra conversations we wrote", extras))
    return "\n\n".join(parts)


def write_readme(target: str, text: str, path: Path = README) -> None:
    """Replace this target's block between its markers."""
    start, end = f"<!-- evals:{target} -->", f"<!-- /evals:{target} -->"
    readme = path.read_text("utf-8")
    pattern = re.compile(f"{re.escape(start)}.*?{re.escape(end)}", re.DOTALL)
    updated, count = pattern.subn(lambda _: f"{start}\n{text}\n{end}", readme)
    if count != 1:
        raise ValueError(f"README.md needs one {start} block")
    path.write_text(updated, "utf-8")
