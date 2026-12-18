"""Store medicine image bytes without loading them in asset metadata queries."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMBLOB

revision = "0006_medicine_images"
down_revision = "0005_runtime_controls"
branch_labels = None
depends_on = None


def upgrade():
    if "content" not in {column["name"] for column in sa.inspect(op.get_bind()).get_columns("upload_assets")}:
        op.add_column("upload_assets", sa.Column(
            "content", sa.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=True))


def downgrade():
    raise RuntimeError("Export stored medicine images before removing their database content")
