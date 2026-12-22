import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intentos",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("propietario", sa.String(60), nullable=False),
        sa.Column("rol", sa.String(20), nullable=False),
        sa.Column("origen", sa.String(64), nullable=False),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_intentos_creado_en", "intentos", ["creado_en"])


def downgrade() -> None:
    op.drop_table("intentos")
