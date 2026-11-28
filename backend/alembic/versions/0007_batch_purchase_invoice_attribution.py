"""add inventory invoice attribution to batches

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("batches", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("assigned_purchase_invoice_id", sa.Uuid(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_batches_assigned_purchase_invoice_id_purchase_invoices",
            "purchase_invoices",
            ["assigned_purchase_invoice_id"],
            ["id"],
        )
        batch_op.create_index(
            "ix_batches_assigned_purchase_invoice_id",
            ["assigned_purchase_invoice_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("batches", schema=None) as batch_op:
        batch_op.drop_index("ix_batches_assigned_purchase_invoice_id")
        batch_op.drop_constraint(
            "fk_batches_assigned_purchase_invoice_id_purchase_invoices",
            type_="foreignkey",
        )
        batch_op.drop_column("assigned_purchase_invoice_id")