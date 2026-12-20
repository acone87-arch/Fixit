"""База знаний и журнал выездной диагностики."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261221_0021"
down_revision = "20261019_0020"
branch_labels = None
depends_on = None


def ref(name, table, nullable=False):
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(table + ".id"), nullable=nullable)


def stamp():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade():
    op.create_table(
        "knowledge_guides",
        sa.Column("id", sa.Uuid(), primary_key=True),
        ref("organization_id", "organizations"), ref("equipment_id", "equipment", True),
        ref("author_id", "users"),
        sa.Column("series", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("data", JSONB(), nullable=False),
        sa.Column("media_id", sa.Uuid()),
        sa.Column("media_type", sa.String()),
        sa.Column("signature", sa.String()),
        stamp(), sa.UniqueConstraint("series", "revision"),
    )
    op.create_index("ix_knowledge_scope", "knowledge_guides", ["organization_id", "equipment_id"])
    op.create_table(
        "knowledge_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        ref("organization_id", "organizations"), ref("request_id", "service_requests"),
        ref("equipment_id", "equipment"), ref("guide_id", "knowledge_guides"),
        ref("actor_id", "users"), sa.Column("checked", JSONB(), nullable=False),
        sa.Column("note", sa.String(), nullable=False), stamp(),
    )
    op.create_index("ix_knowledge_request", "knowledge_log", ["organization_id", "request_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM knowledge_guides)")):
        raise RuntimeError("В базе знаний есть материалы. Сначала сохраните данные.")
    op.drop_table("knowledge_log")
    op.drop_table("knowledge_guides")
