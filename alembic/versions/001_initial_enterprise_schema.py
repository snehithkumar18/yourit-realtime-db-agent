"""Initial enterprise multi-tenant schema.

Revision ID: 001_initial
Revises:
Create Date: 2026-12-22
"""

from alembic import op
import sqlalchemy as sa

revision = "001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hotels",
        sa.Column("hotel_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("hotel_name", sa.Text, nullable=False),
        sa.Column("city", sa.Text, nullable=False),
        sa.Column("rooms_total", sa.Integer, nullable=False),
        sa.Column("rooms_available", sa.Integer, nullable=False),
        sa.Column("nightly_rate_inr", sa.Integer, nullable=False),
    )
    op.create_index("idx_hotels_tenant_city", "hotels", ["tenant_id", "city"])

    op.create_table(
        "patients",
        sa.Column("patient_id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("full_name", sa.Text, nullable=False),
        sa.Column("city", sa.Text, nullable=False),
        sa.Column("registered_date", sa.Text, nullable=False),
        sa.Column("phone", sa.Text, nullable=False),
        sa.Column("parent_name", sa.Text, nullable=False),
        sa.Column("ssn_or_aadhaar", sa.Text, nullable=False),
    )
    op.create_index("idx_patients_tenant", "patients", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("patients")
    op.drop_table("hotels")
