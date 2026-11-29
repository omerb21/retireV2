"""Focused source-capacity and professional-authority regression for 415."""

from decimal import Decimal

from app.services.scenario_financial_evidence_service import _planned_component_capacity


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
