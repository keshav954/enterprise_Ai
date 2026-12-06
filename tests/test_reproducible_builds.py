"""
Tests for Task 5: Reproducible builds, Dependabot configuration, and pip-audit gating.
"""
import json
from pathlib import Path

from scripts import check_pip_audit

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_pinned_lines(path: Path):
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-r "):
            continue
        lines.append(line)
    return lines


def test_requirements_and_lockfile_strictly_pinned():
    req = PROJECT_ROOT / "requirements.txt"
    req_dev = PROJECT_ROOT / "requirements-dev.txt"
    lock = PROJECT_ROOT / "requirements.lock"

    assert req.exists()
    assert req_dev.exists()
    assert lock.exists()

    for path in (req, req_dev):
        entries = _parse_pinned_lines(path)
        assert len(entries) > 0
        for entry in entries:
            assert "==" in entry, f"Unpinned dependency in {path.name}: {entry}"
            assert ">=" not in entry and "<=" not in entry and "~=" not in entry

    lock_entries = _parse_pinned_lines(lock)
    assert len(lock_entries) >= 50
    for entry in lock_entries:
        pkg_part = entry.split(";")[0].strip()
        assert "==" in pkg_part, f"Unpinned entry in requirements.lock: {entry}"


def test_dependabot_and_ci_pip_audit_configured():
    dependabot = PROJECT_ROOT / ".github" / "dependabot.yml"
    ci_yml = PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
    dockerfile = PROJECT_ROOT / "Dockerfile"
    req_lines = _parse_pinned_lines(PROJECT_ROOT / "requirements.txt")
    lock_text = (PROJECT_ROOT / "requirements.lock").read_text(encoding="utf-8")

    for req_entry in req_lines:
        assert req_entry in lock_text, f"{req_entry} missing from requirements.lock"

    assert dependabot.exists()
    dep_text = dependabot.read_text(encoding="utf-8")
    assert 'package-ecosystem: "pip"' in dep_text
    assert 'package-ecosystem: "github-actions"' in dep_text
    assert "minor-and-patch:" in dep_text
    assert '- "minor"' in dep_text
    assert '- "patch"' in dep_text
    assert "version-update:semver-major" in dep_text

    readme_text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "## 📦 Updating dependencies" in readme_text
    assert "uv pip compile requirements.txt" in readme_text

    ci_text = ci_yml.read_text(encoding="utf-8")
    assert "check_pip_audit.py" in ci_text or "pip-audit" in ci_text
    assert "-r requirements.lock" in ci_text
    assert "Verify requirements.lock matches requirements.txt pins" in ci_text
    assert "pip check" in ci_text

    df_text = dockerfile.read_text(encoding="utf-8")
    assert "-r requirements.lock" in df_text
    assert "download.pytorch.org/whl/cpu" in df_text


def test_check_pip_audit_filters_by_severity(monkeypatch, tmp_path):
    # Low/moderate only -> should pass (return 0)
    low_report = {
        "dependencies": [
            {
                "name": "example-pkg",
                "version": "1.0.0",
                "vulns": [{"id": "PYSEC-LOW", "aliases": [], "fix_versions": ["1.0.1"]}],
            }
        ]
    }
    findings_low = check_pip_audit.evaluate_audit_report(
        low_report,
        severity_lookup=lambda _vid, _aliases: "LOW",
    )
    assert findings_low == []

    # High/critical -> must be flagged
    high_report = {
        "dependencies": [
            {
                "name": "example-pkg",
                "version": "1.0.0",
                "vulns": [{"id": "PYSEC-HIGH", "aliases": ["GHSA-1234"], "fix_versions": []}],
            }
        ]
    }
    findings_high = check_pip_audit.evaluate_audit_report(
        high_report,
        severity_lookup=lambda _vid, _aliases: "HIGH",
    )
    assert len(findings_high) == 1
    assert findings_high[0]["severity"] == "HIGH"

    # End-to-end main() exit codes via mocked subprocess + OSV lookup
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requirements.lock").write_text("example-pkg==1.0.0\n", encoding="utf-8")

    class FakeProc:
        def __init__(self, code, stdout):
            self.returncode = code
            self.stdout = stdout
            self.stderr = ""

    monkeypatch.setattr(
        check_pip_audit.subprocess,
        "run",
        lambda *a, **kw: FakeProc(1, json.dumps(low_report)),
    )
    monkeypatch.setattr(check_pip_audit, "fetch_osv_severity", lambda _v, _a: "MODERATE")
    assert check_pip_audit.main() == 0

    monkeypatch.setattr(
        check_pip_audit.subprocess,
        "run",
        lambda *a, **kw: FakeProc(1, json.dumps(high_report)),
    )
    monkeypatch.setattr(check_pip_audit, "fetch_osv_severity", lambda _v, _a: "CRITICAL")
    assert check_pip_audit.main() == 1
