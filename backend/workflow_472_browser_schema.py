"""Create only the existing workflow tables in an isolated CI database.

Do not run Alembic or edit production schemas. The two foreign-key parent
stubs are unused legacy relationships, required by a PostgreSQL-only smoke
fixture because a legacy SQLite boolean constraint is not PostgreSQL DDL.
These test-only stubs are never populated or used as product data.
"""
import os

from sqlalchemy import create_engine, text
from app.db.base import Base, load_all_models

load_all_models()
tables = Base.metadata.tables
required = (
    "clients", "client_profiles",
    "pension_products", "pension_product_components",
    "pension_product_source_links", "pension_product_audit_events",
    "employment_records", "grants", "actual_capitalizations",
    "capital_asset", "recurring_income", "recurring_expense",
    "retirement_timing_work_intention", "planner_assumption", "missing_data_items",
    "planning_input_decisions", "pension_income_resolutions",
    "scenario_drafts", "scenario_draft_decisions", "scenario_draft_revisions",
    "m11_preferred_scenario_revisions", "retirement_planning_documents",
    "clearinghouse_snapshots",
)
missing = [name for name in required if name not in tables]
assert not missing, "Missing required canonical tables: " + repr(missing)
engine = create_engine(os.environ["DATABASE_URL"])
with engine.begin() as conn:
    assert int(conn.scalar(text("SHOW server_version_num"))) // 10000 == 16
    # Do not create the legacy M02 SQLite-specific model in a PG16 smoke test.
    conn.execute(text("CREATE TABLE m02_intake_records (intake_id VARCHAR(64) PRIMARY KEY)"))
    conn.execute(text("CREATE TABLE canonical_conversions (conversion_id VARCHAR(64) PRIMARY KEY)"))
    Base.metadata.create_all(conn, tables=[tables[name] for name in required], checkfirst=True)
print("WORKFLOW_DISPOSABLE_PG16_SCHEMA_READY", sorted(required))
