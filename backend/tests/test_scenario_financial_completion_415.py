"""Focused source-capacity and professional-authority regression for 415."""

from decimal import Decimal

from app.services.scenario_financial_evidence_service import _planned_component_capacity
from app.services.scenario_unified_engine_binding_service import (
    _planned_withdrawal_scenario, _planning_cashflow_overlay,
)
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


def test_planned_withdrawal_scenario_keeps_source_and_monthly_receipt_separate():
    base = {
        "identity": {"client_id": 7, "scenario_id": "s7", "scenario_version": 4},
        "manifest_fingerprint": "a" * 64, "blockers": [],
        "decisions": [{"decision": {
            "decision_id": "d1", "action": "capital_asset", "product_id": "p1",
            "component_id": "c1", "effective_date": "2026-12-15", "amount": "30000.00",
        }, "source_state": "CURRENT_STRUCTURAL_ONLY", "dependency_fingerprint": "b" * 64}],
    }
    ledger = _planned_component_capacity({("p1", "c1"): Decimal("100000")},
                                         {("p1", "c1"): Decimal("30000")})
    evidence = {"capital": {"facts": {"source_components_consumed_once": ledger}}}
    events = [{"source_kind": "SCENARIO_CAPITAL_DECISION", "decision_id": "d1",
               "event_date": "2026-12-15", "hypothetical_amount_ils": "30000.00",
               "source_fingerprint": "b" * 64}]
    before = (str(base), str(evidence))
    result = _planned_withdrawal_scenario(base, evidence, events,
                                         start_month="2026-12", end_month="2027-01")
    row = result["capital_at_source_reference"][0]
    assert row["source_balance_at_reference_ils"] == "100000.00"
    assert row["planned_withdrawal_ils"] == "30000.00"
    assert row["source_balance_after_all_scenario_allocations_ils"] == "70000.00"
    assert row["future_projected_balance_ils"] is None
    assert result["dated_planning_receipts"][0]["month"] == "2026-12"
    assert result["realized_cashflow_contribution_ils"] is None
    assert before == (str(base), str(evidence))
    stale = {**base, "decisions": [{**base["decisions"][0], "source_state": "BLOCKED_STALE"}]}
    blocked = _planned_withdrawal_scenario(stale, evidence, events,
                                          start_month="2026-12", end_month="2027-01")
    assert blocked["dated_planning_receipts"] == []
    assert blocked["capital_at_source_reference"][0]["planned_withdrawal_ils"] is None


def test_planned_receipt_adds_once_to_existing_gross_without_net_or_payment():
    cashflow = {"state": "NONBINDING_GROSS", "result_fingerprint": "a" * 64,
                "result": {"monthly_rows": [{"month": "2026-12", "gross_income_total_ils": "350.00"},
                                           {"month": "2027-01", "gross_income_total_ils": "350.00"}]}}
    withdrawal = {"scenario_version": 4, "fingerprint": "b" * 64,
                  "dated_planning_receipts": [{"month": "2026-12", "decision_id": "d1",
                                              "planned_receipt_ils": "30000.00"}]}
    result = _planning_cashflow_overlay(cashflow, withdrawal)
    assert result["state"] == "NONBINDING_PLANNING_INFLOW"
    assert result["rows"][0] == {
        "month": "2026-12", "existing_gross_income_ils": "350.00",
        "hypothetical_capital_receipts_ils": "30000.00",
        "total_hypothetical_gross_inflow_ils": "30350.00",
        "actual_capital_receipts_ils": None, "personal_net_ils": None,
    }
    assert result["rows"][1]["total_hypothetical_gross_inflow_ils"] == "350.00"
    withdrawal["dated_planning_receipts"].append(withdrawal["dated_planning_receipts"][0])
    assert _planning_cashflow_overlay(cashflow, withdrawal)["state"] == "BLOCKED"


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


