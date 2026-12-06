"""
CI-safe plumbing & schema tests for Task 3 answer-quality evaluation (no live Gemini network call).
"""
from pathlib import Path

from scripts.run_eval import load_eval_questions, main, run_evaluation, score_answer


def test_eval_question_set_has_20_grounded_and_out_of_scope_items():
    questions = load_eval_questions()
    assert len(questions) == 20

    in_scope = [q for q in questions if not q.get("out_of_scope")]
    out_of_scope = [q for q in questions if q.get("out_of_scope")]
    assert len(in_scope) >= 12
    assert len(out_of_scope) >= 3

    kb_files = {p.name for p in Path("samples/knowledge_base").iterdir() if p.is_file()}
    for item in in_scope:
        assert item["source"] in kb_files
        assert item["question"].strip()
        assert len(item["required_facts"]) >= 1

    # Verify scoring works accurately for both in-scope and out-of-scope items
    ok_hit, _ = score_answer(in_scope[0], f"Founded in {in_scope[0]['required_facts'][0]}.")
    assert ok_hit is True
    ok_miss, _ = score_answer(in_scope[0], "I do not remember.")
    assert ok_miss is False

    ok_refusal, _ = score_answer(out_of_scope[0], "That information is unavailable in company documents.")
    assert ok_refusal is True
    ok_hallucination, _ = score_answer(out_of_scope[0], "The password is password123.")
    assert ok_hallucination is False


def test_eval_plumbing_runs_offline_with_fake_gemini(monkeypatch, tmp_path, capsys):
    from app.memory import memory_service

    memory_service.set_db_path(tmp_path / "eval_plumbing.db")
    questions = load_eval_questions()
    summary = run_evaluation(
        questions,
        lambda sid, q: f"Simulated response unavailable for {q}",
        verbose=False,
    )
    assert summary["total"] == 20

    # End-to-end CLI --fake mode (plumbing only) executes cleanly and prints pass rate
    exit_code = main(["--fake"])
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "Evaluation Summary:" in out
    assert "/20 passed" in out


def test_eval_script_requires_real_key_without_fake_flag(monkeypatch, capsys):
    from app.config.settings import settings

    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    exit_code = main([])
    assert exit_code == 1
    assert "GEMINI_API_KEY is required" in capsys.readouterr().err
