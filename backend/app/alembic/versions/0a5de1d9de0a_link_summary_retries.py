"""link summary retries

Revision ID: 0a5de1d9de0a
Revises: 07b95f0ff38b
Create Date: 2027-01-02 13:11:24.813875

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0a5de1d9de0a"
down_revision = "07b95f0ff38b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("summary_job", sa.Column("retry_of_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "summary_job_retry_of_id_fkey",
        "summary_job",
        "summary_job",
        ["retry_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_summary_job_retry_of_id", "summary_job", ["retry_of_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_summary_job_retry_of_id", "summary_job", type_="unique")
    op.drop_constraint(
        "summary_job_retry_of_id_fkey", "summary_job", type_="foreignkey"
    )
    op.drop_column("summary_job", "retry_of_id")