def test_m12_includes_only_same_scenario_planning_receipts():
    draft, bound = _draft_and_bound()
    bound["base"]["manifest_fingerprint"] = "f" * 64
    bound["hypothetical_withdrawal_simulation"] = {
        "client_id": 7, "scenario_id": "scenario-7", "scenario_version": 3,
        "manifest_fingerprint": "f" * 64, "execution_allowed": False,
        "capital_at_source_reference": [{"decision_id": "d1",
                                         "source_balance_after_all_scenario_allocations_ils": "70000.00"}],
    }
    bound["planning_cashflow_overlay"] = {
        "state": "NONBINDING_PLANNING_INFLOW", "rows": [{"month": "2026-12",
        "existing_gross_income_ils": "350.00", "hypothetical_capital_receipts_ils": "30000.00",
        "total_hypothetical_gross_inflow_ils": "30350.00"}],
    }
    result = attach_unified_financial_evidence(draft, bound)
    assert result["unified_financial_results"]["planning_cashflow_overlay"]["rows"][0][
        "total_hypothetical_gross_inflow_ils"] == "30350.00"
    bound["hypothetical_withdrawal_simulation"]["scenario_id"] = "foreign"
    with pytest.raises(DraftError, match="M12_WITHDRAWAL_SIMULATION_IDENTITY_INVALID"):
        attach_unified_financial_evidence(draft, bound)


def test_m12_rejects_foreign_severance_planning_evidence():
    draft, bound = _draft_and_bound()
    bound["domain_results"]["severance"]["planning"] = {
        "client_id": 8, "scenario_id": "scenario-7", "scenario_version": 3,
        "execution_allowed": False, "choices": [],
    }
    with pytest.raises(DraftError, match="M12_SEVERANCE_PLANNING_IDENTITY_INVALID"):
        attach_unified_financial_evidence(draft, bound)


def test_fixation_uses_existing_admission_and_native_engine_without_promoting_net(monkeypatch):
    from types import SimpleNamespace
    from app.services.scenario_unified_engine_binding_service import _fixation_simulation
    from app.services import scenario_fixation_admission_preparation_service as prep
    from app.services import scenario_fixation_admission_eligibility_service as elig
    from app.services import scenario_fixation_admission_review_service as review
    from app.services import fixation_service

    snapshot = {"readiness_fingerprint": "a" * 64}
    base = {"identity": {"client_id": 7, "scenario_id": "s7",
                         "scenario_version": 3},
            "manifest_fingerprint": "b" * 64, "blockers": []}
    monkeypatch.setattr(prep, "prepare", lambda *args, **kwargs: {
        "state": "PREPARED", "candidate": {"existing": "candidate"},
        "preparation_fingerprint": "c" * 64,
    })
    monkeypatch.setattr(elig, "assess", lambda *args, **kwargs: {
        "state": "ELIGIBLE_FOR_ADMISSION_REVIEW",
        "eligibility_fingerprint": "d" * 64,
    })
    monkeypatch.setattr(review, "review", lambda *args, **kwargs: {
        "state": "ADMITTED_FOR_REVIEW", "admission_review_fingerprint": "e" * 64,
    })
    observed = {}
    def native(candidate, **kwargs):
        observed.update(kwargs)
        assert candidate == {"existing": "candidate"}
        return SimpleNamespace(
            status="success", model_dump=lambda mode: {
                "status": "success", "monthly_exempt_pension": 2800.0,
            },
        )
    monkeypatch.setattr(fixation_service, "calculate_fixation_payload", native)
    result = _fixation_simulation(object(), base, snapshot)
    assert result["state"] == "NONBINDING_TAX_SIMULATION"
    assert result["result"]["fixation_result"]["monthly_exempt_pension"] == 2800.0
    assert result["result"]["net_income_ils"] is None
    assert result["result"]["tax_authority_approval"] is None
    assert observed["client_id"] == 7
    assert observed["use_persisted_grants"] is False
    assert observed["cbs_calculator"] is review._external_validation_forbidden


