from alembic import context

from lecturemind.db import engine

with engine.begin() as conn:
    conn.exec_driver_sql("SELECT pg_advisory_xact_lock(4836901)")
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()
