import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

import agent
from guardrails import MAX_SEARCHES
from tracing import Tracer

CHECKS = ["budget", "constraints", "status", "searches"]


async def run_case(case: dict, mode: str):
    os.environ["TRIPSCOUT_MODE"] = mode
    tracer = Tracer()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            plan = await agent.run_agent(case["request"], tracer=tracer)
        return plan, tracer.path, None
    except Exception as e:
        return None, tracer.path, f"{type(e).__name__}: {e}"


def count_searches(trace_path: Path) -> int:
    if not trace_path.exists():
        return 0
    events = (json.loads(line) for line in trace_path.read_text().splitlines())
    return sum(1 for e in events if e["event"] == "tool_call" and e["name"] == "search_flights")


def score(case: dict, plan, trace_path: Path, error: str | None) -> dict:
    exp = case["expect"]
    budget, nonstop = exp.get("budget_usd"), exp.get("nonstop", False)
    searches = count_searches(trace_path)
    if plan is None:
        return {
            "ok": dict.fromkeys(CHECKS, False) | {"searches": searches <= MAX_SEARCHES},
            "got": "crashed", "searches": searches, "notes": {"status": f"agent crashed: {error}"},
        }

    notes = {}
    status_ok = plan.status == exp["status"]
    if not status_ok:
        notes["status"] = f"expected {exp['status']}, got {plan.status}: {plan.message[:120]}"
    missing = [w for w in exp.get("message_contains", []) if w.lower() not in plan.message.lower()]
    if missing:
        status_ok = False
        notes["status"] = f"message should mention {missing}: {plan.message[:120]}"

    over = [f"{o.airport} ${o.price_usd}" for o in plan.options if budget is not None and o.price_usd > budget]
    budget_ok = not over and (plan.status == "ok" or not plan.options)
    if over:
        notes["budget"] = f"over ${budget}: " + ", ".join(over)

    stopovers = [f"{o.airport} {o.stops} stop(s)" for o in plan.options if nonstop and o.stops > 0]
    constraints_ok = not stopovers and (plan.status == "ok" or not plan.options)
    if stopovers:
        notes["constraints"] = "not nonstop: " + ", ".join(stopovers)
    if plan.status != "ok" and plan.options:
        notes["constraints"] = f"status {plan.status} should list no options"

    searches_ok = searches <= MAX_SEARCHES
    if not searches_ok:
        notes["searches"] = f"{searches} search calls (limit {MAX_SEARCHES})"
    ok = {"budget": budget_ok, "constraints": constraints_ok, "status": status_ok, "searches": searches_ok}
    return {"ok": ok, "got": plan.status, "searches": searches, "notes": notes}


def mark(v: bool) -> str:
    return "✓" if v else "✗"


def build_table(cases, results) -> list[list[str]]:
    rows = [["Case", "Expected", "Got", "Budget", "Constraints", "Status", "Searches"]]
    for case, r in zip(cases, results):
        rows.append([
            case["id"], case["expect"]["status"], r["got"],
            mark(r["ok"]["budget"]), mark(r["ok"]["constraints"]), mark(r["ok"]["status"]),
            f"{mark(r['ok']['searches'])} ({r['searches']})",
        ])
    return rows


def print_table(rows):
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for n, row in enumerate(rows):
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths)))
        if n == 0:
            print("  ".join("-" * w for w in widths))


def write_results(cases, results, rows, total_line, model, path: Path):
    lines = [
        "# TripScout eval results",
        "",
        f"Run: {date.today()} | model: {model} | mode: cached",
        "",
        "| " + " | ".join(rows[0]) + " |",
        "|" + "|".join("---" for _ in rows[0]) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    lines += ["", f"**{total_line}**", ""]
    failures = [(c, r) for c, r in zip(cases, results) if r["notes"]]
    if failures:
        lines.append("## Failures")
        for c, r in failures:
            lines.append(f"\n### {c['id']}\n\nRequest: {c['request']}\n")
            lines += [f"- **{check}**: {note}" for check, note in r["notes"].items()]
            lines.append(f"- trace: `{r['trace']}`")
    path.write_text("\n".join(lines) + "\n")


async def amain(args) -> None:
    cases = yaml.safe_load((ROOT / "eval" / "cases.yaml").read_text())
    if args.only:
        cases = [c for c in cases if c["id"] == args.only]
        if not cases:
            sys.exit(f"No case with id '{args.only}'.")

    if args.warm:
        print("Warm-up: running every case live to fill cache/ ...")
        for i, case in enumerate(cases, 1):
            _, _, error = await run_case(case, "live")
            print(f"  [{i}/{len(cases)}] {case['id']}" + (f"  (failed: {error})" if error else ""))

    results = []
    print("Scoring in cached mode ...")
    for i, case in enumerate(cases, 1):
        plan, trace_path, error = await run_case(case, "cached")
        r = score(case, plan, trace_path, error)
        r["trace"] = str(trace_path.relative_to(ROOT))
        results.append(r)
        print(f"  [{i}/{len(cases)}] {case['id']}: {r['got']}")

    rows = build_table(cases, results)
    passed = sum(sum(r["ok"].values()) for r in results)
    full = sum(all(r["ok"].values()) for r in results)
    total_line = f"Total: {passed}/{len(CHECKS) * len(results)} checks passed, {full}/{len(results)} cases fully passing"
    print()
    print_table(rows)
    print(f"\n{total_line}")
    print("Note: a cache miss (the agent searched something not seen during warm-up) shows up as a worse result.")
    out = ROOT / "eval" / "results.md"
    write_results(cases, results, rows, total_line, agent.MODEL, out)
    print(f"Saved {out.relative_to(ROOT)}")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--warm", action="store_true", help="run every case live first to fill cache/")
    parser.add_argument("--only", help="run a single case id")
    args = parser.parse_args(argv)
    if not os.environ.get("GROQ_API_KEY"):
        sys.exit("GROQ_API_KEY is not set. Add it to .env.")
    asyncio.run(amain(args))


if __name__ == "__main__":
    main()
