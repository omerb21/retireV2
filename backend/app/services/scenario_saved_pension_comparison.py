"""Read-only adapter from existing gross pension authority to scenario comparison.

Only explicitly flat payouts are admitted to a monthly series. A target-date
indexed estimate does not authorize repeating that amount in other months.
"""
from sqlalchemy import exists, or_, select
from app.models.canonical_conversion import conversions, pensions
from app.models.canonical_manual_pension_source import CanonicalManualPensionSource as Manual

from app.services import retirement_monthly_income_target_service as target_service
from app.services import retirement_target_date_income_comparison_basis_service as basis_service
from app.services.planning_input_service import derive, fingerprint


def saved_sources(planning: dict, comparison: dict | None, admission: dict | None):
    from app.services.scenario_stage6_monthly_cashflow_service import _money
    basis = {row["source_id"]: row for row in (comparison or {}).get("source_comparisons", [])}
    authority = {row["source_id"]: row for row in (admission or {}).get("source_entries", [])}
    sources = []
    for pension in planning["pension_inputs"]:
        sid = pension["source_id"]
        basis_row = basis.get(sid, {})
        applied = authority.get(sid, {})
        timing = pension["temporal_authority"]
        origin = timing.get("temporal_origin_date")
        start = pension.get("pension_start_date")
        entered = applied.get("native_amount") or {}
        recent = (
            bool(start) and bool(origin)
            and not pension.get("blocking_facts") and pension.get("source_calculation_ready") is True
            and basis_row.get("source_kind") == "PENSION"
            and basis_row.get("admission_state") == applied.get("admission_state") == "INCLUDED"
            and basis_row.get("decision_state") == "CURRENT" and basis_row.get("income_basis") == "GROSS"
            and basis_row.get("income_basis_provenance") == "EXPLICIT_PROFESSIONAL"
            and basis_row.get("price_basis_provenance") == "OWNER_DECISION_OD2"
            and basis_row.get("source_fingerprint") == applied.get("upstream_identity", {}).get("source_fingerprint") == pension["source_fingerprint"]
            and timing.get("temporal_authority_ready") is True
            and timing.get("temporal_authority_kind") == "none"
            and applied.get("native_price_evidence", {}).get("temporal_origin_date") == origin
            and applied.get("native_price_evidence", {}).get("temporal_authority_kind") == "none"
            and applied.get("applicability", {}).get("start_date") == start
            and entered.get("currency") == "ILS" and entered.get("frequency") == "MONTHLY"
            and _money(entered.get("amount"))
        )
        if recent:
            authority_fingerprint = basis_row["source_comparison_fingerprint"]
        else:
            authority_fingerprint = fingerprint({"contract":"STAGE6_SAVED_PENSION_BLOCKED_V1",
                "source":pension["source_fingerprint"], "basis":basis_row.get("source_comparison_fingerprint")})
        sources.append({
            "source_id":sid, "source_kind":"SAVED_PENSION", "decision_id":None, "recurring_income_id":None,
            "label":"קצבה שמורה", "monthly_amount_gross_ils":entered["amount"] if recent else None,
            "income_basis":"GROSS" if recent else None, "price_basis":"STATED_NOMINAL_NO_INDEXATION" if recent else None,
            "start_date":start, "end_date":None, "source_reference_date":origin,
            "authority_fingerprint":authority_fingerprint, "source_state":"READY" if recent else "BLOCKED",
            "blocker_codes":[] if recent else ["STAGE6_CASHFLOW_SAVED_PENSION_AUTHORITY_UNRESOLVED"],
        })
    saved_ids = {row["source_id"] for row in sources}
    # Follow only the existing current canonical identity link. A matching
    # name or amount never proves that a recurring record is a duplicate.
    delegated = {
        row["source_id"] for row in planning.get("excluded_sources", [])
        if row.get("canonical_source_id") in saved_ids
        and row.get("inclusion_state") == "excluded" and row.get("reason") == "same_canonical_pension"
        and basis.get(row["source_id"], {}).get("decision_state") == "NOT_APPLICABLE_DELEGATED"
    }
    return tuple(sources), frozenset(delegated)


def read_projection_in_snapshot(db, client_id):
    """Single producer for standalone, paired and unified monthly readers."""
    target = target_service.assess_in_snapshot(db, client_id)
    basis = None
    auth = {}
    if target.get("target_ready") and target.get("target") is not None:
        try:
            auth = basis_service.assess_with_evidence_in_snapshot(db, {
                "client_id": client_id,
                "expected_planning_calculation_input_fingerprint": target["planning_calculation_input_fingerprint"],
                "expected_retirement_target_date": target["retirement_target_date"],
            })
            candidate = auth["comparison"]
            if candidate.get("classification_complete") and basis_service.public_result_valid(
                candidate, client_id, target["planning_calculation_input_fingerprint"], target["retirement_target_date"],
            ):
                basis = candidate
        except Exception:
            # No inferred gross amount when basis authority is unavailable.
            auth = {}
    planning = auth.get("planning") or derive(db, client_id)
    sources, delegated = saved_sources(planning, basis, auth.get("rtisa") if basis else None)
    return target, basis, sources, delegated


def saved_pension_series_inputs(db, client_id: int):
    """Avoid widening reads for cases with no saved pensions to assemble.

    Both legs of conversion identity are checked. An active orphan must
    reach the canonical validator rather than appear as an empty source list.
    """
    found = db.scalar(select(or_(
        exists().where(Manual.client_id == client_id, Manual.lifecycle_status == "current"),
        exists().where(conversions.c.client_id == client_id, conversions.c.status == "active",
                       conversions.c.destination_type == "pension"),
        exists().where(pensions.c.client_id == client_id, pensions.c.status == "active"),
    )))
    if not found:
        return (), frozenset()
    _, _, sources, delegated = read_projection_in_snapshot(db, client_id)
    return sources, delegated
