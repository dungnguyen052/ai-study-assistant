"""Add manual quiz, flashcard and learning progress data.

Revision ID: 0004_core_learning
Revises: 0003_phase2_ai
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_core_learning'
down_revision = '0003_phase2_ai'
branch_labels = None
depends_on = None


def id_column():
    return sa.Column('id', sa.String(36), primary_key=True)


def upgrade():
    op.create_table(
        'quizzes', id_column(),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('source_document_id', sa.String(36), sa.ForeignKey('documents.id', ondelete='SET NULL'), nullable=True),
        sa.Column('source_type', sa.String(24), nullable=False, server_default='manual'),
        sa.Column('title', sa.String(160), nullable=False), sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_quizzes_owner_id', 'quizzes', ['owner_id'])
    op.create_index('ix_quizzes_course_id', 'quizzes', ['course_id'])
    op.create_table(
        'quiz_questions', id_column(),
        sa.Column('quiz_id', sa.String(36), sa.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False), sa.Column('explanation', sa.Text(), nullable=False, server_default=''),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.UniqueConstraint('quiz_id', 'position', name='uq_quiz_question_position'),
    )
    op.create_index('ix_quiz_questions_quiz_id', 'quiz_questions', ['quiz_id'])
    op.create_table(
        'quiz_choices', id_column(),
        sa.Column('question_id', sa.String(36), sa.ForeignKey('quiz_questions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('content', sa.Text(), nullable=False), sa.Column('is_correct', sa.Boolean(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.UniqueConstraint('question_id', 'position', name='uq_quiz_choice_position'),
    )
    op.create_index('ix_quiz_choices_question_id', 'quiz_choices', ['question_id'])
    op.create_table(
        'quiz_attempts', id_column(),
        sa.Column('quiz_id', sa.String(36), sa.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('correct_count', sa.Integer(), nullable=False), sa.Column('total_questions', sa.Integer(), nullable=False),
        sa.Column('score_percent', sa.Float(), nullable=False), sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_quiz_attempts_quiz_id', 'quiz_attempts', ['quiz_id'])
    op.create_index('ix_quiz_attempts_owner_id', 'quiz_attempts', ['owner_id'])
    op.create_index('ix_quiz_attempts_course_id', 'quiz_attempts', ['course_id'])
    op.create_table(
        'quiz_attempt_answers', id_column(),
        sa.Column('attempt_id', sa.String(36), sa.ForeignKey('quiz_attempts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('question_id', sa.String(36), nullable=False), sa.Column('selected_choice_id', sa.String(36), nullable=True),
        sa.Column('is_correct', sa.Boolean(), nullable=False), sa.Column('prompt_snapshot', sa.Text(), nullable=False),
        sa.Column('selected_answer_snapshot', sa.Text(), nullable=True), sa.Column('correct_answer_snapshot', sa.Text(), nullable=False),
        sa.Column('explanation_snapshot', sa.Text(), nullable=False, server_default=''),
        sa.UniqueConstraint('attempt_id', 'question_id', name='uq_attempt_question'),
    )
    op.create_index('ix_quiz_attempt_answers_attempt_id', 'quiz_attempt_answers', ['attempt_id'])

    op.create_table(
        'flashcard_decks', id_column(),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('source_document_id', sa.String(36), sa.ForeignKey('documents.id', ondelete='SET NULL'), nullable=True),
        sa.Column('source_type', sa.String(24), nullable=False, server_default='manual'),
        sa.Column('title', sa.String(160), nullable=False), sa.Column('description', sa.Text(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_flashcard_decks_owner_id', 'flashcard_decks', ['owner_id'])
    op.create_index('ix_flashcard_decks_course_id', 'flashcard_decks', ['course_id'])
    op.create_table(
        'flashcards', id_column(),
        sa.Column('deck_id', sa.String(36), sa.ForeignKey('flashcard_decks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('front', sa.Text(), nullable=False), sa.Column('back', sa.Text(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.UniqueConstraint('deck_id', 'position', name='uq_flashcard_position'),
    )
    op.create_index('ix_flashcards_deck_id', 'flashcards', ['deck_id'])
    op.create_table(
        'flashcard_learning_states', id_column(),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('card_id', sa.String(36), sa.ForeignKey('flashcards.id', ondelete='CASCADE'), nullable=False),
        sa.Column('remembered', sa.Boolean(), nullable=False), sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('owner_id', 'card_id', name='uq_flashcard_state_owner_card'),
    )
    op.create_index('ix_flashcard_learning_states_owner_id', 'flashcard_learning_states', ['owner_id'])
    op.create_index('ix_flashcard_learning_states_card_id', 'flashcard_learning_states', ['card_id'])


def downgrade():
    op.drop_table('flashcard_learning_states')
    op.drop_table('flashcards')
    op.drop_table('flashcard_decks')
    op.drop_table('quiz_attempt_answers')
    op.drop_table('quiz_attempts')
    op.drop_table('quiz_choices')
    op.drop_table('quiz_questions')
    op.drop_table('quizzes')
