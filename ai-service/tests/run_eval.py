"""
Evaluation runner with metrics capture. Run with:
    python -m tests.run_eval

Executes each case in eval_dataset.py against the real AI service logic
(live Groq API calls, no mocking), prints a pass/fail report, and writes
a timestamped JSON results file to tests/results/ for tracking trends
over time (e.g. after prompt changes or model swaps).
"""
import asyncio
import sys
import os
import json
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm_service import handle_chat_with_tools
from tests.eval_dataset import EVAL_CASES

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


async def run_case(case: dict) -> dict:
    tools_called = []
    start = time.monotonic()
    error = None

    try:
        reply = await handle_chat_with_tools(
            case["message"],
            user_token=case.get("token"),
            history=case.get("history", []),
            tool_call_tracker=tools_called,
        )
        passed = case["check"](reply, tools_called)
    except Exception as e:
        reply = ""
        passed = False
        error = str(e)

    elapsed_ms = round((time.monotonic() - start) * 1000, 1)

    return {
        "name": case["name"],
        "passed": passed,
        "elapsed_ms": elapsed_ms,
        "tools_called": tools_called,
        "reply": reply,
        "error": error,
    }


async def main():
    print(f"\nRunning {len(EVAL_CASES)} evaluation case(s)...\n")

    run_started_at = datetime.now().isoformat()
    results = []

    for case in EVAL_CASES:
        result = await run_case(case)
        results.append(result)
        status = "PASS" if result["passed"] else "FAIL"
        print(f"[{status}] {result['name']}  ({result['elapsed_ms']} ms)")
        if not result["passed"]:
            print(f"       Tools called: {result['tools_called']}")
            print(f"       Reply: {result['reply']}")
            if result["error"]:
                print(f"       Error: {result['error']}")
            print()

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    avg_latency = round(sum(r["elapsed_ms"] for r in results) / total, 1) if total else 0

    print(f"\n{passed_count}/{total} cases passed. Average latency: {avg_latency} ms.\n")

    os.makedirs(RESULTS_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results_file = os.path.join(RESULTS_DIR, f"eval_{timestamp}.json")

    with open(results_file, "w") as f:
        json.dump({
            "run_started_at": run_started_at,
            "total_cases": total,
            "passed": passed_count,
            "failed": total - passed_count,
            "pass_rate": round(passed_count / total, 3) if total else 0,
            "average_latency_ms": avg_latency,
            "results": results,
        }, f, indent=2)

    print(f"Results written to {results_file}\n")

    if passed_count < total:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())