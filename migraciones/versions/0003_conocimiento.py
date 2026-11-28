from alembic import op
from sqlalchemy.exc import DBAPIError

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

DIMENSIONES = 768


def _pgvector_disponible() -> bool:
    conexion = op.get_bind()
    return bool(
        conexion.exec_driver_sql(
            "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
        ).scalar()
    )


def _activar_pgvector() -> bool:
    conexion = op.get_bind()
    try:
        with conexion.begin_nested():
            conexion.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
    except DBAPIError as error:
        print(f"No se pudo activar pgvector ({error.orig}): se omite la tabla de conocimiento")
        return False
    return True


def upgrade() -> None:
    if not _pgvector_disponible():
        print("pgvector no está instalado en este PostgreSQL: se omite la tabla de conocimiento")
        return
    if not _activar_pgvector():
        return
    op.execute(
        f"""
        CREATE TABLE fragmentos (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            documento VARCHAR(80) NOT NULL,
            orden INTEGER NOT NULL,
            titulo VARCHAR(200) NOT NULL,
            seccion VARCHAR(200) NOT NULL,
            enlace VARCHAR(300) NOT NULL,
            texto TEXT NOT NULL,
            huella CHAR(64) NOT NULL,
            vector vector({DIMENSIONES}) NOT NULL,
            busqueda TSVECTOR GENERATED ALWAYS AS (
                to_tsvector('spanish', titulo || ' ' || seccion || ' ' || texto)
            ) STORED,
            actualizado TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (documento, orden)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_fragmentos_vector ON fragmentos USING hnsw (vector vector_cosine_ops)"
    )
    op.execute("CREATE INDEX ix_fragmentos_busqueda ON fragmentos USING gin (busqueda)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS fragmentos")
