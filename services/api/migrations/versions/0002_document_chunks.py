"""Add document processing state and RAG-ready text chunks.

Revision ID: 0002_document_chunks
Revises: 0001_foundation
"""
from alembic import op
import sqlalchemy as sa

revision = '0002_document_chunks'
down_revision = '0001_foundation'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('documents', sa.Column('processing_status', sa.String(24), nullable=False, server_default='unprocessed'))
    op.add_column('documents', sa.Column('processing_error', sa.String(255), nullable=True))
    op.create_table(
        'document_chunks',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('document_id', sa.String(36), sa.ForeignKey('documents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='SET NULL'), nullable=True),
        sa.Column('chunk_index', sa.Integer, nullable=False),
        sa.Column('content', sa.Text, nullable=False),
        sa.Column('page_number', sa.Integer, nullable=True),
        sa.Column('start_offset', sa.Integer, nullable=False),
        sa.Column('end_offset', sa.Integer, nullable=False),
    )
    op.create_index('ix_document_chunks_document_id', 'document_chunks', ['document_id'])
    op.create_index('ix_document_chunks_owner_id', 'document_chunks', ['owner_id'])
    op.create_index('ix_document_chunks_course_id', 'document_chunks', ['course_id'])


def downgrade():
    op.drop_table('document_chunks')
    op.drop_column('documents', 'processing_error')
    op.drop_column('documents', 'processing_status')
