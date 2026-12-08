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


@pytest.fixture
def evolved_import_schema(pg16):
    """Use the accepted additive schema on this disposable test fixture only."""
    from sqlalchemy import event, text
    from app.services.c03b_551a_schema import install

    _factory, scoped = pg16
    schema = scoped.get_execution_options()["schema_translate_map"][None]
    with scoped.begin() as connection:
        connection.execute(text(f'SET LOCAL search_path TO "{schema}", pg_catalog'))
        install(connection)
    def set_schema(session, transaction, connection):
        connection.execute(text(f'SET LOCAL search_path TO "{schema}", pg_catalog'))
    event.listen(_factory, "after_begin", set_schema)
    try:
        yield pg16
    finally:
        event.remove(_factory, "after_begin", set_schema)


def test_b07_batched_import_response_on_pg16(evolved_import_schema):
    pg16 = evolved_import_schema
    from sqlalchemy import event, text

    from app.models.pension_product import PensionProductAuditEvent, PensionProductSourceLink
    from app.services.pension_product_import_service import import_source_batch
    from app.services.pension_product_service import import_product_responses, product_response
    from tests.test_recovery_pension_products import layer, source

    factory, scoped = pg16
    schema = scoped.get_execution_options()["schema_translate_map"][None]
    # Same unpopulated FK stub as the 472 browser fixture; no legacy import.
    with scoped.begin() as connection:
        connection.execute(text(f'CREATE TABLE "{schema}".m02_intake_records (intake_id VARCHAR(64) PRIMARY KEY)'))
        PensionProductSourceLink.__table__.create(connection, checkfirst=True)
        PensionProductAuditEvent.__table__.create(connection, checkfirst=True)

    accounts = [
        source(account=f"B07-{i:02}", layers=layer("2", "1")).split(b"<Account>", 1)[1].split(b"</Account>", 1)[0]
        for i in range(12)
    ]
    wrapper = source().split(b"<Account>", 1)[0]
    files = [
        (f"b07-{i}.xml", wrapper + b"".join(b"<Account>" + value + b"</Account>" for value in accounts[i:i + 2]) + b"</Root>")
        for i in range(0, 12, 2)
    ]
    intake_statements = []
    def record_intake(conn, cursor, statement, parameters, context, executemany):
        intake_statements.append(statement)
    event.listen(scoped, "before_cursor_execute", record_intake)
    try:
        with factory.begin() as db:
            result = import_source_batch(db, 7, files, "synthetic-test")
    finally:
        event.remove(scoped, "before_cursor_execute", record_intake)
    # Count driver execution calls for the whole fresh import, not only its response.
    evidence_inserts = [sql for sql in intake_statements if sql.startswith(
        "INSERT INTO c03b_component_source_versions"
    )]
    assert len(evidence_inserts) == 1
    assert 0 < len(intake_statements) <= 25, len(intake_statements)
    print(f"B-07 fresh import, 6 files and 12 accounts: {len(intake_statements)} driver calls")
    with factory() as db:
        assert db.scalar(text(
            "SELECT count(*) FROM c03b_component_source_versions WHERE client_id=7"
        )) == 60
        assert result["product_count"] == 12
        products = [db.get(PensionProduct, item["product_id"]) for item in result["products"]]
        assert result["products"] == [product_response(db, product) for product in products]
        assert all(len(item["source_history"]) == 1 for item in result["products"])

    statements = []
    counting = False

    def record(conn, cursor, statement, parameters, context, executemany):
        if counting:
            statements.append(statement)

    event.listen(scoped, "before_cursor_execute", record)
    try:
        with factory() as db:
            products = [db.get(PensionProduct, item["product_id"]) for item in result["products"]]
            counting = True
            assert import_product_responses(db, 7, products) == result["products"]
            counting = False
    finally:
        event.remove(scoped, "before_cursor_execute", record)
    assert len(statements) == 2
    assert all(sql.lstrip().upper().startswith("SELECT") and "raw_content" not in sql for sql in statements)

    with factory.begin() as db:
        events = db.scalars(select(PensionProductAuditEvent).where(
            PensionProductAuditEvent.product_id.in_([p.product_id for p in products]),
        )).all()
        assert len(events) == 12
        by_product = {item["product_id"]: item for item in result["products"]}
        assert all(row.snapshot == {**by_product[row.product_id], "source_history": []} for row in events)
        assert all(row.action == "import" and row.version == 1 and row.client_id == 7 for row in events)
        replay = import_source_batch(db, 7, files, "synthetic-test")["products"]
        assert {p["product_id"]: p for p in replay} == {p["product_id"]: p for p in result["products"]}


