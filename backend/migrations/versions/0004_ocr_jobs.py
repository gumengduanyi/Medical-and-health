"""Persist the OCR queue and pending review results."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = '0004_ocr_jobs'
down_revision = '0003_ai_sessions'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table('ocr_queue_lock'):
        op.create_table('ocr_queue_lock', sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False))
    if not inspector.has_table('ocr_jobs'):
        op.create_table(
            'ocr_jobs',
            sa.Column('id', sa.String(64), primary_key=True),
            sa.Column('owner_id', sa.String(64), nullable=False),
            sa.Column('member_id', sa.String(64), nullable=False),
            sa.Column('source_type', sa.String(16), nullable=False),
            sa.Column('image_filename', sa.String(64), sa.ForeignKey('upload_assets.id'), nullable=False),
            sa.Column('original_filename', sa.String(255), nullable=False),
            sa.Column('status', sa.String(16), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('started_at', sa.DateTime()),
            sa.Column('completed_at', sa.DateTime()),
            sa.Column('lease_until', sa.DateTime()),
            sa.Column('lease_token', sa.String(64), nullable=False),
            sa.Column('attempts', sa.Integer(), nullable=False),
            sa.Column('result_json', sa.Text().with_variant(MEDIUMTEXT(), 'mysql'), nullable=False),
            sa.Column('error', sa.String(255), nullable=False),
            **({'mysql_engine': 'InnoDB',
                'mysql_charset': inspector.get_table_options('upload_assets')['mysql_default charset'],
                'mysql_collate': inspector.get_table_options('upload_assets')['mysql_collate']}
               if bind.dialect.name == 'mysql' else {}),
        )
    lock = sa.table('ocr_queue_lock', sa.column('id', sa.Integer()))
    if bind.scalar(sa.select(lock.c.id).where(lock.c.id == 1)) is None:
        op.execute(lock.insert().values(id=1))
    indexes = {index['name'] for index in sa.inspect(bind).get_indexes('ocr_jobs')}
    if 'ix_ocr_jobs_status_created' not in indexes:
        op.create_index('ix_ocr_jobs_status_created', 'ocr_jobs', ['status', 'created_at', 'id'])
    if 'ix_ocr_jobs_completed_at' not in indexes:
        op.create_index('ix_ocr_jobs_completed_at', 'ocr_jobs', ['completed_at'])


def downgrade():
    raise RuntimeError('OCR jobs require an explicit retention decision before downgrade')
