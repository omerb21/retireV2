import pytest

from app.services.m12_fixation_summary import _amount, fixation_display


CURRENT = "c" * 64
IDENTITY = {"client_id": 7, "scenario_id": "selected", "scenario_version": 2}


def domain(**updates):
    result = {**IDENTITY, "result_kind": "SIMULATION_NOT_TAX_AUTHORITY_APPROVAL",
              "manifest_fingerprint": CURRENT, **updates}
    result["fixation_result"] = {"status": "success", "monthly_cap": 9430,
        "monthly_exempt_pension": 5422.25, "remaining_exempt_capital": 976005,
        "pension_exemption_percentage": 0.57, **updates.get("native", {})}
    return {"result": result, "state": "NONBINDING_TAX_SIMULATION"}


def test_summary_preserves_ils_and_uses_exact_display_precision():
    source = domain()
    assert fixation_display(source, IDENTITY, CURRENT) == {
        "monthly_exemption_ceiling_ils": "5422.25",
        "remaining_exempt_capital_ils": "976005", "exemption_rate_percent": "57.5",
    }
    assert source["result"]["fixation_result"]["pension_exemption_percentage"] == .57


@pytest.mark.parametrize("changes", [
    {"client_id": 8}, {"scenario_id": "foreign"}, {"scenario_version": 1},
    {"manifest_fingerprint": "d" * 64}, {"result_kind": "UNKNOWN"},
    {"native": {"status": "validation_failed"}},
    {"native": {"monthly_cap": 0}}, {"native": {"monthly_exempt_pension": None}},
    {"native": {"monthly_exempt_pension": "NaN"}},
    {"native": {"monthly_exempt_pension": 9431}},
    {"native": {"remaining_exempt_capital": None}},
])
def test_no_rate_for_unmatched_or_unusable_financial_result(changes):
    assert fixation_display(domain(**changes), IDENTITY, CURRENT) is None


def test_uncomputed_amount_remains_missing_and_actual_zero_preserved():
    assert fixation_display({"state": "BLOCKED", "result": None}, IDENTITY, CURRENT) is None
    assert fixation_display(domain(native={"monthly_exempt_pension": 0}), IDENTITY, CURRENT)[
        "exemption_rate_percent"] == "0"


@pytest.mark.parametrize(("kind", "authority", "expected"), [
    ("manual", {"authority_kind":"entered_monthly_amount", "amount":"6000.00"}, "6000.00"),
    ("manual", {"authority_kind":"manual_balance_ratio", "numerator":1256100, "denominator":209.35}, "6000.00"),
    ("manual", {"authority_kind":"entered_monthly_amount", "amount":None}, None),
    ("manual", {"authority_kind":"entered_monthly_amount", "amount":0}, None),
    ("conversion", {"authority_kind":"persisted_conversion_ratio", "numerator":1256100, "denominator":209.35}, "6000.00"),
    ("conversion", {"authority_kind":"persisted_conversion_ratio", "numerator":1256100, "denominator":0}, None),
    ("manual", {"authority_kind":"manual_balance_ratio", "numerator":1000, "denominator":"1E-70"}, None),
    ("conversion", {"authority_kind":"entered_monthly_amount", "amount":"6000.00"}, None),
])
def test_saved_amounts_use_only_canonical_amount_authority(kind, authority, expected):
    assert _amount(authority, kind) == expected


def test_only_exact_alias_of_visible_pension_with_an_amount_is_suppressed(monkeypatch):
    from app.services import m12_fixation_summary as service

    def pension(id_, amount):
        return {"source_id": f"manual:{id_}", "kind": "manual", "lifecycle_status": "current",
                "amount_authority": {"authority_kind": "entered_monthly_amount", "amount": amount}}

    def alias(id_, canonical, **changes):
        return {"source_id": f"income:{id_}", "canonical_source_id": f"manual:{canonical}",
                "inclusion_state": "excluded", "reason": "same_canonical_pension"} | changes

    monkeypatch.setattr(service, "_snapshot", lambda *_a, **_kw: {
        "pension_sources": [pension("visible", "600"), pension("missing", None)]})
    monkeypatch.setattr(service, "derive", lambda *_a: {"excluded_sources": [
        alias(1, "visible"), alias(2, "visible", inclusion_state="unresolved"),
        alias(3, "missing"), alias(4, "reversed"), alias(5, "visible", reason="other")]})
    summary, aliases = service.saved_pension_summary(None, 7)
    assert aliases == {"income:1"}
    assert [p["monthly_amount_ils"] for p in summary["saved_pensions"]] == ["600.00", None]
    assert not any("source_id" in p for p in summary["saved_pensions"])

    def unavailable(*_a):
        raise service.PensionProductError("SOURCE_STRUCTURE_INVALID", "Unavailable", 409)

    monkeypatch.setattr(service, "derive", unavailable)
    assert service.saved_pension_summary(None, 7) == (summary, frozenset())
