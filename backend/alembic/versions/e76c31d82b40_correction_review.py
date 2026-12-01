"""Record versioned correction review and completion attestations."""

from alembic import op
from app.correction_review_schema import upgrade_correction_review

revision = "e76c31d82b40"
down_revision = "d83f54b62e10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_correction_review(op.get_bind())


def downgrade() -> None:
    raise RuntimeError("Bukti peninjauan dipertahankan agar riwayat tetap tersedia")
