"""Authenticated, non-mutating M12-P1 draft preview; no calculations or artifact storage."""
import re

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.security.transport import NO_STORE, error
from app.services.m12_draft_report_service import build_with_unified_financial_evidence
from app.services.m12_draft_pdf import render_pdf
from app.services.planning_input_service import fingerprint
from app.services.scenario_draft_service import DraftError

router = APIRouter(prefix="/api/clients/{client_id}/m12-draft", tags=["m12-draft"])

def _month(request: Request) -> str | None:
    months = request.query_params.getlist("month")
    if not months:
        return None
    if not getattr(request.app.state, "stage6_preview_enabled", False):
        raise DraftError("M12_MONTH_UNAVAILABLE", 404)
    if len(months) != 1 or not re.fullmatch(r"(?!0000)[0-9]{4}-(?:0[1-9]|1[0-2])", months[0]):
        raise DraftError("M12_MONTH_INVALID", 422)
    return months[0]


def _month_display(draft: dict, month: str) -> dict:
    """Project a complete Stage 6 row; never sum or estimate a partial month."""
    domain = (draft.get("unified_financial_results") or {}).get("domains", {}).get("monthly_cashflow", {})
    result = domain.get("result") or {}
    rows = result.get("monthly_rows", [])
    if domain.get("state") == "NONBINDING_GROSS" and len(rows) == 1:
        row = rows[0]
        amount = row.get("gross_income_total_ils")
        if (row.get("month") == month and row.get("cashflow_state") == "COMPLETE"
                and isinstance(amount, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount)):
            return {"month": month, "gross_ils": amount, "state": "COMPLETE"}
    partial = any("PARTIAL_MONTH_PRORATION_UNDEFINED" in item for item in domain.get("blockers", []))
    return {"month": month, "gross_ils": None, "state": "PARTIAL_MONTH" if partial else "UNAVAILABLE"}


def _projection(db: Session, client_id: int, month: str | None) -> dict:
    draft = build_with_unified_financial_evidence(db, client_id, month=month)
    if month is not None:
        draft["gross_month"] = _month_display(draft, month)
        draft["preview_fingerprint"] = fingerprint({k: v for k, v in draft.items() if k != "generated_at"})
    return draft


@router.get("")
def read_draft(request: Request, client_id: int = Path(gt=0),
               db: Session = Depends(get_db)):
    try:
        return JSONResponse(_projection(db, client_id, _month(request)), headers=NO_STORE)
    except DraftError as exc:
        return error(request, exc.status, exc.code)
    finally:
        db.rollback()

@router.get("/pdf")
def download_draft(request: Request, client_id: int = Path(gt=0),
                   db: Session = Depends(get_db)):
    try:
        month = _month(request)
        projection = _projection(db, client_id, month)
        if month is not None and request.query_params.getlist("expected_fingerprint") != [projection["preview_fingerprint"]]:
            raise DraftError("M12_MONTH_PREVIEW_CHANGED", 409)
        payload = render_pdf(projection)
        return Response(payload, media_type="application/pdf", headers={
            **NO_STORE, "Content-Disposition": 'attachment; filename="retirement-draft.pdf"'
        })
    except DraftError as exc:
        return error(request, exc.status, exc.code)
    finally:
        db.rollback()
