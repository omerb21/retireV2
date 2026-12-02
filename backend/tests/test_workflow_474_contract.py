"""Synthetic contract acceptance for directive 474; no production migration."""
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from test_scenario_draft import env
from app.models.client import Client
from app.models.pension_product import PensionProduct, PensionProductComponent
from app.models.scenario_draft import ScenarioDraft, ScenarioDraftDecision, ScenarioDraftRevision


def test_independent_retirement_date_cas_history_and_duplication(env):
    api, factory = env
    with factory.begin() as db:
        db.get(Client, 1).birth_date = date(1960, 1, 2)
    first = api.post("/api/clients/1/scenario-drafts", json={"name": "חלופה א"}).json()
    second = api.post("/api/clients/1/scenario-drafts", json={"name": "חלופה ב"}).json()
    assert first["retirement_date"] is None and second["retirement_date"] is None
    url = lambda item: f"/api/clients/1/scenario-drafts/{item['scenario_id']}/retirement-date"
    saved_a = api.put(url(first), json={"expected_version": 1, "retirement_date": "2027-01-02"})
    saved_b = api.put(url(second), json={"expected_version": 1, "retirement_date": "2030-01-01"})
    assert saved_a.status_code == saved_b.status_code == 200
    assert saved_a.json()["retirement_age"] == 67
    assert saved_b.json()["retirement_age"] == 69
    assert api.get(url(first).removesuffix("/retirement-date")).json()["retirement_date"] == "2027-01-02"
    assert api.put(url(first), json={"expected_version": 1, "retirement_date": "2028-01-02"}).status_code == 409
    assert api.put(f"/api/clients/2/scenario-drafts/{first['scenario_id']}/retirement-date",
                   json={"expected_version": 2, "retirement_date": "2029-01-02"}).status_code == 404
    copy = api.post(url(first).removesuffix("/retirement-date") + "/duplicate",
                    json={"name": "חלופה א מועתקת"})
    assert copy.status_code == 200, copy.text
    assert copy.json()["retirement_date"] == "2027-01-02"
    with factory() as db:
        assert db.get(Client, 1).planned_retirement_date is None
        assert [row.version for row in db.scalars(select(ScenarioDraftRevision).where(
            ScenarioDraftRevision.scenario_id == first["scenario_id"]).order_by(
            ScenarioDraftRevision.version)).all()] == [1, 2]


def test_capitalization_planned_is_not_capital_asset_and_respects_capacity(env):
    api, factory = env
    with factory.begin() as db:
        db.add(PensionProduct(
            product_id="474-product", client_id=1, source_kind="imported",
            source_identity="474-identity", product_name="Fund 474",
            product_type="קרן פנסיה", account_reference="474-account",
            version=1, created_by="test", updated_by="test"))
        db.add(PensionProductComponent(
            component_id="474-component", product_id="474-product",
            component_code="תגמולי_עובד_עד_2000", balance=Decimal("100.00")))
    scenario = api.post("/api/clients/1/scenario-drafts", json={"name":"פיצול"}).json()
    endpoint = f"/api/clients/1/scenario-drafts/{scenario['scenario_id']}"
    def decision(amount, action, date_value):
        return {
            "source_product_id": "474-product", "source_component_id": "474-component",
            "component_code": "תגמולי_עובד_עד_2000", "amount": amount,
            "action": action, "effective_date": date_value,
        }
    rows = [decision("30.00", "capitalization_planned", "2027-01-03"),
            decision("50.00", "pension", "2027-01-04"),
            decision("20.00", "capital_asset", "2027-01-05")]
    saved = api.put(endpoint, json={"expected_version": 1, "name": "פיצול", "decisions": rows})
    assert saved.status_code == 200, saved.text
    assert {row["action"] for row in saved.json()["decisions"]} == {
        "capitalization_planned", "pension", "capital_asset"}
    with factory() as db:
        assert sum(row.amount for row in db.scalars(select(ScenarioDraftDecision).where(
            ScenarioDraftDecision.scenario_id == scenario["scenario_id"]))) == Decimal("100.00")
    invalid = api.put(endpoint, json={
        "expected_version": 2, "name": "פיצול",
        "decisions": rows + [decision("0.01", "capitalization_planned", "2027-01-06")]})
    assert invalid.status_code == 422
    assert api.get(endpoint).json()["version"] == 2


