"""
Reports API Router
Generate and download PDF/HTML/Excel reports for completed backtests.
"""
import os
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional

from app.services.report_generator import ReportGenerator
from app.core.config import settings

router = APIRouter()
generator = ReportGenerator(settings.REPORTS_DIR)


class ReportRequest(BaseModel):
    backtest_id: str
    format: str = "html"   # html | excel
    strategy_name: Optional[str] = "Strategy"


@router.post("/generate")
async def generate_report(req: ReportRequest):
    """Generate a report for a completed backtest."""
    from celery.result import AsyncResult
    from app.celery_app import celery_app

    result_obj = AsyncResult(req.backtest_id, app=celery_app)
    if result_obj.state != "SUCCESS":
        raise HTTPException(status_code=202, detail={
            "message": f"Backtest not complete (state: {result_obj.state})"
        })

    result = result_obj.result or {}
    if result.get("status") == "failed":
        raise HTTPException(status_code=422, detail={"error": result.get("error")})

    try:
        if req.format == "html":
            path = generator.generate_html(req.backtest_id, result, req.strategy_name)
            media_type = "text/html"
            filename = f"backtest_{req.backtest_id[:8]}_report.html"
        elif req.format == "excel":
            path = generator.generate_excel(req.backtest_id, result, req.strategy_name)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"backtest_{req.backtest_id[:8]}_report.xlsx"
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported format: {req.format}")

        return FileResponse(path=path, media_type=media_type,
                            filename=filename, headers={"Content-Disposition": f"attachment; filename={filename}"})

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
