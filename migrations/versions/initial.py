from pathlib import Path

from alembic import op

revision = "lm_001"
down_revision = None


def upgrade() -> None:
    for sql in Path(__file__).with_suffix(".sql").read_text().split(";"):
        if sql.strip():
            op.execute(sql)


def downgrade() -> None:
    raise RuntimeError("Вместо удаления данных восстановите согласованный снимок")
