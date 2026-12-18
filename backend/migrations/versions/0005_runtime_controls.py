"""Persist revocable authentication sessions and account rate limits."""
from alembic import op
import sqlalchemy as sa

revision = "0005_runtime_controls"
down_revision = "0004_ocr_jobs"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("auth_sessions"):
        op.create_table(
            "auth_sessions",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("owner_id", sa.String(64), nullable=False),
            sa.Column("refresh_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked", sa.Boolean(), nullable=False),
        )
    if not sa.inspect(bind).has_table("rate_limit_buckets"):
        op.create_table(
            "rate_limit_buckets",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("events_json", sa.Text(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
        )
    for table, name, columns in (
        ("auth_sessions", "ix_auth_sessions_owner_id", ["owner_id"]),
        ("auth_sessions", "ix_auth_sessions_expires_at", ["expires_at"]),
        ("rate_limit_buckets", "ix_rate_limit_buckets_expires_at", ["expires_at"]),
        ("notification_outbox", "ix_outbox_stale", ["status", "updated_at"]),
    ):
        if name not in {index["name"] for index in sa.inspect(bind).get_indexes(table)}:
            op.create_index(name, table, columns)


def downgrade():
    raise RuntimeError("Authentication session retention must be reviewed before downgrade")
