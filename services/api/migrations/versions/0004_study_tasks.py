"""Create per-account study tasks with optional courses and deadlines."""
from alembic import op
import sqlalchemy as sa

revision = '0004_study_tasks'
down_revision = '0003_last_opened'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'study_tasks',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL')),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('deadline', sa.Date()),
        sa.Column('completed', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_study_tasks_course_id', 'study_tasks', ['course_id'])
    op.create_index('ix_study_tasks_owner_status_deadline', 'study_tasks', ['owner_id', 'completed', 'deadline'])


def downgrade():
    op.drop_table('study_tasks')
