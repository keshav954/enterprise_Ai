"""
Answer-quality evaluation runner for Enterprise AI Employee.

Runs the 20-question dataset in `tests/eval/questions.json` against `samples/knowledge_base/`
using the real Gemini API (requires GEMINI_API_KEY) and prints per-question results + pass rate.
Use `--fake` strictly for offline plumbing tests (CI / smoke checks).
"""
import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_EVAL_PATH = PROJECT_ROOT / "tests" / "eval" / "questions.json"

UNAVAILABLE_MARKERS = (
    "not documented",
    "not available",
    "unavailable",
    "not mentioned",
    "no information",
    "not found in",
    "not in the",
    "do not contain",
    "doesn't contain",
    "does not contain",
    "don't have",
    "do not have",
    "cannot find",
)


def load_eval_questions(path: Path = DEFAULT_EVAL_PATH) -> List[Dict[str, Any]]:
    """Load evaluation questions cleanly from JSON."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def score_answer(item: Dict[str, Any], answer_text: str) -> tuple[bool, str]:
    """Check whether answer_text satisfies factual keywords or properly reports missing info."""
    lowered = (answer_text or "").lower()
    if item.get("out_of_scope"):
        if any(marker in lowered for marker in UNAVAILABLE_MARKERS):
            return True, "Correctly stated information is unavailable"
        return False, "Did not clearly indicate information is unavailable/not documented"

    missing = [fact for fact in item.get("required_facts", []) if str(fact).lower() not in lowered]
    if missing:
        return False, f"Missing required fact(s): {', '.join(missing)}"
    return True, "All required facts present"


def run_evaluation(
    questions: List[Dict[str, Any]],
    ask_fn: Callable[[str, str], str],
    verbose: bool = True,
) -> Dict[str, Any]:
    """Execute ask_fn for every evaluation item and compute pass rate."""
    results: List[Dict[str, Any]] = []
    passed = 0
    for item in questions:
        qid = item.get("id", "unknown")
        question = item["question"]
        session_id = f"eval-{qid}-{uuid.uuid4().hex[:8]}"
        answer = ask_fn(session_id, question)
        ok, reason = score_answer(item, answer)
        if ok:
            passed += 1
        if verbose:
            status_tag = "PASS" if ok else "FAIL"
            print(f"[{status_tag}] {qid}: {question} -> {reason}")
        results.append(
            {
                "id": qid,
                "passed": ok,
                "reason": reason,
                "answer_preview": (answer or "")[:200],
            }
        )

    total = len(questions)
    pass_rate = (passed / total) if total > 0 else 0.0
    if verbose:
        print(f"\nEvaluation Summary: {passed}/{total} passed ({pass_rate * 100:.1f}%)")
    return {
        "total": total,
        "passed": passed,
        "pass_rate": pass_rate,
        "results": results,
    }


def _default_live_asker(session_id: str, question: str) -> str:
    from app.services.gemini_service import send_message

    result = send_message(message=question, session_id=session_id, key_hash="eval_runner")
    return str(result.get("reply", ""))


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run answer-quality evaluation set against Gemini.")
    parser.add_argument("--questions", default=str(DEFAULT_EVAL_PATH), help="Path to questions JSON file.")
    parser.add_argument("--min-pass-rate", type=float, default=0.80, help="Minimum pass rate (0.0-1.0).")
    parser.add_argument(
        "--fake",
        action="store_true",
        help="Run using offline fake Gemini client for plumbing verification only.",
    )
    args = parser.parse_args(argv)

    from app.config.settings import is_configured_gemini_key, settings
    from app.rag.rag_service import seed_sample_data
    from app.rag.vector_store import build_vector_index

    if args.fake:
        settings.gemini_fake = True
        os.environ["GEMINI_FAKE"] = "1"
    else:
        api_key = settings.gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        if not is_configured_gemini_key(api_key):
            print(
                "Error: A valid GEMINI_API_KEY is required to run real answer-quality evaluation.\n"
                "Set GEMINI_API_KEY in .env (or pass --fake for offline plumbing check only).",
                file=sys.stderr,
            )
            return 1
        # Ensure sample knowledge base is seeded and indexed before live eval
        seed_sample_data(force=True)
        build_vector_index()

    questions = load_eval_questions(Path(args.questions))
    summary = run_evaluation(questions, _default_live_asker, verbose=True)
    if not args.fake and summary["pass_rate"] < args.min_pass_rate:
        print(
            f"Pass rate {summary['pass_rate'] * 100:.1f}% is below threshold {args.min_pass_rate * 100:.1f}%.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
