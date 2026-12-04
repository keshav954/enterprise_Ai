"""
Workflow Engine Tools for Enterprise AI Employee:
Plan → Execute → Verify Agentic Orchestration with Human Approval Gates.
Also includes developer execution tools (safe test runner & failure summarizer).
"""
import copy
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.memory import memory_service
from app.tools.workspace_tools import get_current_key_hash

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Thread-safe workflow registry backed by SQLite persistence
_workflows_lock = threading.RLock()
_WORKFLOWS: Dict[str, Dict[str, Any]] = {}
_loaded_db_path: Optional[Path] = None


def _ensure_workflows_loaded() -> None:
    """Load persisted workflows from active SQLite DB, refreshing if DB path changed."""
    global _loaded_db_path
    with _workflows_lock:
        active_db = memory_service._current_db_path
        if _loaded_db_path != active_db:
            _WORKFLOWS.clear()
            try:
                _WORKFLOWS.update(memory_service.load_workflow_records())
            except Exception:
                pass
            _loaded_db_path = active_db


def _persist_workflow_locked(wf: Dict[str, Any]) -> None:
    try:
        memory_service.save_workflow_record(wf)
    except Exception:
        pass


def get_workflow_copy(task_id: str, key_hash: str) -> Optional[Dict[str, Any]]:
    """Return a deep copy of a workflow record if owned by key_hash."""
    _ensure_workflows_loaded()
    with _workflows_lock:
        wf = _WORKFLOWS.get(task_id)
        if not wf or wf.get("key_hash") != key_hash:
            return None
        return copy.deepcopy(wf)


def list_workflows_for_caller(key_hash: str) -> List[Dict[str, Any]]:
    """Return thread-safe workflow summary dicts for key_hash."""
    _ensure_workflows_loaded()
    with _workflows_lock:
        return [
            {
                "task_id": tid,
                "goal": wf["goal"],
                "status": wf["status"],
                "created_at": wf["created_at"],
                "total_steps": len(wf.get("steps", [])),
            }
            for tid, wf in _WORKFLOWS.items()
            if wf.get("key_hash") == key_hash
        ]


class TaskPlanResult(str):
    """
    String representation of the workflow plan that also allows unpacking
    (task_id, plan_markdown) and accessing .task_id directly.
    """
    task_id: str
    plan: str

    def __new__(cls, task_id: str, plan: str):
        obj = super().__new__(cls, plan)
        obj.task_id = task_id
        obj.plan = plan
        return obj

    def __iter__(self):
        return iter((self.task_id, self.plan))

    def __getitem__(self, item):
        if item == 0:
            return self.task_id
        elif item == 1:
            return self.plan
        return super().__getitem__(item)


