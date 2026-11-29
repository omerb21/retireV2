"""Focused source-capacity and professional-authority regression for 415."""

from decimal import Decimal

from app.services.scenario_financial_evidence_service import _planned_component_capacity
from app.services.m12_draft_report_service import attach_unified_financial_evidence
from app.services.scenario_draft_service import DraftError
import pytest


def test_planned_allocations_consume_shared_source_once_without_cash_authority():
    key = ("product-1", "component-1")
    evidence = _planned_component_capacity(
        {key: Decimal("100000.00")},
        {key: Decimal("70000.00")},
    )
    assert evidence == [{
        "product_id": "product-1", "component_id": "component-1",
        "capacity_ils": "100000.00",
        "planned_allocations_total_ils": "70000.00",
        "unallocated_source_capacity_ils": "30000.00",
        "capacity_state": "WITHIN_SOURCE_CAPACITY",
        "amount_kind": "HYPOTHETICAL_UNALLOCATED_SOURCE_NOT_CASH",
        "actual_payment_ils": None,
        "verified_withdrawable_ils": None,
    }]


def test_overallocated_component_never_returns_negative_spendable_capital():
    key = ("product-1", "component-1")
    evidence = _planned_component_capacity(
        {key: Decimal("5000")}, {key: Decimal("6000")},
    )[0]
    assert evidence["capacity_state"] == "BLOCKED_OVERALLOCATED"
    assert evidence["unallocated_source_capacity_ils"] is None
    assert evidence["actual_payment_ils"] is None
    assert evidence["verified_withdrawable_ils"] is None


def test_source_ledger_is_deterministic_without_mutating_original_balances():
    balances = {("z", "2"): Decimal("40"), ("a", "1"): Decimal("20")}
    allocated = {("z", "2"): Decimal("10"), ("a", "1"): Decimal("20")}
    before = (balances.copy(), allocated.copy())
    result = _planned_component_capacity(balances, allocated)
    assert [row["component_id"] for row in result] == ["1", "2"]
    assert [row["unallocated_source_capacity_ils"] for row in result] == ["0.00", "30.00"]
    assert before == (balances, allocated)


def _draft_and_bound():
    identity = {"client_id": 7, "scenario_id": "scenario-7",
                "scenario_version": 3, "scenario_status": "draft"}
    draft = {
        "draft": True, "warnings": [], "calculation_traceability": "not_established",
        "preferred": {"version_at_selection": 3, "outdated": False},
        "scenarios": [{"scenario_id": "scenario-7", "version": 3, "preferred": True}],
    }
    names = ("pension_gross", "capital", "severance", "fixation_tax",
             "monthly_cashflow", "scenario_comparison")
    bound = {
        "schema_version": "UNIFIED_RETIREMENT_SCENARIO_ENGINE_BINDINGS_V1",
        "identity": identity,
        "base": {"schema_version": "UNIFIED_RETIREMENT_SCENARIO_RESULT_V1",
                 "identity": identity},
        "result_fingerprint": "a" * 64,
        "domain_results": {
            name: {"state": "BLOCKED", "result": None,
                   "result_fingerprint": None, "professional_authority": False,
                   "blockers": ["PROFESSIONAL_EVIDENCE_MISSING"]}
            for name in names
        },
        "net_income": {"state": "BLOCKED", "result": None,
                       "blockers": ["NET_TAX_EXECUTION_NOT_AUTHORIZED"]},
    }
    return draft, bound


def test_m12_keeps_valid_gross_result_and_blocks_unavailable_tax():
    draft, bound = _draft_and_bound()
    bound["domain_results"]["pension_gross"] = {
        "state": "NONBINDING_ESTIMATE", "result": {"amount": "350.00"},
        "result_fingerprint": "b" * 64, "professional_authority": False,
        "producer_contract": "STAGE6_PENSION_DECISION_AGGREGATE_V1", "blockers": [],
    }
    report = attach_unified_financial_evidence(draft, bound)
    assert report["unified_financial_results"]["domains"]["pension_gross"]["result"]["amount"] == "350.00"
    assert report["unified_financial_results"]["net_income"]["result"] is None
    assert report["draft"] and draft["calculation_traceability"] == "not_established"
    bound["domain_results"]["pension_gross"]["result"]["amount"] = "999.00"
    assert report["unified_financial_results"]["domains"]["pension_gross"]["result"]["amount"] == "350.00"


def test_m12_rejects_foreign_severance_planning_evidence():
    draft, bound = _draft_and_bound()
    bound["domain_results"]["severance"]["planning"] = {
        "client_id": 8, "scenario_id": "scenario-7", "scenario_version": 3,
        "execution_allowed": False, "choices": [],
    }
    with pytest.raises(DraftError, match="M12_SEVERANCE_PLANNING_IDENTITY_INVALID"):
        attach_unified_financial_evidence(draft, bound)


@pytest.mark.parametrize("mutation", [
    lambda d, b: d["preferred"].update(outdated=True),
    lambda d, b: d["scenarios"][0].update(version=2),
    lambda d, b: d["scenarios"][0].update(scenario_id="foreign"),
    lambda d, b: b["domain_results"]["capital"].update(state="AUTHORITATIVE_RESULT"),
    lambda d, b: b["domain_results"]["capital"].update(result={"amount": "1"}),
    lambda d, b: b["domain_results"]["capital"].update(professional_authority=True),
])
def test_m12_rejects_untrusted_or_stale_unified_domains(mutation):
    draft, bound = _draft_and_bound()
    mutation(draft, bound)
    with pytest.raises(DraftError):
        attach_unified_financial_evidence(draft, bound)
