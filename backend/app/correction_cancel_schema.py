"""Add terminal cancellation without rewriting stored runs or source rows."""

from sqlalchemy import text
from sqlalchemy.engine import Connection


def upgrade_correction_cancellation(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("ALTER TYPE processstatus ADD VALUE IF NOT EXISTS 'CANCELLED'")
        )
