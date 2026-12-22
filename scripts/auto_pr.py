#!/usr/bin/env python3
"""Non-interactive Pull Request automation helper for GitHub.

Pushes the active non-main branch to ``origin`` and creates (or reuses) a Pull
Request into ``main`` without manual confirmation prompts. Enables GitHub
auto-merge when supported.

Usage:
    python scripts/auto_pr.py
    python scripts/auto_pr.py --base main --no-auto-merge
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Optional, Tuple


def parse_github_repo(remote_url: str) -> Tuple[str, str]:
    """Extract (owner, repo) from an HTTPS or SSH GitHub remote URL."""
    cleaned = str(remote_url or "").strip()
    patterns = [
        r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$",
        r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?$",
        r"^ssh://git@github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$",
    ]
    for pattern in patterns:
        match = re.match(pattern, cleaned)
        if match:
            return match.group(1), match.group(2)
    raise ValueError(f"Unsupported GitHub remote URL: '{remote_url}'")


def _run_git(args: list[str]) -> str:
    res = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _github_api(
    method: str,
    path: str,
    token: str,
    payload: Optional[dict] = None,
) -> Tuple[int, dict | list | str]:
    url = f"https://api.github.com{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "enterprise-ai-auto-pr",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed


def create_or_get_pr_via_api(
    owner: str,
    repo: str,
    head_branch: str,
    base_branch: str,
    title: str,
    body: str,
    token: str,
) -> str:
    """Create a GitHub PR cleanly via REST API, returning the existing open PR URL if present."""
    list_status, existing = _github_api(
        "GET",
        f"/repos/{owner}/{repo}/pulls?head={owner}:{head_branch}&base={base_branch}&state=open",
        token,
    )
    if list_status == 200 and isinstance(existing, list) and existing:
        return str(existing[0]["html_url"])

    create_status, created = _github_api(
        "POST",
        f"/repos/{owner}/{repo}/pulls",
        token,
        payload={
            "title": title,
            "body": body,
            "head": head_branch,
            "base": base_branch,
        },
    )
    if create_status in (200, 201) and isinstance(created, dict):
        return str(created["html_url"])

    raise RuntimeError(f"GitHub PR API failed ({create_status}): {created}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Automate GitHub Pull Requests without manual confirmation.")
    parser.add_argument("--base", default="main", help="Target base branch (default: main)")
    parser.add_argument("--title", default="", help="Optional PR title (defaults to latest commit subject)")
    parser.add_argument("--auto-merge", dest="auto_merge", action="store_true", default=True)
    parser.add_argument("--no-auto-merge", dest="auto_merge", action="store_false")
    args = parser.parse_args(argv)

    branch = _run_git(["branch", "--show-current"])
    if not branch or branch in ("main", "master"):
        print(f"Refusing to create automated PR from protected branch '{branch or '(detached)'}'.", file=sys.stderr)
        return 1

    remote_url = _run_git(["remote", "get-url", "origin"])
    owner, repo = parse_github_repo(remote_url)

    print(f"Pushing branch '{branch}' to origin...")
    subprocess.run(["git", "push", "-u", "origin", branch], check=True)

    title = args.title.strip() or _run_git(["log", "-1", "--pretty=%s"])
    body = _run_git(["log", f"origin/{args.base}..HEAD", "--pretty=- %s (%h)"]) or title

    gh_path = shutil.which("gh")
    if gh_path:
        existing = subprocess.run(
            [gh_path, "pr", "list", "--head", branch, "--base", args.base, "--state", "open", "--json", "url", "--jq", ".[0].url // empty"],
            capture_output=True,
            text=True,
        )
        pr_url = existing.stdout.strip()
        if not pr_url:
            created = subprocess.run(
                [gh_path, "pr", "create", "--base", args.base, "--head", branch, "--title", title, "--body", body],
                capture_output=True,
                text=True,
                check=True,
            )
            pr_url = created.stdout.strip()
        print(f"Pull Request URL: {pr_url}")
        if args.auto_merge:
            subprocess.run([gh_path, "pr", "merge", pr_url, "--auto", "--squash", "--delete-branch"], check=False)
        return 0

    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or ""
    if not token:
        print(
            "Pushed branch cleanly. GitHub Actions workflow (.github/workflows/auto-pr.yml) will open/update the PR automatically.\n"
            f"Manual fallback URL: https://github.com/{owner}/{repo}/pull/new/{branch}"
        )
        return 0

    pr_url = create_or_get_pr_via_api(
        owner=owner,
        repo=repo,
        head_branch=branch,
        base_branch=args.base,
        title=title,
        body=body,
        token=token,
    )
    print(f"Pull Request created/updated automatically: {pr_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