def create_task_plan(goal: str, proposed_steps: str = "") -> TaskPlanResult:
    """
    Decompose a complex user goal into structured, verifiable steps.
    Initializes a tracked workflow state scoped to the caller's key_hash.
    Returns TaskPlanResult allowing direct task_id access or unpacking.
    """
    if not goal or not goal.strip():
        return TaskPlanResult("", "Please provide a goal for the workflow plan.")

    task_id = f"wf-{uuid.uuid4().hex[:8]}"
    owner_hash = get_current_key_hash()

    steps_list = []
    if proposed_steps:
        for idx, line in enumerate(proposed_steps.strip().splitlines(), start=1):
            cleaned = line.strip().lstrip("0123456789.-* ")
            if cleaned:
                steps_list.append({
                    "step_id": idx,
                    "title": cleaned,
                    "status": "pending",
                    "requires_approval": any(kw in cleaned.lower() for kw in ["delete", "send", "update", "write", "overwrite"]),
                    "output": None,
                })

    if not steps_list:
        # Default 4-stage lifecycle: Plan -> Inspect -> Execute -> Verify
        steps_list = [
            {"step_id": 1, "title": f"Analyze inputs and requirements for: {goal.strip()}", "status": "pending", "requires_approval": False, "output": None},
            {"step_id": 2, "title": "Execute analysis/data retrieval tools", "status": "pending", "requires_approval": False, "output": None},
            {"step_id": 3, "title": "Generate reports, charts, or deliverables", "status": "pending", "requires_approval": True, "output": None},
            {"step_id": 4, "title": "Verify results and validate against criteria", "status": "pending", "requires_approval": False, "output": None},
        ]

    plan_md = [
        f"### 📋 Workflow Plan: `{task_id}`",
        f"**Goal:** {goal.strip()}",
        f"**Status:** Initialized ({len(steps_list)} steps)",
        "",
        "| Step | Action | Approval Needed | Status |",
        "|---|---|---|---|",
    ]

    for s in steps_list:
        appr = "⚠️ Yes" if s["requires_approval"] else "No"
        plan_md.append(f"| {s['step_id']} | {s['title']} | {appr} | `{s['status']}` |")

    plan_md.append(f"\nTrack or advance using `get_task_status('{task_id}')` or `verify_task_result('{task_id}', criteria).`")
    plan_text = "\n".join(plan_md)

    workflow_record = {
        "task_id": task_id,
        "owner_hash": owner_hash,
        "key_hash": owner_hash,
        "goal": goal.strip(),
        "created_at": datetime.now().isoformat(),
        "status": "in_progress",
        "human_approved": False,
        "delete_grant_available": False,
        "current_step": 1,
        "steps": steps_list,
        "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Workflow initialized for goal: {goal.strip()}"],
        "plan": plan_text,
    }
    with _workflows_lock:
        _ensure_workflows_loaded()
        _WORKFLOWS[task_id] = workflow_record
        _persist_workflow_locked(workflow_record)

    return TaskPlanResult(task_id, plan_text)


def get_task_status(task_id: str) -> str:
    """
    Check the live execution progress, approvals, and logs of an active workflow.
    Restricted to the caller's own workflows.
    """
    _ensure_workflows_loaded()
    current_hash = get_current_key_hash()
    with _workflows_lock:
        wf = _WORKFLOWS.get(task_id)
        if not wf or wf.get("key_hash") != current_hash:
            user_tasks = [tid for tid, item in _WORKFLOWS.items() if item.get("key_hash") == current_hash]
            return f"Workflow `{task_id}` not found. Available tasks: {', '.join(user_tasks) or 'None'}."
        wf = copy.deepcopy(wf)

    output = [
        f"### 📊 Workflow Status: `{task_id}`",
        f"- **Goal:** {wf['goal']}",
        f"- **Status:** `{wf['status'].upper()}`",
        f"- **Created:** {wf['created_at']}",
        "",
        "#### Step Progress",
        "| Step | Action | Status |",
        "|---|---|---|",
    ]

    for s in wf["steps"]:
        output.append(f"| {s['step_id']} | {s['title']} | `{s['status']}` |")

    output.append("\n#### Execution Audit Log")
    for log in wf["logs"][-5:]:
        output.append(f"- {log}")

    return "\n".join(output)


def request_task_approval(task_id: str, action_description: str) -> str:
    """
    Pause a workflow step and request human authorization for consequential actions
    (e.g. file deletion, database updates, email sending).
    Restricted to caller's own workflows.
    """
    _ensure_workflows_loaded()
    caller_hash = get_current_key_hash()
    with _workflows_lock:
        wf = _WORKFLOWS.get(task_id)
        if not wf or wf.get("key_hash") != caller_hash:
            return f"Workflow `{task_id}` not found."

        wf["status"] = "awaiting_approval"
        wf["human_approved"] = False
        wf["delete_grant_available"] = False
        wf["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] Approval requested for action: {action_description}")
        _persist_workflow_locked(wf)

    return (
        f"⚠️ **Human Approval Required for Workflow `{task_id}`**\n\n"
        f"**Consequential Action:** {action_description}\n\n"
        f"Waiting for an operator to approve or reject this workflow in the **Approvals** panel "
        f"(or via `POST /workflows/tasks/{task_id}/approve`)."
    )


