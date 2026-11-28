"""Store the most recently opened learning item per user."""
from alembic import op
import sqlalchemy as sa

revision = '0003_last_opened'
down_revision = '0002_auth_sessions'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'last_opened',
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('note_id', sa.String(36), sa.ForeignKey('notes.id', ondelete='CASCADE')),
        sa.Column('document_id', sa.String(36), sa.ForeignKey('documents.id', ondelete='CASCADE')),
        sa.CheckConstraint('(note_id IS NULL) <> (document_id IS NULL)', name='ck_last_opened_one_content'),
    )
    op.create_index('ix_last_opened_note_id', 'last_opened', ['note_id'])
    op.create_index('ix_last_opened_document_id', 'last_opened', ['document_id'])


def downgrade():
    op.drop_table('last_opened')
