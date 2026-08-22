"""create votes table

Revision ID: 20260822_0001
Revises:
Create Date: 2026-08-22
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260822_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE votes (
            submission_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            receipt_id uuid NOT NULL UNIQUE,
            country_codes varchar(3)[] NOT NULL,
            created_at timestamptz NOT NULL,
            user_info jsonb NOT NULL DEFAULT '{}'::jsonb
        );

        CREATE INDEX votes_country_codes_gin
            ON votes USING gin (country_codes);

        CREATE INDEX votes_created_at_btree
            ON votes (created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS votes;")
