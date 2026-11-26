"""reorder settings: the owner's editable settings for the Stock availability (reorder) page

Revision ID: 0008_reorder_settings
Revises: 0007_eval_runs
Create Date: 2026-11-18
"""
from alembic import op
import sqlalchemy as sa

from app.config import get_settings

revision = "0008_reorder_settings"
down_revision = "0007_eval_runs"
branch_labels = None
depends_on = None

S = get_settings().meta_schema


def upgrade() -> None:
    op.create_table(
        "reorder_settings",
        sa.Column("workspace_id", sa.Integer(), primary_key=True),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(200), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], [f"{S}.workspaces.id"], ondelete="CASCADE"),
        schema=S,
    )


def downgrade() -> None:
    op.drop_table("reorder_settings", schema=S)