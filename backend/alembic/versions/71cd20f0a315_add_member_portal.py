"""add member portal, fee ledger, and gym check-in codes

Revision ID: 71cd20f0a315
Revises: cdccbf3ec252
Create Date: 2026-12-09

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "71cd20f0a315"
down_revision: Union[str, Sequence[str], None] = "cdccbf3ec252"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("memberships", sa.Column("price_minor", sa.BigInteger(), nullable=True))
    op.add_column("memberships", sa.Column("currency", sa.String(length=3), nullable=True))
    memberships = sa.table(
        "memberships",
        sa.column("id", sa.Uuid()),
        sa.column("gym_id", sa.Uuid()),
        sa.column("member_id", sa.Uuid()),
        sa.column("plan_id", sa.Uuid()),
        sa.column("price_minor", sa.BigInteger()),
        sa.column("currency", sa.String(length=3)),
        sa.column("starts_on", sa.Date()),
    )
    plans = sa.table(
        "membership_plans",
        sa.column("gym_id", sa.Uuid()),
        sa.column("id", sa.Uuid()),
        sa.column("price_minor", sa.BigInteger()),
        sa.column("currency", sa.String(length=3)),
    )
    connection = op.get_bind()
    price_rows = connection.execute(
        sa.select(memberships.c.id, plans.c.price_minor, plans.c.currency)
        .select_from(memberships.join(
            plans,
            sa.and_(memberships.c.gym_id == plans.c.gym_id, memberships.c.plan_id == plans.c.id),
        ))
    ).all()
    for membership_id, price_minor, currency in price_rows:
        connection.execute(
            memberships.update()
            .where(memberships.c.id == membership_id)
            .values(price_minor=price_minor, currency=currency)
        )
    with op.batch_alter_table(
        "memberships",
        table_args=(
            sa.CheckConstraint("ends_on > starts_on"),
            sa.CheckConstraint("status IN ('scheduled','active','expired','cancelled')"),
        ),
    ) as batch:
        batch.alter_column("price_minor", existing_type=sa.BigInteger(), nullable=False)
        batch.alter_column("currency", existing_type=sa.String(length=3), nullable=False)

    op.create_table(
        "gym_member_accounts",
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), server_default=sa.text("'active'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('active','suspended','removed')"),
        sa.ForeignKeyConstraint(["gym_id"], ["gyms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("gym_id", "member_id"),
        sa.UniqueConstraint("gym_id", "user_id"),
    )
    op.create_index("gym_member_accounts_user_idx", "gym_member_accounts", ["user_id", "status"])

    op.create_table(
        "member_account_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("email_normalized", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gym_id", "invited_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "member_account_invitations_pending_idx",
        "member_account_invitations",
        ["gym_id", "member_id", "expires_at"],
        postgresql_where=sa.text("accepted_at IS NULL"),
        sqlite_where=sa.text("accepted_at IS NULL"),
    )

    op.create_table(
        "gym_checkin_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False, server_default=sa.text("'Main entrance'")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["gym_id"], ["gyms.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["gym_id", "created_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "gym_checkin_codes_active_idx",
        "gym_checkin_codes",
        ["gym_id", "created_at"],
        postgresql_where=sa.text("revoked_at IS NULL"),
        sqlite_where=sa.text("revoked_at IS NULL"),
    )

    member_fees = op.create_table(
        "member_fees",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default=sa.text("'due'"), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_minor >= 0"),
        sa.CheckConstraint("status IN ('due','paid','void','untracked')"),
        sa.ForeignKeyConstraint(["gym_id", "member_id"], ["members.gym_id", "members.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gym_id", "membership_id"], ["memberships.gym_id", "memberships.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gym_id", "created_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gym_id", "updated_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("gym_id", "id"),
        sa.UniqueConstraint("gym_id", "membership_id"),
    )
    op.create_index("member_fees_member_due_idx", "member_fees", ["gym_id", "member_id", "due_on"])

    fee_memberships = connection.execute(
        sa.select(
            memberships.c.id,
            memberships.c.gym_id,
            memberships.c.member_id,
            memberships.c.price_minor,
            memberships.c.currency,
            memberships.c.starts_on,
        )
    )
    for membership_id, gym_id, member_id, price_minor, currency, starts_on in fee_memberships:
        connection.execute(
            member_fees.insert().values(
                id=uuid.uuid4(),
                gym_id=gym_id,
                member_id=member_id,
                membership_id=membership_id,
                amount_minor=price_minor,
                currency=currency,
                due_on=starts_on,
                status="untracked",
            )
        )

    op.create_table(
        "member_fee_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("gym_id", sa.Uuid(), nullable=False),
        sa.Column("fee_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payment_method", sa.String(length=16), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("recorded_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_minor >= 0"),
        sa.CheckConstraint("payment_method IN ('cash','card','bank_transfer','other')"),
        sa.ForeignKeyConstraint(["gym_id", "fee_id"], ["member_fees.gym_id", "member_fees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gym_id", "recorded_by_user_id"], ["gym_users.gym_id", "gym_users.user_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("gym_id", "fee_id"),
    )

    with op.batch_alter_table(
        "check_ins",
        table_args=(sa.CheckConstraint("source IN ('qr','manual')"),),
    ) as batch:
        batch.alter_column("recorded_by_user_id", existing_type=sa.Uuid(), nullable=True)
        batch.add_column(sa.Column("recorded_by_member_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_check_ins_member_actor",
            "gym_member_accounts",
            ["gym_id", "recorded_by_member_user_id"],
            ["gym_id", "user_id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint(
            "ck_check_ins_one_actor",
            "(recorded_by_user_id IS NOT NULL AND recorded_by_member_user_id IS NULL) OR "
            "(recorded_by_user_id IS NULL AND recorded_by_member_user_id IS NOT NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table(
        "check_ins",
        table_args=(sa.CheckConstraint("source IN ('qr','manual')"),),
    ) as batch:
        batch.drop_constraint("ck_check_ins_one_actor", type_="check")
        batch.drop_constraint("fk_check_ins_member_actor", type_="foreignkey")
        batch.drop_column("recorded_by_member_user_id")
        batch.alter_column("recorded_by_user_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_table("member_fee_payments")
    op.drop_index("member_fees_member_due_idx", table_name="member_fees")
    op.drop_table("member_fees")
    op.drop_index("gym_checkin_codes_active_idx", table_name="gym_checkin_codes", postgresql_where=sa.text("revoked_at IS NULL"), sqlite_where=sa.text("revoked_at IS NULL"))
    op.drop_table("gym_checkin_codes")
    op.drop_index("member_account_invitations_pending_idx", table_name="member_account_invitations", postgresql_where=sa.text("accepted_at IS NULL"), sqlite_where=sa.text("accepted_at IS NULL"))
    op.drop_table("member_account_invitations")
    op.drop_index("gym_member_accounts_user_idx", table_name="gym_member_accounts")
    op.drop_table("gym_member_accounts")

    with op.batch_alter_table(
        "memberships",
        table_args=(
            sa.CheckConstraint("ends_on > starts_on"),
            sa.CheckConstraint("status IN ('scheduled','active','expired','cancelled')"),
        ),
    ) as batch:
        batch.drop_column("currency")
        batch.drop_column("price_minor")
