#!/usr/bin/env python3
"""
Run pip-audit against requirements.lock and fail if any HIGH or CRITICAL
severity vulnerabilities are detected (querying OSV metadata when available).
"""
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Set

HIGH_SEVERITIES: Set[str] = {"HIGH", "CRITICAL"}


def fetch_osv_severity(vuln_id: str, aliases: List[str]) -> str:
    """Query OSV for a vulnerability's severity rating; returns 'UNKNOWN' on lookup failure."""
    candidates = [a for a in aliases if a.startswith("GHSA-")] + [vuln_id] + list(aliases)
    seen = set()
    for cid in candidates:
        if not cid or cid in seen:
            continue
        seen.add(cid)
        try:
            url = f"https://api.osv.dev/v1/vulns/{cid}"
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            db_sev = (data.get("database_specific") or {}).get("severity", "")
            if isinstance(db_sev, str) and db_sev.strip():
                return db_sev.strip().upper()
        except Exception:
            continue
    return "UNKNOWN"


def evaluate_audit_report(report: Dict[str, Any], severity_lookup=None) -> List[Dict[str, Any]]:
    """Filter pip-audit JSON output to HIGH, CRITICAL, or UNKNOWN-severity vulnerabilities."""
    lookup = severity_lookup or fetch_osv_severity
    high_findings: List[Dict[str, Any]] = []
    for dep in report.get("dependencies", []):
        name = dep.get("name", "")
        version = dep.get("version", "")
        for vuln in dep.get("vulns", []):
            vuln_id = vuln.get("id", "")
            aliases = vuln.get("aliases") or []
            severity = lookup(vuln_id, aliases)
            if severity in HIGH_SEVERITIES or severity == "UNKNOWN":
                high_findings.append({
                    "package": name,
                    "version": version,
                    "id": vuln_id,
                    "aliases": aliases,
                    "severity": severity,
                    "fix_versions": vuln.get("fix_versions") or [],
                })
    return high_findings


def main() -> int:
    lock_file = Path("requirements.lock")
    if not lock_file.exists():
        print("[ERROR] requirements.lock not found.", file=sys.stderr)
        return 1

    cmd = [
        sys.executable,
        "-m",
        "pip_audit",
        "-r",
        str(lock_file),
        "--no-deps",
        "--disable-pip",
        "--format",
        "json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)

    # pip-audit exits 0 (no vulns) or 1 (vulns found) with valid JSON on stdout
    if not proc.stdout.strip():
        print(f"[ERROR] pip-audit produced no output (exit={proc.returncode}):\n{proc.stderr}", file=sys.stderr)
        return proc.returncode or 1

    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        print(f"[ERROR] Failed to parse pip-audit JSON: {exc}\n{proc.stderr}", file=sys.stderr)
        return 1

    high_findings = evaluate_audit_report(report)
    if high_findings:
        print("High/Critical vulnerabilities detected in dependencies:", file=sys.stderr)
        for item in high_findings:
            fixes = ", ".join(item["fix_versions"]) if item["fix_versions"] else "none available"
            aliases = ", ".join(item["aliases"])
            print(
                f"  - {item['package']}=={item['version']} | {item['id']} ({aliases}) | "
                f"severity={item['severity']} | fix_versions={fixes}",
                file=sys.stderr,
            )
        return 1

    print("pip-audit check passed: 0 high/critical vulnerabilities found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
