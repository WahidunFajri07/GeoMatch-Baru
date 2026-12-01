"""Keep review attestations on their matching version without rewriting source data."""

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import JSON, Column, inspect
from sqlalchemy.engine import Connection


def upgrade_correction_review(connection: Connection) -> None:
    if "review" not in {
        column["name"] for column in inspect(connection).get_columns("matching_runs")
    }:
        Operations(MigrationContext.configure(connection)).add_column(
            "matching_runs", Column("review", JSON(), nullable=True)
        )
