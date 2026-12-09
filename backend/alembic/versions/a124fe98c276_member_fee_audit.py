"""add immutable member fee audit history

Revision ID: a124fe98c276
Revises: 71cd20f0a315
Create Date: 2026-12-10

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a124fe98c276"
down_revision: Union[str, Sequence[str], None] = "71cd20f0a315"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "member_fee_audits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("fee_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("before_values", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
        sa.Column("after_values", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["gym_id", "fee_id"], ["member_fees.gym_id", "member_fees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gym_id", "actor_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("member_fee_audits_history_idx", "member_fee_audits", ["gym_id", "fee_id", "created_at"])


def downgrade() -> None:
    op.drop_index("member_fee_audits_history_idx", table_name="member_fee_audits")
    op.drop_table("member_fee_audits")
