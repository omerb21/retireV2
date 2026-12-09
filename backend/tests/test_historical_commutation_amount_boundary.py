"""The unified projection must not infer a tax treatment from a reported payment."""
from decimal import Decimal
from sqlalchemy import select
from app.models.actual_capitalization import ActualCapitalization
from app.models.fixation_run import FixationRun
from app.schemas.scenario_fixation_approval import FixationProfessionalDraftReplace, FixationProfessionalDecision
from app.services import scenario_fixation_admission_preparation_service as prep
from app.services.m12_draft_report_service import attach_unified_financial_evidence
from app.services import scenario_fixation_approval_service as review
from tests.test_scenario_unified_result_real_postgresql import pg16 as pg16_base
from tests.test_scenario_unified_engine_binding_postgresql import (
    pg16, _prepared_fixation_items, _prepared_fixation_sources, _prepared_review, build,
)
import pytest

@pytest.mark.parametrize("decision", ["include", "exclude"])
def test_untyped_total_cannot_enter_a_unified_tax_result(pg16, decision):
    factory, _=pg16
    _prepared_fixation_items(factory,grant=False,idf=False)
    with factory.begin() as db:
        db.get(ActualCapitalization,"preparation-cap7").source_label="סכום פטור לפי תיאור"
    # The updated material source is bound to existing fixture decisions, not
    # arranged as a new workflow or a change in persistent review behavior.
    with factory.begin() as db:
        r=review.read(db,7,"a1")
        ready=r["current_readiness"]
        choices=[
            FixationProfessionalDecision.model_validate(
                {**x, "inclusion_decision":decision} if x["group"]=="historical_capitalization" else x)
            for x in r["decisions"]
        ]
        review.save_draft(db,7,"a1",FixationProfessionalDraftReplace(
            expected_approval_version=r["approval_version"],
            expected_scenario_version=ready["scenario_version"],
            expected_manifest_fingerprint=ready["manifest_fingerprint"],
            expected_readiness_fingerprint=ready["readiness_fingerprint"],
            decisions=choices,admission_controls=r["admission_controls"],
        ),"trusted-planner")
    with factory() as db:
        row,=prep.prepare(db,7,"a1")["candidate"]["actual_capitalizations"]
    assert Decimal(str(row["amount"]))==72 and "exempt_amount" not in row
    result=build(factory)
    domain=result["domain_results"]["fixation_tax"]
    assert domain["state"]=="BLOCKED",domain
    assert domain["result"] is None
    assert "FIXATION_HISTORICAL_CAPITALIZATION_EXEMPT_AMOUNT_UNAVAILABLE" in domain["blockers"]
    # Pass the exact blocked result from PostgreSQL through the report adapter.
    identity = result["identity"]
    saved_pensions = [{"origin": "manual", "monthly_amount_ils": "6000.00"}]
    report = attach_unified_financial_evidence({
        "preferred": {"outdated": False, "version_at_selection": identity["scenario_version"]},
        "scenarios": [{"preferred": True, "scenario_id": identity["scenario_id"],
                       "version": identity["scenario_version"]}],
        "fixation_summary": {"source_state": "AVAILABLE", "simulation": None,
                             "saved_pensions": saved_pensions},
        "warnings": [],
    }, result)
    assert report["fixation_summary"]["simulation"] is None
    assert report["fixation_summary"]["saved_pensions"] == saved_pensions
    assert report["unified_financial_results"]["domains"]["fixation_tax"]["result"] is None
    with factory() as db:
        assert list(db.scalars(select(FixationRun))) == []

def test_no_historical_payment_keeps_current_calculation(pg16):
    factory, _=pg16
    _prepared_fixation_sources(factory)
    _prepared_review(factory)
    result=build(factory)["domain_results"]["fixation_tax"]
    assert result["state"]=="NONBINDING_TAX_SIMULATION",result
    assert Decimal(str(result["result"]["fixation_result"]["actual_capitalization_impact"]))==0
