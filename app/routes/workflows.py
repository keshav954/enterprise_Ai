"""
REST API Routes for Agentic Workflows & Human-in-the-Loop Orchestration.
Supports multi-step task planning, status tracking, approval gates, verification,
and developer test execution.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as APIPath
from pydantic import BaseModel, Field, field_validator

from app.security.guard import (
    heavy_rate_limiter,
    is_admin_request,
    rate_limiter,
    set_current_admin,
    verify_admin_key,
    verify_api_token,
)
from app.tools.workflow_tools import (
    approve_task_step,
    create_task_plan,
    get_task_status,
    get_workflow_copy,
    list_workflows_for_caller,
    request_task_approval,
    run_project_tests,
    summarize_test_failures,
    verify_task_result,
)
from app.tools.workspace_tools import get_current_key_hash, set_current_key_hash

router = APIRouter(
    prefix="/workflows",
    tags=["Workflows & Orchestration"],
    dependencies=[Depends(verify_api_token)],
)


TASK_ID_PATTERN = r"^[A-Za-z0-9_-]{3,64}$"


class CreatePlanRequest(BaseModel):
    goal: str = Field(..., min_length=1, max_length=500, description="High-level business or engineering goal")
    proposed_steps: Optional[str] = Field(
        "", max_length=8000, description="Optional newline-separated step list"
    )

    @field_validator("goal")
    @classmethod
    def goal_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Workflow goal must not be empty.")
        return stripped


class ApprovalRequest(BaseModel):
    action_description: str = Field(..., min_length=1, max_length=1000, description="Action description needing human review")

    @field_validator("action_description")
    @classmethod
    def action_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("action_description must not be empty.")
        return stripped


class ApprovalDecisionRequest(BaseModel):
    approved: bool = Field(True, description="True to grant approval, False to reject")


class VerifyRequest(BaseModel):
    verification_criteria: str = Field(..., min_length=1, max_length=1000, description="Criteria to validate against")

    @field_validator("verification_criteria")
    @classmethod
    def criteria_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("verification_criteria must not be empty.")
        return stripped


class TestRunRequest(BaseModel):
    test_target: Optional[str] = Field("tests/", max_length=256, description="Target test directory or file")


class DiagnoseRequest(BaseModel):
    test_output: str = Field(..., min_length=1, max_length=20000, description="Pytest raw stdout/stderr output")

    @field_validator("test_output")
    @classmethod
    def output_must_not_be_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("test_output must not be empty.")
        return value


@router.post("/plan", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def create_plan(req: CreatePlanRequest, request: Request = None):
    """Decompose a goal into verifiable steps with approval gates."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    current_hash = get_current_key_hash()
    task_id, plan = create_task_plan(goal=req.goal, proposed_steps=req.proposed_steps)
    from app.services.user_excel_service import record_request_user_data

    record_request_user_data(request, f"Workflow plan ({task_id}): {req.goal[:140]}")
    return {
        "task_id": task_id,
        "plan": plan,
        "workflow": get_workflow_copy(task_id, current_hash),
    }


@router.get("/tasks", dependencies=[Depends(rate_limiter)])
def list_tasks(request: Request = None):
    """List all tracked workflows and their current status for the caller."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    summaries = list_workflows_for_caller(get_current_key_hash())
    return {"total": len(summaries), "tasks": summaries}


@router.get("/tasks/{task_id}", dependencies=[Depends(rate_limiter)])
def get_task(task_id: str = APIPath(..., pattern=TASK_ID_PATTERN), request: Request = None):
    """Get live details, steps, and audit logs of a workflow."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    wf = get_workflow_copy(task_id, get_current_key_hash())
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{task_id}' not found.")

    status_text = get_task_status(task_id)
    return {
        "task_id": task_id,
        "status_summary": status_text,
        "details": wf,
    }


@router.post("/tasks/{task_id}/approval-request", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def request_approval(req: ApprovalRequest, task_id: str = APIPath(..., pattern=TASK_ID_PATTERN), request: Request = None):
    """Pause a workflow step and request human authorization."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    current_hash = get_current_key_hash()
    if not get_workflow_copy(task_id, current_hash):
        raise HTTPException(status_code=404, detail=f"Workflow '{task_id}' not found.")

    msg = request_task_approval(task_id, req.action_description)
    return {"task_id": task_id, "message": msg, "workflow": get_workflow_copy(task_id, current_hash)}


@router.post("/tasks/{task_id}/approve", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def submit_approval(req: ApprovalDecisionRequest, task_id: str = APIPath(..., pattern=TASK_ID_PATTERN), request: Request = None):
    """Record human approval or rejection for a pending action."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    current_hash = get_current_key_hash()
    if not get_workflow_copy(task_id, current_hash):
        raise HTTPException(status_code=404, detail=f"Workflow '{task_id}' not found.")

    msg = approve_task_step(task_id, req.approved)
    if msg.startswith("❌ Workflow ") and "already verified" in msg:
        raise HTTPException(status_code=409, detail=msg)
    return {"task_id": task_id, "approved": req.approved, "message": msg, "workflow": get_workflow_copy(task_id, current_hash)}


@router.post("/tasks/{task_id}/verify", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def verify_workflow(req: VerifyRequest, task_id: str = APIPath(..., pattern=TASK_ID_PATTERN), request: Request = None):
    """Verify workflow outputs against criteria and produce an evidence audit."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    current_hash = get_current_key_hash()
    if not get_workflow_copy(task_id, current_hash):
        raise HTTPException(status_code=404, detail=f"Workflow '{task_id}' not found.")

    msg = verify_task_result(task_id, req.verification_criteria)
    if msg.startswith(("❌ Cannot verify", "⚠️ Cannot verify")):
        raise HTTPException(status_code=409, detail=msg)
    return {"task_id": task_id, "message": msg, "workflow": get_workflow_copy(task_id, current_hash)}


@router.post("/run-tests", dependencies=[Depends(verify_admin_key), Depends(heavy_rate_limiter)])
def trigger_tests(req: TestRunRequest, request: Request = None):
    """Safely execute pytest suite in restricted subprocess (admin only)."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
        set_current_admin(is_admin_request(request))

    result = run_project_tests(test_target=req.test_target or "tests/")
    if result.startswith("Access Denied:"):
        raise HTTPException(status_code=400, detail=result)
    return {"result": result}


@router.post("/diagnose-failures", dependencies=[Depends(rate_limiter)])
def diagnose_output(req: DiagnoseRequest, request: Request = None):
    """Diagnose raw test runner failure outputs."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    summary = summarize_test_failures(req.test_output)
    return {"diagnosis": summary}

