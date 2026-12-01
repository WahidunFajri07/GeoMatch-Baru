"""Preserve a terminal status for cancelled correction checks."""

from alembic import op
from app.correction_cancel_schema import upgrade_correction_cancellation

revision = "d83f54b62e10"
down_revision = "c14e85b62a09"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_correction_cancellation(op.get_bind())


def downgrade() -> None:
    raise RuntimeError(
        "Status pembatalan dipertahankan agar riwayat tetap dapat dibaca"
    )