@pytest.fixture
def pg16_import_factory(evolved_import_schema):
    pg16 = evolved_import_schema
    from sqlalchemy import text
    from app.models.pension_product import PensionProductAuditEvent, PensionProductSourceLink

    factory, scoped = pg16
    schema = scoped.get_execution_options()["schema_translate_map"][None]
    with scoped.begin() as connection:
        connection.execute(text(f'CREATE TABLE "{schema}".m02_intake_records (intake_id VARCHAR(64) PRIMARY KEY)'))
        PensionProductSourceLink.__table__.create(connection, checkfirst=True)
        PensionProductAuditEvent.__table__.create(connection, checkfirst=True)
    return factory


def test_b07_pg16_rollback_after_source_links_flush(pg16_import_factory):
    """A failure after writes must leave all four canonical tables unchanged."""
    from sqlalchemy import event, func
    from app.models.pension_product import PensionProductAuditEvent, PensionProductSourceLink
    from app.services.pension_product_import_service import import_source_batch
    from tests.test_recovery_pension_products import source

    factory = pg16_import_factory
    files = [(f"{account}.xml", source(account=account)) for account in ("B07-R-A", "B07-R-B")]
    models = (PensionProduct, PensionProductComponent, PensionProductAuditEvent, PensionProductSourceLink)

    def counts(db):
        return tuple(db.scalar(select(func.count()).select_from(model)) for model in models)

    with factory() as db:
        before = counts(db)

    def interrupt_after_flush(db, _context):
        if any(isinstance(row, PensionProductSourceLink) for row in db.new):
            assert counts(db) == tuple(a + b for a, b in zip(before, (2, 22, 2, 2), strict=True))
            raise RuntimeError("synthetic interruption after canonical writes")

    with factory() as db:
        assert db.get_bind().dialect.name == "postgresql"
        event.listen(db, "after_flush", interrupt_after_flush)
        with pytest.raises(RuntimeError, match="synthetic interruption after canonical writes"):
            with db.begin():
                import_source_batch(db, 7, files, "synthetic-test")

    with factory.begin() as db:
        assert counts(db) == before
        assert import_source_batch(db, 7, files, "synthetic-test")["product_count"] == 2
    with factory() as db:
        assert counts(db) == tuple(a + b for a, b in zip(before, (2, 22, 2, 2), strict=True))


def test_b07_pg16_mixed_batch_versions_sources_and_audit(pg16_import_factory):
    """Update one product and create another within a single real transaction."""
    from app.models.pension_product import COMPONENT_CODES, PensionProductAuditEvent, PensionProductSourceLink
    from app.services.pension_product_import_service import import_source_batch
    from app.services.pension_product_service import product_response
    from tests.test_recovery_pension_products import layer, source

    factory = pg16_import_factory
    first = source(account="B07-M-A")
    updated = source(account="B07-M-A", statement="20260902", layers=layer("2", "1", "17.00"))
    new = source(account="B07-M-B")
    with factory.begin() as db:
        pid = import_source_batch(db, 7, [("first.xml", first)], "synthetic-test")["products"][0]["product_id"]
    files = [("updated.xml", updated), ("new.xml", new)]
    with factory.begin() as db:
        result = import_source_batch(db, 7, files, "synthetic-test")["products"]

    with factory() as db:
        by_account = {item["account_reference"]: item for item in result}
        older, added = by_account["B07-M-A"], by_account["B07-M-B"]
        assert older["product_id"] == pid and older["version"] == 2 and added["version"] == 1
        assert older["components"][COMPONENT_CODES[5]] == "17.00"
        assert result == [product_response(db, db.get(PensionProduct, item["product_id"])) for item in result]
        ids = [item["product_id"] for item in result]
        audit = {(event.product_id, event.version, event.action): event.snapshot for event in db.scalars(
            select(PensionProductAuditEvent).where(PensionProductAuditEvent.product_id.in_(ids))
        )}
        new_id = added["product_id"]
        assert set(audit) == {(pid, 1, "import"), (pid, 2, "save"), (new_id, 1, "import")}
        assert audit[(new_id, 1, "import")] == {**added, "source_history": []}
        assert audit[(pid, 2, "save")] == {
            **older, "source_history": [entry for entry in older["source_history"] if entry["filename"] == "first.xml"],
        }
        assert {row.filename: row.raw_content for row in db.scalars(select(PensionProductSourceLink).where(
            PensionProductSourceLink.client_id == 7, PensionProductSourceLink.product_id.in_(ids),
        ))} == {"first.xml": first, "updated.xml": updated, "new.xml": new}
    with factory.begin() as db:
        replay = import_source_batch(db, 7, files, "synthetic-test")["products"]
        assert {item["product_id"]: item for item in replay} == {item["product_id"]: item for item in result}
