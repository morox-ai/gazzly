"""drop simplified editions"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("editions", "is_simplified")


def downgrade() -> None:
    op.add_column(
        "editions",
        sa.Column("is_simplified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
