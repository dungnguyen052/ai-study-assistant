"""Link targeted review attempts to the submitted results they review."""
from alembic import op
import sqlalchemy as sa

revision = '0006_attempt_review'
down_revision = '0005_practice'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('practice_attempts') as batch:
        batch.add_column(sa.Column('source_attempt_id', sa.String(36)))
        batch.create_foreign_key(
            'fk_practice_attempts_source_attempt_id', 'practice_attempts',
            ['source_attempt_id'], ['id'], ondelete='SET NULL',
        )
        batch.create_index('ix_practice_attempts_source_attempt_id', ['source_attempt_id'])


def downgrade():
    with op.batch_alter_table('practice_attempts') as batch:
        batch.drop_index('ix_practice_attempts_source_attempt_id')
        batch.drop_constraint('fk_practice_attempts_source_attempt_id', type_='foreignkey')
        batch.drop_column('source_attempt_id')