def test_timed_severance_withdrawal_and_combined_capacity(env):
    from app.models.pension_product import SEVERANCE_CODES
    api, factory = env
    code = SEVERANCE_CODES[0]
    with factory.begin() as db:
        db.add(PensionProduct(
            product_id="474-severance", client_id=1, source_kind="imported",
            source_identity="474-severance-source", product_name="Severance fund",
            product_type="קרן פנסיה", account_reference="474-severance-account",
            version=1, created_by="test", updated_by="test"))
        db.add(PensionProductComponent(
            component_id="474-severance-component",
            product_id="474-severance", component_code=code,
            balance=Decimal("100.00")))
        db.get(Client, 1).birth_date = date(1960, 1, 2)
    scenario = api.post("/api/clients/1/scenario-drafts",
                        json={"name": "פיצויים"}).json()
    root = f"/api/clients/1/scenario-drafts/{scenario['scenario_id']}"
    allocations = [{
        "source_product_id": "474-severance",
        "source_component_id": "474-severance-component",
        "component_code": code, "amount": "30.00", "action": "pension",
        "effective_date": "2027-01-03",
    }]
    first = api.put(root, json={
        "name": "פיצויים", "expected_version": 1, "decisions": allocations})
    assert first.status_code == 200, first.text
    choices = [{
        "source_kind": "pension_component",
        "source_id": "474-severance-component",
        "choice": "PLANNED_WITHDRAWAL",
        "planned_amount_ils": "70.00",
        "planned_date": "2027-02-04",
    }]
    missing_date = api.put(root + "/severance-planning", json={
        "expected_version": 2,
        "choices": [{**choices[0], "planned_date": None}]})
    assert missing_date.status_code == 422
    saved = api.put(root + "/severance-planning", json={
        "expected_version": 2, "choices": choices})
    assert saved.status_code == 200, saved.text
    assert saved.json()["choices"][0]["planned_date"] == "2027-02-04"
    assert saved.json()["choices"][0]["state"] == "DRAFT_ONLY"

    # An extra capitalization against the same balance must fail atomically.
    over = api.put(root, json={"name": "פיצויים", "expected_version": 3,
        "decisions": allocations + [{
            **allocations[0], "amount": "0.01",
            "action": "capitalization_planned", "effective_date": "2027-02-04",
        }]})
    assert over.status_code == 422
    assert api.get(root).json()["version"] == 3

    changed = api.put(root + "/retirement-date", json={
        "expected_version": 3, "retirement_date": "2027-01-02"})
    assert changed.status_code == 200, changed.text
    stale = api.get(root + "/severance-planning").json()
    assert stale["choices"][0]["state"] == "BLOCKED_SCENARIO_VERSION_STALE"
    assert stale["choices"][0]["planned_date"] == "2027-02-04"


def test_retirement_date_changes_manifest_fingerprint_without_rewriting_legacy(env):
    from app.services.scenario_input_manifest_service import (
        build_inert_manifest, validate_inert_manifest,
    )
    api, factory = env
    with factory.begin() as db:
        db.get(Client, 1).birth_date = date(1960, 1, 2)
    scenario = api.post("/api/clients/1/scenario-drafts",
                        json={"name": "Fingerprint"}).json()
    with factory() as db:
        legacy = build_inert_manifest(db, 1, scenario["scenario_id"])
        assert "retirement_date" not in legacy
        assert validate_inert_manifest(legacy) == legacy
    changed = api.put(
        f"/api/clients/1/scenario-drafts/{scenario['scenario_id']}/retirement-date",
        json={"expected_version": 1, "retirement_date": "2027-01-02"})
    assert changed.status_code == 200, changed.text
    with factory() as db:
        current = build_inert_manifest(db, 1, scenario["scenario_id"])
        assert current["retirement_date"] == "2027-01-02"
        assert current["manifest_fingerprint"] != legacy["manifest_fingerprint"]
        assert validate_inert_manifest(current) == current


def test_timed_severance_event_never_becomes_unapproved_cashflow():
    from app.services.scenario_unified_engine_binding_service import _planned_cashflow_events
    events = _planned_cashflow_events(
        {"decisions": []},
        {"severance": {"planning": {"choices": [{
            "choice": "PLANNED_WITHDRAWAL", "source_id": "synthetic-severance",
            "source_fingerprint": "a" * 64,
            "planned_date": "2027-02-04",
            "hypothetical_planned_withdrawal_ils": "70.00",
        }]}}},
    )
    assert len(events) == 1
    assert events[0]["event_date"] == "2027-02-04"
    assert events[0]["state"] == "PLANNED_NOT_ADMITTED"
    assert events[0]["cashflow_contribution_ils"] is None
    assert events[0]["actual_payment_ils"] is None
