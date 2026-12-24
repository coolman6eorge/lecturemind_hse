"""Обратимое скрытие курса из рабочего списка и общего календаря."""

from alembic import op

revision = "lm_002"
down_revision = "lm_001"


def upgrade() -> None:
    op.execute("ALTER TABLE courses ADD COLUMN archived boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    raise RuntimeError("Для отката приложения оставьте признак архива в БД.")
