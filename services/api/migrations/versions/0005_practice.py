"""Add owner-scoped quiz sets, questions, and practice attempt snapshots."""
from alembic import op
import sqlalchemy as sa

revision = '0005_practice'
down_revision = '0004_study_tasks'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'quiz_sets',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL')),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_quiz_sets_owner_id', 'quiz_sets', ['owner_id'])
    op.create_index('ix_quiz_sets_course_id', 'quiz_sets', ['course_id'])

    op.create_table(
        'quiz_questions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('quiz_id', sa.String(36), sa.ForeignKey('quiz_sets.id', ondelete='CASCADE'), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('correct_option_id', sa.String(36), nullable=False),
        sa.Column('explanation', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_quiz_questions_quiz_id', 'quiz_questions', ['quiz_id'])

    op.create_table(
        'practice_attempts',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('quiz_id', sa.String(36), sa.ForeignKey('quiz_sets.id', ondelete='SET NULL')),
        sa.Column('quiz_title', sa.String(160), nullable=False),
        sa.Column('course_id', sa.String(36)),
        sa.Column('course_title', sa.String(120)),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True)),
        sa.Column('questions', sa.JSON(), nullable=False),
        sa.Column('answers', sa.JSON(none_as_null=True)),
        sa.Column('question_count', sa.Integer(), nullable=False),
        sa.Column('correct_count', sa.Integer()),
        sa.Column('blank_count', sa.Integer()),
        sa.Column('score', sa.Numeric(5, 2)),
        sa.CheckConstraint('question_count BETWEEN 1 AND 100', name='ck_practice_attempt_question_count'),
        sa.CheckConstraint(
            '(submitted_at IS NULL AND answers IS NULL AND correct_count IS NULL AND blank_count IS NULL AND score IS NULL) OR '
            '(submitted_at IS NOT NULL AND answers IS NOT NULL AND correct_count IS NOT NULL AND blank_count IS NOT NULL AND '
            'score IS NOT NULL AND correct_count >= 0 AND blank_count >= 0 AND correct_count + blank_count <= question_count '
            'AND score BETWEEN 0 AND 100)',
            name='ck_practice_attempt_submission',
        ),
    )
    op.create_index('ix_practice_attempts_owner_submitted', 'practice_attempts', ['owner_id', 'submitted_at', 'id'])
    op.create_index('ix_practice_attempts_quiz_id', 'practice_attempts', ['quiz_id'])


def downgrade():
    op.drop_table('practice_attempts')
    op.drop_table('quiz_questions')
    op.drop_table('quiz_sets')
