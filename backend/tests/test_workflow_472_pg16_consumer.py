"""472 focused PostgreSQL 16 integration of the new workflow snapshot endpoint.

The calculator, snapshot owner and SQLAlchemy/PostgreSQL are all real.
Only authentication is replaced by an isolated test principal; this is NOT
a browser or production-signed-session acceptance test. No Stage 6 replay.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import scenario_stage6_internal_routes as routes
from app.models.pension_product import PensionProduct, PensionProductComponent
from tests.test_scenario_unified_engine_binding_postgresql import pg16
from tests.test_scenario_unified_result_real_postgresql import pg16 as pg16_base


def test_real_pg16_unified_workflow_consumer_version_month_and_no_source_writes(pg16, monkeypatch):
    factory, _scoped = pg16
    # Auth is deliberately stubbed. The financial engine is NOT stubbed.
    monkeypatch.setattr(routes, "_verified_internal_actor", lambda request: "synthetic-test-only")
    app = FastAPI()
    app.state.stage6_preview_enabled = True
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_stage6_factory] = lambda: factory

    def source_state():
        with factory() as db:
            products = list(db.scalars(select(PensionProduct).order_by(PensionProduct.product_id)))
            components = list(db.scalars(select(PensionProductComponent).order_by(PensionProductComponent.component_id)))
            return [
                (p.product_id, p.client_id, p.version, p.reported_product_total)
                for p in products
            ], [
                (c.component_id, c.product_id, c.component_code, str(c.balance))
                for c in components
            ]

    before = source_state()
    with TestClient(app) as api:
        endpoint = "/api/clients/7/scenario-drafts/a1/workflow-financial-evidence"
        first = api.get(endpoint, params={"expected_version": 1, "month": "2032-01"})
        assert first.status_code == 200, first.text
        result = first.json()
        assert result["identity"]["client_id"] == 7
        assert result["identity"]["scenario_id"] == "a1"
        assert result["identity"]["scenario_version"] == 1
        assert result["execution_allowed"] is False
        assert result["net_income"]["result"] is None
        assert len(result["manifest_fingerprint"]) == 64
        assert len(result["result_fingerprint"]) == 64
        assert result["hypothetical_withdrawal_simulation"]["manifest_fingerprint"] == result["manifest_fingerprint"]
        assert result["hypothetical_withdrawal_simulation"]["scenario_id"] == "a1"
        assert result["hypothetical_withdrawal_simulation"]["scenario_version"] == 1
        assert result["hypothetical_withdrawal_simulation"]["execution_allowed"] is False
        assert result["domain_results"]["monthly_cashflow"]["state"] in {"BLOCKED", "NONBINDING_GROSS"}
        if result["domain_results"]["monthly_cashflow"]["state"] == "NONBINDING_GROSS":
            assert result["domain_results"]["monthly_cashflow"]["result"]["start_month"] == "2032-01"

        again = api.get(endpoint, params={"expected_version": 1, "month": "2032-01"})
        assert again.status_code == 200, again.text
        second = again.json()
        assert second["manifest_fingerprint"] == result["manifest_fingerprint"]
        assert second["result_fingerprint"] == result["result_fingerprint"]
        assert second["domain_results"] == result["domain_results"]
        assert api.get(endpoint, params={"expected_version": 2}).status_code == 409
        assert api.get(endpoint, params={"expected_version": 1, "month": "2032-13"}).status_code == 422
        assert api.get(endpoint, params={"expected_version": 1, "month": "not-a-month"}).status_code == 422
        app.state.stage6_preview_enabled = False
        assert api.get(endpoint, params={"expected_version": 1}).status_code == 404
    assert source_state() == before