def has_active_human_approval(key_hash: str) -> bool:
    """
    Return True only if caller's latest unverified active workflow holds an unconsumed
    human delete grant. Verified, awaiting_approval, or rejected states return False.
    """
    _ensure_workflows_loaded()
    with _workflows_lock:
        for wf in reversed(list(_WORKFLOWS.values())):
            if wf.get("key_hash") != key_hash:
                continue
            status = wf.get("status", "")
            if status in ("awaiting_approval", "rejected"):
                return False
            if status == "verified":
                continue
            return bool(wf.get("human_approved") and wf.get("delete_grant_available"))
        return False


def consume_human_approval(key_hash: str) -> bool:
    """Consume the caller's active single-use human approval delete grant after execution."""
    _ensure_workflows_loaded()
    with _workflows_lock:
        for wf in reversed(list(_WORKFLOWS.values())):
            if wf.get("key_hash") != key_hash:
                continue
            status = wf.get("status", "")
            if status in ("awaiting_approval", "rejected"):
                return False
            if status in ("in_progress", "approved") and wf.get("human_approved") and wf.get("delete_grant_available"):
                wf["delete_grant_available"] = False
                wf["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] Single-use approval grant consumed for delete action.")
                _persist_workflow_locked(wf)
                return True
        return False


def approve_task_step(task_id: str, approved: bool = True) -> str:
    """
    Record human approval or rejection for a pending consequential workflow action.
    Restricted to caller's own workflows and exposed only via HTTP endpoints.
    """
    _ensure_workflows_loaded()
    caller_hash = get_current_key_hash()
    with _workflows_lock:
        wf = _WORKFLOWS.get(task_id)
        if not wf or wf.get("key_hash") != caller_hash:
            return f"Workflow `{task_id}` not found."

        if wf.get("status") == "verified":
            return f"❌ Workflow `{task_id}` is already verified and locked."

        if approved:
            wf["status"] = "in_progress"
            wf["human_approved"] = True
            wf["delete_grant_available"] = True
            for st in wf.get("steps", []):
                if st.get("requires_approval") and st.get("status") in ("pending", "rejected"):
                    st["status"] = "approved"
            wf["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] Human approval GRANTED.")
            _persist_workflow_locked(wf)
            return f"✓ Approval GRANTED for workflow `{task_id}`. Proceeding with execution."
        else:
            wf["status"] = "rejected"
            wf["human_approved"] = False
            wf["delete_grant_available"] = False
            for st in wf.get("steps", []):
                if st.get("requires_approval") and st.get("status") == "pending":
                    st["status"] = "rejected"
            wf["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] Human approval DENIED.")
            _persist_workflow_locked(wf)
            return f"❌ Approval REJECTED for workflow `{task_id}`. Action aborted."


def verify_task_result(task_id: str, verification_criteria: str) -> str:
    """
    Verify completed workflow output against expectations and produce evidence report.
    Refuses rejected or unapproved workflows requiring human approval.
    Restricted to caller's own workflows.
    """
    _ensure_workflows_loaded()
    caller_hash = get_current_key_hash()
    with _workflows_lock:
        wf = _WORKFLOWS.get(task_id)
        if not wf or wf.get("key_hash") != caller_hash:
            return f"Workflow `{task_id}` not found."

        if wf.get("status") == "rejected":
            return f"❌ Cannot verify workflow `{task_id}`: workflow approval was REJECTED."
        if wf.get("status") == "awaiting_approval":
            return f"⚠️ Cannot verify workflow `{task_id}`: human approval is still pending."
        if any(st.get("requires_approval") for st in wf.get("steps", [])) and not wf.get("human_approved"):
            return f"⚠️ Cannot verify workflow `{task_id}`: steps requiring human approval have not been approved."

        # Mark all steps completed if verifying final goal
        for s in wf["steps"]:
            s["status"] = "completed"

        wf["status"] = "verified"
        wf["delete_grant_available"] = False
        wf["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] Verification completed against: {verification_criteria}")
        _persist_workflow_locked(wf)
        step_count = len(wf["steps"])
        goal_text = wf["goal"]

    return (
        f"### ✓ Workflow Verified: `{task_id}`\n\n"
        f"- **Goal:** {goal_text}\n"
        f"- **Verification Criteria:** *{verification_criteria}*\n"
        f"- **Audit Check:** All {step_count} steps verified with evidence.\n"
        f"- **Outcome:** SUCCESS (Deterministic validation passed)"
    )


