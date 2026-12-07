"""
Regression tests ensuring .dockerignore keeps tests/ and unneeded scripts excluded
while allowing backup/restore scripts documented for container execution in infra/DEPLOY.md.
"""
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_dockerignore_lines() -> list[str]:
    text = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def test_dockerignore_includes_container_scripts_and_excludes_tests():
    lines = _parse_dockerignore_lines()

    # Never ignore the whole scripts/ folder cleanly without descending into it
    assert "scripts/" not in lines
    assert "scripts/*" in lines
    assert "tests/" in lines

    # Required container utility scripts must be explicitly un-ignored after scripts/*
    idx_star = lines.index("scripts/*")
    for required in ("!scripts/backup_db.py", "!scripts/restore_db.py"):
        assert required in lines
        assert lines.index(required) > idx_star

    # Knowledge-base markdown files must remain un-ignored for sample seeding/KB assets
    idx_md = lines.index("*.md")
    assert "!knowledge_base/*.md" in lines and lines.index("!knowledge_base/*.md") > idx_md
    assert "!samples/knowledge_base/*.md" in lines and lines.index("!samples/knowledge_base/*.md") > idx_md


def test_deploy_doc_container_scripts_are_not_excluded_by_dockerignore():
    deploy_text = (PROJECT_ROOT / "infra" / "DEPLOY.md").read_text(encoding="utf-8")
    lines = _parse_dockerignore_lines()

    container_scripts = sorted(
        set(
            re.findall(
                r"docker\s+compose\s+(?:exec|run)[^\n]*?\b(scripts/[A-Za-z0-9_.-]+\.py)\b",
                deploy_text,
            )
        )
    )
    assert container_scripts, "Expected infra/DEPLOY.md to reference at least one scripts/*.py inside Docker"

    for script_rel in container_scripts:
        assert (PROJECT_ROOT / script_rel).is_file(), f"Script {script_rel} mentioned in DEPLOY.md does not exist"
        assert f"!{script_rel}" in lines, (
            f"Container script {script_rel} mentioned in infra/DEPLOY.md must be un-ignored (!{script_rel}) in .dockerignore"
        )


def test_ci_workflow_verifies_docker_scripts_and_help():
    ci_text = (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/backup_db.py --help" in ci_text
    assert "scripts/restore_db.py --help" in ci_text
    assert "infra/DEPLOY.md" in ci_text
