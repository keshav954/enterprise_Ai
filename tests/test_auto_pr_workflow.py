"""Tests for automated GitHub Pull Request workflow, CI feat/* triggers, and scripts/auto_pr.py."""

from pathlib import Path

import pytest
import yaml

from scripts import auto_pr


def _load_yaml(path: str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def test_ci_workflow_runs_on_feat_and_fix_branches():
    ci = _load_yaml(".github/workflows/ci.yml")
    triggers = ci.get("on") if "on" in ci else ci.get(True, {})
    assert "feat/*" in triggers["push"]["branches"]
    assert "feat/*" in triggers["pull_request"]["branches"]


def test_auto_pr_workflow_creates_and_merges_prs_without_prompts():
    wf = _load_yaml(".github/workflows/auto-pr.yml")
    triggers = wf.get("on") if "on" in wf else wf.get(True, {})
    push_branches = triggers["push"]["branches"]
    assert "feat/**" in push_branches
    assert "fix/**" in push_branches

    perms = wf["permissions"]
    assert perms["contents"] == "write"
    assert perms["pull-requests"] == "write"

    raw = Path(".github/workflows/auto-pr.yml").read_text(encoding="utf-8")
    assert "gh pr create" in raw
    assert "gh pr merge" in raw
    assert "--auto --squash" in raw


def test_parse_github_repo_supports_https_and_ssh():
    assert auto_pr.parse_github_repo("https://github.com/keshav954/enterprise_Ai.git") == (
        "keshav954",
        "enterprise_Ai",
    )
    assert auto_pr.parse_github_repo("git@github.com:keshav954/enterprise_Ai.git") == (
        "keshav954",
        "enterprise_Ai",
    )
    with pytest.raises(ValueError):
        auto_pr.parse_github_repo("https://gitlab.com/org/repo.git")


def test_auto_pr_script_refuses_main_and_creates_pr_via_api(monkeypatch):
    monkeypatch.setattr(auto_pr, "_run_git", lambda args: "main" if args == ["branch", "--show-current"] else "")
    assert auto_pr.main([]) == 1

    calls = []

    def fake_api(method, path, token, payload=None):
        calls.append((method, path, payload))
        if method == "GET":
            return 200, []
        return 201, {"html_url": "https://github.com/keshav954/enterprise_Ai/pull/99"}

    monkeypatch.setattr(auto_pr, "_github_api", fake_api)
    url = auto_pr.create_or_get_pr_via_api(
        owner="keshav954",
        repo="enterprise_Ai",
        head_branch="feat/auth-portal",
        base_branch="main",
        title="Add auth portal",
        body="Automated PR body",
        token="fake-token",
    )
    assert url == "https://github.com/keshav954/enterprise_Ai/pull/99"
    assert calls[0][0] == "GET"
    assert calls[1][0] == "POST"
    assert calls[1][2]["head"] == "feat/auth-portal"
    assert calls[1][2]["base"] == "main"
