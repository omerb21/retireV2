"""Scenario retirement date and distinct planned capitalization action.

Revision ID: a474c2d8e190
Revises: f330a1c2d3e4

No data backfill: existing scenarios have retirement_date NULL.
"""
from alembic import op
import sqlalchemy as sa

revision = "a474c2d8e190"
down_revision = "f330a1c2d3e4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scenario_drafts", sa.Column("retirement_date", sa.Date(), nullable=True))
    op.alter_column("scenario_draft_decisions", "action",
                    existing_type=sa.String(length=16), type_=sa.String(length=32),
                    existing_nullable=False)
    op.drop_constraint("ck_scenario_draft_decision_action",
                       "scenario_draft_decisions", type_="check")
    op.create_check_constraint("ck_scenario_draft_decision_action",
                               "scenario_draft_decisions",
                               "action IN ('pension','capital_asset','capitalization_planned')")


def downgrade():
    bind = op.get_bind()
    count = bind.execute(sa.text(
        "SELECT count(*) FROM scenario_draft_decisions WHERE action='capitalization_planned'"
    )).scalar_one()
    if count:
        raise RuntimeError("CANNOT_DOWNGRADE_WITH_CAPITALIZATION_DECISIONS")
    dated = bind.execute(sa.text(
        "SELECT count(*) FROM scenario_drafts WHERE retirement_date IS NOT NULL"
    )).scalar_one()
    if dated:
        raise RuntimeError("CANNOT_DOWNGRADE_WITH_SCENARIO_RETIREMENT_DATES")
    op.drop_constraint("ck_scenario_draft_decision_action",
                       "scenario_draft_decisions", type_="check")
    op.create_check_constraint("ck_scenario_draft_decision_action",
                               "scenario_draft_decisions", "action IN ('pension','capital_asset')")
    op.alter_column("scenario_draft_decisions", "action",
                    existing_type=sa.String(length=32), type_=sa.String(length=16),
                    existing_nullable=False)
    op.drop_column("scenario_drafts", "retirement_date")
