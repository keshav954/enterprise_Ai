"""
REST API Routes for AI Data Analyst & Reporting.
Supports inspecting datasets, generating calculations, and retrieving reports/charts.
"""
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.security.guard import heavy_rate_limiter, rate_limiter, verify_admin_key, verify_api_token
from app.services.ml_service import get_model_info, predict_delay, train_delay_model
from app.services.user_excel_service import record_request_user_data
from app.tools.data_tools import (
    _resolve_data_path,
    analyze_csv_file,
    analyze_excel_file,
    calculate_data_summary,
    get_charts_dir,
    get_reports_dir,
)
from app.tools.workspace_tools import get_workspace_dir, set_current_key_hash

router = APIRouter(prefix="/analytics", tags=["Analytics & Data Intelligence"])


class AnalyzeRequest(BaseModel):
    filename: str = Field(..., description="Name of the CSV or Excel file in workspace")


class CalculateRequest(BaseModel):
    filename: str = Field(..., description="CSV file name")
    group_by: str = Field(..., description="Column to group by")
    metric_column: str = Field(..., description="Numeric column to aggregate")
    operation: str = Field("sum", description="Operation: sum, mean, min, max, count, std")


class TrainModelRequest(BaseModel):
    dataset_filename: Optional[str] = Field(
        None,
        max_length=255,
        description="Optional CSV filename inside workspace; defaults to samples/datasets/operations_tasks_history.csv",
    )
    target_column: str = Field("Days_Delayed", min_length=1, max_length=64, description="Target numeric column to predict")


class PredictDelayRequest(BaseModel):
    department: str = Field(..., min_length=1, max_length=64, description="Department (e.g. Engineering, Operations, Security)")
    priority: str = Field("Medium", min_length=1, max_length=32, description="Priority: Low, Medium, High, Critical")
    budget: float = Field(..., ge=0, description="Task budget in USD")
    estimated_hours: float = Field(40.0, gt=0, description="Estimated effort in hours")
    team_size: int = Field(3, ge=1, description="Assigned team size")
    dependencies_count: int = Field(1, ge=0, description="Number of upstream dependencies")
    complexity_score: float = Field(5.0, ge=1.0, le=10.0, description="Task complexity (1-10)")
    completion_pct: float = Field(0.0, ge=0.0, le=100.0, description="Current completion percentage (0-100)")


@router.get("/datasets", dependencies=[Depends(rate_limiter)])
def list_datasets(request: Request = None):
    """List all CSV and Excel datasets available in workspace."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    ws = get_workspace_dir()
    resolved_ws = ws.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    datasets = []
    for f in sorted(ws.iterdir()):
        if f.is_symlink() or not f.is_file() or f.suffix.lower() not in {".csv", ".xlsx", ".xls"}:
            continue
        if not f.resolve().is_relative_to(resolved_ws):
            continue
        stat = f.stat()
        datasets.append({
            "filename": f.name,
            "size_bytes": stat.st_size,
            "type": f.suffix.lstrip(".").upper(),
            "last_modified": stat.st_mtime,
        })
    return {"total": len(datasets), "datasets": datasets}


@router.post("/analyze", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def analyze_dataset(req: AnalyzeRequest, request: Request = None):
    """Run exploratory data analysis on a specified workspace dataset."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
    suffix = Path(req.filename).suffix.lower()
    if suffix == ".csv":
        result = analyze_csv_file(req.filename)
    elif suffix in [".xlsx", ".xls"]:
        result = analyze_excel_file(req.filename)
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{suffix}'. Supported: .csv, .xlsx, .xls",
        )
    if result.startswith(("File '", "Excel file '")) and "not found" in result:
        raise HTTPException(status_code=404, detail=result)
    if (
        result.startswith(("Error reading ", "Sheet '"))
        or "contains no worksheets." in result
    ):
        raise HTTPException(status_code=400, detail=result)
    record_request_user_data(request, f"Analyze dataset: {req.filename}")
    return {"filename": req.filename, "analysis": result}


