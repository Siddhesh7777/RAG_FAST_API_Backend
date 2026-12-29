from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver

from app.db import pool

schema = (Path(__file__).parent / "schema.sql").read_text()

with pool.connection() as conn:
    conn.execute(schema)  # our own tables

PostgresSaver(pool).setup()  # LangGraph's chat memory tables

with pool.connection() as conn:
    rows = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ).fetchall()

print("tables:", [r["tablename"] for r in rows])
pool.close()
