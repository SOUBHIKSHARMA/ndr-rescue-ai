"""Allow Bangla (bn), Marathi (mr), and Telugu (te) in language CHECK constraints."""
from typing import Sequence, Union

from alembic import op

revision: str = "a7c9e2b4d105"
down_revision: Union[str, Sequence[str], None] = "10bfd578611c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _replace_language_check(table: str, allowed_values: str) -> None:
    op.execute(f"""
    DO $$
    DECLARE
        r RECORD;
    BEGIN
        FOR r IN (
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON c.conrelid = t.oid
            WHERE t.relname = '{table}'
              AND c.contype = 'c'
              AND pg_get_constraintdef(c.oid) ILIKE '%language%'
        ) LOOP
            EXECUTE format('ALTER TABLE {table} DROP CONSTRAINT %I', r.conname);
        END LOOP;
    END $$;
    """)
    op.create_check_constraint(
        f"ck_{table}_language",
        table,
        f"language IS NULL OR language IN ({allowed_values})",
    )


def upgrade() -> None:
    allowed = "'en', 'hi', 'hinglish', 'ta', 'bn', 'mr', 'te'"
    _replace_language_check("conversations", allowed)
    _replace_language_check("messages", allowed)


def downgrade() -> None:
    allowed = "'en', 'hi', 'hinglish', 'ta'"
    _replace_language_check("conversations", allowed)
    _replace_language_check("messages", allowed)