@router.post("/calculate", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def calculate_metric(req: CalculateRequest, request: Request = None):
    """Calculate deterministic summary statistics (Pandas aggregation) on dataset."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
    result = calculate_data_summary(
        filename=req.filename,
        group_by_column=req.group_by,
        metric_column=req.metric_column,
        agg_func=req.operation,
    )
    if result.startswith("File '") and "not found" in result:
        raise HTTPException(status_code=404, detail=result)
    if (
        "not found. Available:" in result
        or result.startswith(("Invalid aggregation function", "Error loading dataset:", "Aggregation failed:"))
    ):
        raise HTTPException(status_code=400, detail=result)
    return {"filename": req.filename, "result": result}


@router.get("/reports", dependencies=[Depends(rate_limiter)])
def list_reports(request: Request = None):
    """List all generated reports and charts scoped to the caller."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    reports_dir = get_reports_dir()
    charts_dir = get_charts_dir()

    resolved_reports = reports_dir.resolve()
    resolved_charts = charts_dir.resolve()
    reports = []
    for f in sorted(reports_dir.glob("*.md")):
        if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(resolved_reports):
            continue
        reports.append({
            "name": f.name,
            "type": "markdown",
            "size_bytes": f.stat().st_size,
            "url": f"/analytics/reports/{f.name}",
        })

    charts = []
    for f in sorted(charts_dir.glob("*.html")):
        if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(resolved_charts):
            continue
        charts.append({
            "name": f.name,
            "type": "html_chart",
            "size_bytes": f.stat().st_size,
            "url": f"/analytics/charts/{f.name}",
        })

    return {
        "total_reports": len(reports),
        "total_charts": len(charts),
        "reports": reports,
        "charts": charts,
    }


def _resolve_tenant_artifact(base_dir: Path, filename: str) -> Path:
    """Resolve a filename strictly as an existing file inside base_dir, or raise 404."""
    clean_name = str(filename or "").strip()
    if not clean_name or "/" in clean_name or "\\" in clean_name or ".." in clean_name:
        raise HTTPException(status_code=404, detail=f"Artifact '{filename}' not found.")
    resolved_base = base_dir.resolve()
    target = (resolved_base / clean_name).resolve()
    if not target.is_relative_to(resolved_base) or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Artifact '{filename}' not found.")
    return target


@router.get("/reports/{filename}", dependencies=[Depends(rate_limiter)])
def get_report(filename: str, request: Request = None):
    """View or download a generated Markdown report scoped to the caller."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
    target = _resolve_tenant_artifact(get_reports_dir(), filename)
    return FileResponse(str(target), media_type="text/markdown")


@router.get("/charts/{filename}", dependencies=[Depends(rate_limiter)])
def get_chart(filename: str, request: Request = None):
    """View an interactive Plotly chart scoped to the caller with strict CSP sandbox."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)
    target = _resolve_tenant_artifact(get_charts_dir(), filename)
    return FileResponse(
        str(target),
        media_type="text/html",
        headers={
            "Content-Security-Policy": (
                "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; img-src data:;"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/model-info", dependencies=[Depends(rate_limiter)])
def model_info():
    """Return status, schema, and evaluation metrics of the trained task-delay ML model."""
    return get_model_info()


@router.post("/train", dependencies=[Depends(verify_admin_key), Depends(heavy_rate_limiter)])
def train_model_endpoint(req: TrainModelRequest = TrainModelRequest(), request: Request = None):
    """Train or retrain the task-delay predictive ML model (Admin only)."""
    if request:
        key_hash = getattr(request.state, "key_hash", None)
        if key_hash:
            set_current_key_hash(key_hash)

    dataset_path = None
    if req.dataset_filename:
        dataset_path = _resolve_data_path(req.dataset_filename)
        if not dataset_path:
            raise HTTPException(
                status_code=404,
                detail=f"Dataset '{req.dataset_filename}' not found in workspace.",
            )

    try:
        res = train_delay_model(dataset_path=dataset_path, target_col=req.target_column)
        record_request_user_data(request, f"Trained ML model: {req.dataset_filename or 'operations_tasks_history.csv'}")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/predict-delay", dependencies=[Depends(verify_api_token), Depends(rate_limiter)])
def predict_delay_endpoint(req: PredictDelayRequest, request: Request = None):
    """Predict schedule delay (days) and risk tier using the trained ML model."""
    try:
        res = predict_delay(
            department=req.department,
            priority=req.priority,
            budget=req.budget,
            estimated_hours=req.estimated_hours,
            team_size=req.team_size,
            dependencies_count=req.dependencies_count,
            complexity_score=req.complexity_score,
            completion_pct=req.completion_pct,
        )
        record_request_user_data(
            request,
            f"Predict delay: dept={req.department}, priority={req.priority}, budget={req.budget}",
        )
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
