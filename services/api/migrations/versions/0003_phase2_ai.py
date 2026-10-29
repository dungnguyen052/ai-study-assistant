"""Add pgvector indexing and AI conversation history.

Revision ID: 0003_phase2_ai
Revises: 0002_document_chunks
"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = '0003_phase2_ai'
down_revision = '0002_document_chunks'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    is_postgres = bind.dialect.name == 'postgresql'
    if is_postgres:
        op.execute('CREATE EXTENSION IF NOT EXISTS vector')

    op.add_column('documents', sa.Column('indexing_status', sa.String(24), nullable=False, server_default='pending'))
    op.add_column('documents', sa.Column('indexing_error', sa.String(255), nullable=True))
    op.add_column('documents', sa.Column('embedding_model', sa.String(120), nullable=True))
    op.add_column('documents', sa.Column('embedding_dimensions', sa.Integer(), nullable=True))
    op.add_column('documents', sa.Column('indexing_started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('documents', sa.Column('indexed_at', sa.DateTime(timezone=True), nullable=True))
    vector_type = Vector(768) if is_postgres else sa.JSON()
    op.add_column('document_chunks', sa.Column('embedding', vector_type, nullable=True))
    op.add_column('document_chunks', sa.Column('embedding_model', sa.String(120), nullable=True))
    op.add_column('document_chunks', sa.Column('embedded_at', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE documents SET indexing_status = 'failed', indexing_error = 'Nội dung tài liệu chưa sẵn sàng để lập chỉ mục.' WHERE processing_status <> 'ready'")

    op.create_table(
        'conversations',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('owner_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(160), nullable=False),
        sa.Column('course_id', sa.String(36), sa.ForeignKey('courses.id', ondelete='CASCADE'), nullable=True),
        sa.Column('document_id', sa.String(36), sa.ForeignKey('documents.id', ondelete='CASCADE'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('course_id IS NULL OR document_id IS NULL', name='ck_conversations_single_scope'),
    )
    op.create_index('ix_conversations_owner_id', 'conversations', ['owner_id'])
    op.create_index('ix_conversations_course_id', 'conversations', ['course_id'])
    op.create_index('ix_conversations_document_id', 'conversations', ['document_id'])
    op.create_table(
        'chat_messages',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('conversation_id', sa.String(36), sa.ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('role', sa.String(16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('model', sa.String(120), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant')", name='ck_chat_messages_role'),
    )
    op.create_index('ix_chat_messages_conversation_id', 'chat_messages', ['conversation_id'])
    op.create_table(
        'message_citations',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('message_id', sa.String(36), sa.ForeignKey('chat_messages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('chunk_id', sa.String(36), sa.ForeignKey('document_chunks.id', ondelete='CASCADE'), nullable=False),
        sa.Column('label', sa.String(16), nullable=False),
        sa.Column('similarity', sa.Float(), nullable=False),
        sa.UniqueConstraint('message_id', 'chunk_id', name='uq_message_citation_chunk'),
    )
    op.create_index('ix_message_citations_message_id', 'message_citations', ['message_id'])
    op.create_index('ix_message_citations_chunk_id', 'message_citations', ['chunk_id'])


def downgrade():
    op.drop_table('message_citations')
    op.drop_table('chat_messages')
    op.drop_table('conversations')
    op.drop_column('document_chunks', 'embedded_at')
    op.drop_column('document_chunks', 'embedding_model')
    op.drop_column('document_chunks', 'embedding')
    op.drop_column('documents', 'indexed_at')
    op.drop_column('documents', 'indexing_started_at')
    op.drop_column('documents', 'embedding_dimensions')
    op.drop_column('documents', 'embedding_model')
    op.drop_column('documents', 'indexing_error')
    op.drop_column('documents', 'indexing_status')
    # Keep the extension installed: another application may depend on it.
