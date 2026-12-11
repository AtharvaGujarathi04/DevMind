"""repositories.embedding_semantic: whether the embedder used for the index is a semantic model

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL = indexed before this column existed (unknown).
    op.add_column('repositories', sa.Column('embedding_semantic', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('repositories', 'embedding_semantic')
