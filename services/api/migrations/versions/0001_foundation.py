"""Foundation: student-only users, courses, notes and documents.

Revision ID: 0001_foundation
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = '0001_foundation'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('users',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('email', sa.String(255), nullable=False),
        sa.Column('full_name', sa.String(120), nullable=False),
        sa.Column('password_hash', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('email'))
    op.create_index('ix_users_email', 'users', ['email'], unique=True)
    op.create_table('courses',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(120), nullable=False),
        sa.Column('subject', sa.String(120), nullable=False),
        sa.Column('description', sa.Text, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_courses_owner_id', 'courses', ['owner_id'])
    op.create_table('notes',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('content', sa.Text, nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_notes_owner_id', 'notes', ['owner_id'])
    op.create_table('documents',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('original_name', sa.String(255), nullable=False),
        sa.Column('storage_key', sa.String(120), nullable=False),
        sa.Column('media_type', sa.String(120), nullable=False),
        sa.Column('size_bytes', sa.Integer, nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('storage_key'))
    op.create_index('ix_documents_owner_id', 'documents', ['owner_id'])


def downgrade():
    op.drop_table('documents')
    op.drop_table('notes')
    op.drop_table('courses')
    op.drop_table('users')
