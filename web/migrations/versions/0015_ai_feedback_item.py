"""Store each failed test's AI explanation as its own row."""

from alembic import op
import sqlalchemy as sa


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_feedback_item",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("ai_feedback_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("test_name", sa.Text(), nullable=True),
        sa.Column("test_message", sa.Text(), nullable=True),
        sa.Column("evidence_id", sa.Text(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["ai_feedback_id"], ["ai_feedback.id"],
                                name=op.f("fk_ai_feedback_item_ai_feedback_id_ai_feedback")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_feedback_item")),
        sa.UniqueConstraint("ai_feedback_id", "position",
                            name=op.f("uq_ai_feedback_item_ai_feedback_id_position")),
    )
    op.create_index(op.f("ix_ai_feedback_item_ai_feedback_id"), "ai_feedback_item", ["ai_feedback_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_feedback_item_ai_feedback_id"), table_name="ai_feedback_item")
    op.drop_table("ai_feedback_item")
