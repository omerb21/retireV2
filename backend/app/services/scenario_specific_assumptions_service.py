"""Optional scenario-specific planning assumptions in existing CAS/revision history.

Explanatory planner choices only. No new calculation inputs or financial authority.
General client assumptions remain stored in the established client fact model.
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.scenario_draft import ScenarioDraftRevision
from app.services.scenario_draft_service import _cas, _revision, _scenario, DraftError


def _previous(db: Session, scenario_id: str) -> list[dict]:
    last = db.scalar(select(ScenarioDraftRevision).where(
        ScenarioDraftRevision.scenario_id == scenario_id,
    ).order_by(ScenarioDraftRevision.version.desc()).limit(1))
    if last is None:
        return []
    return json.loads(last.snapshot_json).get("scenario_specific_assumptions", [])


def read(db: Session, client_id: int, scenario_id: str) -> dict:
    scenario = _scenario(db, client_id, scenario_id)
    return {
        "client_id": client_id, "scenario_id": scenario_id,
        "scenario_version": scenario.version,
        "assumptions": _previous(db, scenario_id),
        "financial_authority": False,
    }


def replace(db: Session, client_id: int, scenario_id: str, expected_version: int,
            assumptions: list[dict], actor: str) -> dict:
    scenario = _scenario(db, client_id, scenario_id)
    if scenario.version != expected_version:
        raise DraftError("SCENARIO_VERSION_CONFLICT", 409)
    _cas(db, scenario, expected_version, actor)
    # These notes do not become engine assumptions automatically.
    # The immutable revision retains their exact historical version.
    _revision(db, scenario, "replace_assumptions", actor,
              audit_extra={"scenario_specific_assumptions": assumptions,
                           "assumptions_financial_admission": False})
    db.flush()
    return read(db, client_id, scenario_id)
