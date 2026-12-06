"""
REST API Routes for AI Data Analyst & Reporting.
Supports inspecting datasets, generating calculations, and retrieving reports/charts.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.security.guard import rate_limiter, verify_api_token
from app.tools.data_tools import (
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
