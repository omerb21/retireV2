"""Directive 475: upgrade an existing synthetic PostgreSQL 16 database.

Only runs against the named disposable GitHub Actions postgres service.
Never uses DATABASE_URL supplied by an application environment.
"""
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app import main as app_main
from app.db import session as db_session
from app.security.config import AuthConfig

BACKEND = Path(__file__).resolve().parents[1]
PREVIOUS = "f330a1c2d3e4"
CURRENT = "a474c2d8e190"


def _production_config() -> AuthConfig:
    return AuthConfig(
        production=True,
        ingress_mode="railway_public_edge",
        public_origin="https://synthetic-workflow.invalid",
        public_authority="synthetic-workflow.invalid",
        username="synthetic-planner",
        password_hash="unused-by-health-probe",
        dummy_password_hash="unused-by-health-probe-too",
        actor_id="planner:workflow-482",
        session_secret=b"s" * 32,
        rate_limit_secret=b"r" * 32,
    )


def _reset_runtime_database_pool() -> None:
    if db_session.SessionLocal is not None:
        bind = db_session.SessionLocal.kw.get("bind")
        if bind is not None:
            bind.dispose()
    db_session.SessionLocal = None


def _assert_readiness(expected_status: int) -> None:
    _reset_runtime_database_pool()
    with TestClient(app_main.create_app(_production_config())) as client:
        response = client.get("/healthz/ready", headers={"host": "healthcheck.railway.app"})
        assert response.status_code == expected_status, response.text


def test_existing_scenarios_survive_upgrade_and_downgrade_is_guarded(monkeypatch):
    url = os.environ["WORKFLOW_475_MIGRATION_TEST_URL"]
    assert "127.0.0.1:5432/retire_v2_migration_475" in url, "Not an approved disposable database"
    engine = create_engine(url)
    env = {**os.environ, "DATABASE_URL": url, "CRTISBA_APPLICATION_DB_ROLE": "workflow_475_app_role"}
    with engine.begin() as db:
        assert int(db.scalar(text("SHOW server_version_num"))) // 10000 == 16
        db.execute(text("CREATE ROLE workflow_475_app_role NOLOGIN"))

    def alembic(*args, expected_success=True):
        done = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                              env=env, capture_output=True, text=True, timeout=240)
        if expected_success:
            assert done.returncode == 0, done.stdout + done.stderr
        else:
            assert done.returncode != 0, "Unsafe downgrade unexpectedly succeeded"
        return done

    alembic("upgrade", PREVIOUS)
    with engine.begin() as db:
        db.execute(text("INSERT INTO clients(client_id,display_name,id_number) VALUES (101,'Synthetic','475-test-id')"))
        db.execute(text("""
            INSERT INTO scenario_drafts(scenario_id,client_id,name,status,version,created_by,updated_by)
            VALUES ('scenario-legacy-475',101,'Legacy scenario','draft',2,'synthetic','synthetic')
        """))
        db.execute(text("""
            INSERT INTO scenario_draft_decisions(
                decision_id,scenario_id,source_product_id,source_component_id,component_code,
                amount,action,effective_date,validation_state
            ) VALUES ('legacy-pension-475','scenario-legacy-475','synthetic-prod',
                'synthetic-component','תגמולי_עובד_עד_2000',40.00,'pension',
                '2028-01-01','unverified')
        """))
        db.execute(text("""
            INSERT INTO scenario_draft_revisions(revision_id,scenario_id,version,action,snapshot_json,actor)
            VALUES ('legacy-revision-475','scenario-legacy-475',2,'replace',
                CAST(:snapshot_json AS JSON),'synthetic')
        """), {"snapshot_json": '{"legacy":true}'})
    with engine.connect() as db:
        before = tuple(db.execute(text("""
            SELECT d.scenario_id,d.version,x.decision_id,x.action,x.amount,x.effective_date
            FROM scenario_drafts d JOIN scenario_draft_decisions x USING (scenario_id)
            WHERE d.scenario_id='scenario-legacy-475'
        """)).one())
    alembic("upgrade", CURRENT)
    with engine.begin() as db:
        after = tuple(db.execute(text("""
            SELECT d.scenario_id,d.version,x.decision_id,x.action,x.amount,x.effective_date
            FROM scenario_drafts d JOIN scenario_draft_decisions x USING (scenario_id)
            WHERE d.scenario_id='scenario-legacy-475'
        """)).one())
        assert after == before
        assert db.scalar(text("SELECT retirement_date FROM scenario_drafts WHERE scenario_id='scenario-legacy-475'")) is None
        assert db.scalar(text("SELECT count(*) FROM scenario_draft_revisions WHERE revision_id='legacy-revision-475'")) == 1
        db.execute(text("UPDATE scenario_drafts SET retirement_date='2030-03-04' WHERE scenario_id='scenario-legacy-475'"))
        db.execute(text("""
            INSERT INTO scenario_draft_decisions(
                decision_id,scenario_id,source_product_id,source_component_id,component_code,
                amount,action,effective_date,validation_state
            ) VALUES ('capitalization-475','scenario-legacy-475','synthetic-prod',
                'synthetic-component','תגמולי_עובד_עד_2000',20.00,
                'capitalization_planned','2030-04-05','unverified')
        """))
    cols = {item["name"]: item for item in inspect(engine).get_columns("scenario_draft_decisions")}
    assert cols["action"]["type"].length == 32
    assert "retirement_date" in {c["name"] for c in inspect(engine).get_columns("scenario_drafts")}
    blocked = alembic("downgrade", PREVIOUS, expected_success=False)
    assert "CANNOT_DOWNGRADE_WITH_CAPITALIZATION_DECISIONS" in blocked.stderr
    with engine.begin() as db:
        db.execute(text("DELETE FROM scenario_draft_decisions WHERE decision_id='capitalization-475'"))
    blocked = alembic("downgrade", PREVIOUS, expected_success=False)
    assert "CANNOT_DOWNGRADE_WITH_SCENARIO_RETIREMENT_DATES" in blocked.stderr
    with engine.connect() as db:
        assert db.scalar(text("SELECT retirement_date FROM scenario_drafts WHERE scenario_id='scenario-legacy-475'")) is not None
    # Prove reversibility only after intentionally clearing the synthetic new data.
    with engine.begin() as db:
        db.execute(text("UPDATE scenario_drafts SET retirement_date=NULL WHERE scenario_id='scenario-legacy-475'"))
    alembic("downgrade", PREVIOUS)
    with engine.connect() as db:
        assert tuple(db.execute(text("""
            SELECT d.scenario_id,d.version,x.decision_id,x.action,x.amount,x.effective_date
            FROM scenario_drafts d JOIN scenario_draft_decisions x USING (scenario_id)
            WHERE d.scenario_id='scenario-legacy-475'
        """)).one()) == before
    alembic("upgrade", CURRENT)
    assert app_main.EXPECTED_ALEMBIC_HEAD == CURRENT
    monkeypatch.setenv("DATABASE_URL", url)
    _assert_readiness(200)

    # The production startup gate must remain fail-closed when the recorded
    # revision does not identify the schema expected by this application.
    with engine.begin() as db:
        db.execute(text("UPDATE alembic_version SET version_num=:revision"), {"revision": PREVIOUS})
    _assert_readiness(503)
    with engine.begin() as db:
        db.execute(text("UPDATE alembic_version SET version_num=:revision"), {"revision": CURRENT})
    _assert_readiness(200)
    _reset_runtime_database_pool()
    engine.dispose()