def test_fixation_missing_professional_input_never_invokes_tax_engine(monkeypatch):
    from app.services.scenario_unified_engine_binding_service import _fixation_simulation
    from app.services import scenario_fixation_admission_preparation_service as prep
    from app.services import fixation_service
    monkeypatch.setattr(prep, "prepare", lambda *args, **kwargs: {
        "state": "INCOMPLETE", "candidate": None,
        "incomplete_reasons": ["FIXATION_PREPARATION_ELIGIBILITY_MISSING"],
        "blockers": [],
    })
    def forbidden(*args, **kwargs):
        raise AssertionError("native tax engine must not execute")
    monkeypatch.setattr(fixation_service, "calculate_fixation_payload", forbidden)
    result = _fixation_simulation(None, {
        "identity": {"client_id": 7, "scenario_id": "s7", "scenario_version": 3},
        "blockers": [],
    }, {"readiness_fingerprint": "a" * 64})
    assert result["state"] == "BLOCKED"
    assert result["result"] is None
    assert result["blockers"] == ["FIXATION_PREPARATION_ELIGIBILITY_MISSING"]


def test_severance_planned_withdrawal_reduces_hypothetical_balance_once():
    from app.services.scenario_unified_engine_binding_service import _severance_planning_domain
    identity = {"client_id": 7, "scenario_id": "s7", "scenario_version": 4}
    base = {"identity": identity, "decisions": [{
        "decision": {"component_id": "comp-a", "amount": "2000.00"},
    }]}
    choice = {
        **identity, "current_scenario_version": 4,
        "source_kind": "pension_component", "source_id": "comp-a",
        "source_fingerprint": "a" * 64,
        "choice": "PLANNED_WITHDRAWAL", "planned_amount_ils": "3000.00",
        "saved_from_scenario_version": 4, "state": "DRAFT_ONLY",
        "execution_allowed": False, "professional_authority": False,
        "actual_paid_amount_ils": None, "future_payable_amount_ils": None,
        "exempt_amount_ils": None, "net_amount_ils": None,
    }
    evidence = {**identity, "domain": "severance",
                "authority_state": "FACTUAL_EVIDENCE_ONLY",
                "evidence_fingerprint": "b" * 64, "blockers": [],
                "facts": {
                    "scenario_planning_choices": {
                        **identity, "authority_state": "DRAFT_ONLY",
                        "execution_allowed": False, "choices": [choice],
                    },
                    "pension_severance_component_candidates": [{
                        "component_id": "comp-a", "reported_balance_ils": "10000.00",
                    }],
                }}
    domain = _severance_planning_domain(base, evidence)
    row = domain["planning"]["choices"][0]
    assert row["hypothetical_source_remaining_ils"] == "5000.00"
    assert row["hypothetical_planned_withdrawal_ils"] == "3000.00"
    assert row["actual_payment_ils"] is None
    assert row["tax_due_ils"] is None
    assert domain["state"] == "BLOCKED"


def test_cashflow_planned_events_are_not_paid_or_duplicated_in_gross():
    from app.services.scenario_unified_engine_binding_service import _planned_cashflow_events
    base = {"decisions": [{
        "decision": {"action": "capital_asset", "decision_id": "d1",
                     "amount": "2000.00", "effective_date": "2030-01-01"},
        "source_state": "CURRENT_STRUCTURAL_ONLY",
        "dependency_fingerprint": "a" * 64,
    }]}
    domains = {"severance": {"planning": {"choices": [{
        "choice": "PLANNED_WITHDRAWAL", "source_id": "g1",
        "source_fingerprint": "b" * 64,
        "hypothetical_planned_withdrawal_ils": "3000.00",
    }]}}}
    events = _planned_cashflow_events(base, domains)
    assert len(events) == 2
    assert events[0]["hypothetical_amount_ils"] == "2000.00"
    assert events[1]["event_date"] is None
    assert all(row["cashflow_contribution_ils"] is None for row in events)
    assert all(row["actual_payment_ils"] is None for row in events)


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
