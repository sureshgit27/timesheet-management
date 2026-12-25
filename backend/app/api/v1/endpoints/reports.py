"""Authenticated role-scoped time summaries and approved CSV exports."""
from datetime import date

from fastapi import APIRouter, Response

from app.api.dependencies import CurrentUser, Db
from app.schemas.report import ProjectHoursReport, ReportSummary
from app.services import reports as service

router = APIRouter(prefix="/reports", tags=["Reports"])


@router.get("/summary", response_model=ReportSummary)
def report_summary(db: Db, actor: CurrentUser, from_week: date, to_week: date, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return service.summary(db, actor, from_week, to_week)


@router.get("/approved.csv", response_class=Response)
def export_approved(db: Db, actor: CurrentUser, from_week: date, to_week: date):
    content = service.approved_csv(db, actor, from_week, to_week)
    return Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="approved-timesheets-{from_week}-{to_week}.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/projects", response_model=ProjectHoursReport)
def project_hours(db: Db, actor: CurrentUser, from_week: date, to_week: date, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return service.project_hours(db, actor, from_week, to_week)
