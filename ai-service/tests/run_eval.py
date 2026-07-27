"""
Evaluation runner. Run with:
    python -m tests.run_eval

Executes each case in eval_dataset.py against the real AI service logic
(live Groq API calls, no mocking) and prints a pass/fail report.
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm_service import handle_chat_with_tools
from tests.eval_dataset import EVAL_CASES


async def run_case(case: dict) -> tuple[bool, str, list]:
    tools_called = []
    try:
        reply = await handle_chat_with_tools(
            case["message"],
            user_token=case.get("token"),
            history=case.get("history", []),
            tool_call_tracker=tools_called,
        )
    except Exception as e:
        return False, f"raised exception: {str(e)}", []

    passed = case["check"](reply, tools_called)
    return passed, reply, tools_called


async def main():
    print(f"\nRunning {len(EVAL_CASES)} evaluation case(s)...\n")
    results = []

    for case in EVAL_CASES:
        passed, reply, tools_called = await run_case(case)
        results.append((case["name"], passed))
        status = "PASS" if passed else "FAIL"
        print(f"[{status}] {case['name']}")
        if not passed:
            print(f"       Tools called: {tools_called}")
            print(f"       Reply: {reply}\n")

    total = len(results)
    passed_count = sum(1 for _, p in results if p)
    print(f"\n{passed_count}/{total} cases passed.\n")

    if passed_count < total:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())