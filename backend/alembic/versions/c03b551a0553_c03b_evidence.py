"""551-A additive evidence tables; local acceptance only.

Parent a474c2d8e190 verified by supervisor in the composite checkout.
Do not run against staging, production or customer data.
"""
from alembic import op
from app.services.c03b_551a_schema import install

revision = 'c03b551a0553'
down_revision = 'a474c2d8e190'
branch_labels = None
depends_on = None


def upgrade():
    install(op.get_bind())


def downgrade():
    raise RuntimeError('C03B evidence retention: destructive downgrade forbidden')
