"""Persist short-lived AI follow-up state across API workers."""
from alembic import op
import sqlalchemy as sa

revision = '0003_ai_sessions'
down_revision = '0002_family_types'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table('ai_sessions'):
        op.create_table(
            'ai_sessions',
            sa.Column('id', sa.String(64), primary_key=True),
            sa.Column('owner_scope', sa.String(160), nullable=False),
            sa.Column('state_json', sa.Text(), nullable=False),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
        )
    indexes = {index['name'] for index in sa.inspect(bind).get_indexes('ai_sessions')}
    if 'ix_ai_sessions_expires_at' not in indexes:
        op.create_index('ix_ai_sessions_expires_at', 'ai_sessions', ['expires_at'])


def downgrade():
    raise RuntimeError('AI session state requires an explicit retention decision before downgrade')
