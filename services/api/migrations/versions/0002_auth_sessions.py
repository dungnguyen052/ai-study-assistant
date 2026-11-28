"""Revocable login sessions."""
from alembic import op
import sqlalchemy as sa

revision = '0002_auth_sessions'
down_revision = '0001_foundation'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'auth_sessions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('client', sa.String(8), nullable=False),
        sa.Column('refresh_hash', sa.String(64), nullable=False),
        sa.Column('previous_hash', sa.String(64)),
        sa.Column('rotated_at', sa.DateTime(timezone=True)),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_auth_sessions_user_id', 'auth_sessions', ['user_id'])
    op.create_index('ix_auth_sessions_expires_at', 'auth_sessions', ['expires_at'])


def downgrade():
    op.drop_table('auth_sessions')
