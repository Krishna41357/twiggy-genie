"""Run the evals against a live Twiggy server.

    python -m evals.run                              # all 40 intents plus extras, through Genie
    python -m evals.run --target mcp                 # the same, with a bare agent on /mcp
    python -m evals.run --base-url https://... --write-readme
    python -m evals.run --resume evals/results/X.json   # carry on after hitting a daily limit

Results are saved after every case.
"""

import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from evals.cases import EXTRA, Case, Dataset, sample_intents
from evals.drivers import DRIVERS, Turn
from evals.report import markdown, write_readme
from evals.score import score
from evals.user import next_message

RESULTS = Path(__file__).resolve().parent / "results"


async def run_case(http: httpx.AsyncClient, target: str, case: Case, data: Dataset) -> dict:
    response = await http.post("/api/eval/token", json={"budget": 500} | case.profile)
    response.raise_for_status()
    turns: list[Turn] = []
    async with DRIVERS[target](http, response.json()["token"]) as driver:
        while (message := next_message(case, turns)) is not None:
            turns.append(await driver.send(message))
            if turns[-1].error:
                break
        state = await driver.final_state()
    result = score(case, turns, state, data)
    return {
        "id": case.id,
        "profile": case.profile,
        "expect": case.expect,
        **asdict(result),
        "turns": [asdict(turn) for turn in turns],
        "orders": state["orders"],
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    cases = sample_intents() + ([] if args.no_extra else EXTRA)
    if args.only:
        cases = [case for case in cases if case.id in args.only.split(",")]
    if args.resume:
        path = Path(args.resume)
        report = json.loads(path.read_text("utf-8"))
        # Redo the cases that broke for technical reasons; keep every real pass and failure.
        report["results"] = [
            r for r in report["results"] if not any(t["error"] for t in r["turns"])
        ]
    else:
        started = datetime.now(UTC)
        path = RESULTS / f"{started:%Y-%m-%d-%H%M}-{args.target}.json"
        report = {
            "target": args.target,
            "model": "",
            "base_url": args.base_url,
            "started": started.isoformat(),
            "results": [],
        }
    done = {result["id"] for result in report["results"]}
    data = Dataset.load()
    async with httpx.AsyncClient(base_url=args.base_url, timeout=180) as http:
        for case in cases:
            if case.id in done:
                continue
            result = await run_case(http, report["target"], case, data)
            model = result["turns"][-1]["model"]
            if model and report["model"] and model != report["model"]:
                raise SystemExit(f"The model changed from {report['model']} to {model} mid-run")
            report["model"] = report["model"] or model
            report["results"].append(result)
            path.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
            print(
                f"{'pass' if result['success'] else 'FAIL'}  {case.id}  {'; '.join(result['reasons'])}"
            )
            if result["turns"][-1]["error"] and args.stop_on_error:
                print(f"Stopped. Continue later with --resume {path}")
                break
            await asyncio.sleep(args.pause)
    print(f"\n{markdown(report)}\n\nSaved to {path}")
    if args.write_readme:
        if len(report["results"]) < 25:
            raise SystemExit("README not changed: the brief asks for at least 25 cases")
        write_readme(report["target"], markdown(report))
    return report


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.split("\n")[0])
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--target", choices=DRIVERS, default="genie")
    p.add_argument("--only", help="case ids separated by commas, such as 1,5,x2-swap")
    p.add_argument("--no-extra", action="store_true", help="only the 40 sample intents")
    p.add_argument("--pause", type=float, default=0, help="seconds between cases, for rate limits")
    p.add_argument("--resume", help="a results file to continue")
    p.add_argument("--stop-on-error", action="store_true", help="stop when the model fails")
    p.add_argument("--write-readme", action="store_true")
    return p


if __name__ == "__main__":
    asyncio.run(run(parser().parse_args()))
