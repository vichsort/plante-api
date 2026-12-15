"""user_plants: one active plant per identification

Adding a plant was checked in code only, so a double click could insert the same identification
twice. A partial unique index now holds it (removed plants do not count). Duplicates already in the
table are removed first, keeping the oldest.

Revision ID: f1b3d5e7a9c2
Revises: e3f5a7b9c2d4
Create Date: 2026-12-01 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f1b3d5e7a9c2'
down_revision: str | None = 'e3f5a7b9c2d4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        UPDATE user_plants SET deleted_at = now()
        WHERE deleted_at IS NULL
          AND id IN (
              SELECT id FROM (
                  SELECT id, row_number() OVER (PARTITION BY identification_id ORDER BY added_at, id) AS position
                  FROM user_plants
                  WHERE deleted_at IS NULL
              ) ranked
              WHERE position > 1
          )
    """)
    op.create_index(
        'uq_user_plants_identification_active',
        'user_plants',
        ['identification_id'],
        unique=True,
        postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_index(
        'uq_user_plants_identification_active',
        table_name='user_plants',
        postgresql_where=sa.text('deleted_at IS NULL'),
    )
