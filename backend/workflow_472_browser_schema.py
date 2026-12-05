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
    "scenario_draft_pension_elections",
    "scenario_fixation_approval_heads", "scenario_fixation_approval_revisions",
    "scenario_pension_factor_admissions", "scenario_pension_price_basis_decisions",
    "scenario_coefficient_professional_reviews",
    "retirement_monthly_income_target_elections",
    "retirement_target_date_income_source_basis_decisions",
    "canonical_pension_temporal_decisions", "canonical_manual_pension_sources",
    "official_parameter_sets", "capital_projection_basis_decisions", "fixation_runs",
    "m07_evidence_revisions", "m07_fact_evidence",
    "m07_planner_assertions", "m07_assessment_findings",
    "m11_preferred_scenario_revisions", "retirement_planning_documents",
    "clearinghouse_snapshots",
)
missing = [name for name in required if name not in tables]
assert not missing, "Missing required canonical tables: " + repr(missing)
# Extend only to transitive foreign-key parents of selected canonical models.
# Keep the two unused legacy references as explicit disposable fixture stubs.
stubs = {"m02_intake_records", "canonical_conversions"}
needed = set(required)
while True:
    parents = {
        fk.column.table.name
        for name in needed for fk in tables[name].foreign_keys
        if fk.column.table.name not in stubs
    }
    new = parents - needed
    if not new:
        break
    needed.update(new)
engine = create_engine(os.environ["DATABASE_URL"])
with engine.begin() as conn:
    assert int(conn.scalar(text("SHOW server_version_num"))) // 10000 == 16
    # Do not create the legacy M02 SQLite-specific model in a PG16 smoke test.
    conn.execute(text("CREATE TABLE m02_intake_records (intake_id VARCHAR(64) PRIMARY KEY)"))
    conn.execute(text("CREATE TABLE canonical_conversions (conversion_id VARCHAR(64) PRIMARY KEY)"))
    Base.metadata.create_all(conn, tables=[tables[name] for name in sorted(needed)], checkfirst=True)
print("WORKFLOW_DISPOSABLE_PG16_SCHEMA_READY", sorted(required))