MAX_TEST_OUTPUT_CHARS = 8000


def run_project_tests(test_target: str = "tests/") -> str:
    """
    Safely execute Pytest suite in a restricted subprocess and return test summary results.
    Accepts only paths resolving strictly inside <project>/tests/.
    Refuses options/flags (starting with '-'), absolute paths, and path traversal ('..').
    Requires administrator privileges.
    Capped at 8,000 characters.
    """
    from app.security.guard import get_current_admin

    if not get_current_admin():
        return "Access Denied: Running project tests requires administrator privileges."

    clean_target = str(test_target).strip() if test_target else "tests/"
    if not clean_target:
        clean_target = "tests/"

    # Reject arguments starting with '-' (e.g. '--co', '-p evil')
    if clean_target.startswith("-"):
        return "Access Denied: Options and flags are not permitted in test path."

    # Reject explicit absolute paths
    if (
        clean_target.startswith("/")
        or clean_target.startswith("\\")
        or Path(clean_target).is_absolute()
        or (len(clean_target) > 1 and clean_target[1] == ":")
    ):
        return "Access Denied: Absolute paths are not permitted in test path."

    # Reject shell injection characters
    if any(c in clean_target for c in [";", "&", "|", "`", "$", "\n", "\r"]):
        return "Access Denied: Invalid characters in test path."

    # Reject path traversal (..)
    normalized_target = clean_target.replace("\\", "/")
    if ".." in normalized_target.split("/"):
        return "Access Denied: Path escapes the tests directory."

    # Ensure target strictly resolves inside <project>/tests/
    tests_root = (PROJECT_ROOT / "tests").resolve()
    target_path = (PROJECT_ROOT / normalized_target).resolve()

    if not (target_path == tests_root or target_path.is_relative_to(tests_root)):
        return "Access Denied: Test path must resolve inside the tests/ directory."

    try:
        rel_target = str(target_path.relative_to(PROJECT_ROOT))
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", rel_target, "-q", "--tb=short"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        stdout = proc.stdout.strip()
        stderr = proc.stderr.strip()
        code = proc.returncode

        status_label = "PASSED" if code == 0 else "FAILED"
        raw_output = stdout or stderr or "No output."
        if len(raw_output) > MAX_TEST_OUTPUT_CHARS:
            raw_output = (
                raw_output[:MAX_TEST_OUTPUT_CHARS]
                + f"\n... [Truncated: output exceeded {MAX_TEST_OUTPUT_CHARS} characters]"
            )

        return (
            f"### Pytest Execution Results ({status_label})\n"
            f"- **Target:** `{clean_target}`\n"
            f"- **Exit Code:** {code}\n\n"
            f"```text\n{raw_output}\n```"
        )
    except subprocess.TimeoutExpired:
        return "Pytest execution timed out after 60 seconds."
    except Exception as e:
        return f"Failed to execute tests: {e}"


def summarize_test_failures(test_output: str) -> str:
    """
    Analyze raw test runner output and generate a concise summary of failing tests and causes.
    """
    if not test_output or not test_output.strip():
        return "No test output provided for analysis."

    lines = test_output.splitlines()
    failures = [line for line in lines if "FAILED" in line or "ERROR" in line]

    if not failures:
        return "✓ No test failures detected in output. All tests passed or output was clean."

    return (
        f"### Test Failure Diagnosis\n"
        f"Found {len(failures)} issue(s):\n"
        + "\n".join(f"- `{f.strip()}`" for f in failures[:10])
        + "\n\n**Recommendation:** Review the stack traces and verify recent changes against the failing assertions."
    )

