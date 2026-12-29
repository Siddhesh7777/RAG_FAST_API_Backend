"""Runs before any test: point the app at the test database, never the real one."""

import os
from pathlib import Path
from urllib.parse import urlparse

import pytest
from dotenv import dotenv_values

env = dotenv_values(".env")
test_url = os.getenv("TEST_DATABASE_URL") or env.get("TEST_DATABASE_URL")
if not test_url:
    pytest.exit("Set TEST_DATABASE_URL in .env before running the tests", 1)
name = urlparse(test_url).path.lstrip("/")
if not name.endswith("_test"):
    pytest.exit(f"Refusing to run: '{name}' is not a test database", 1)
os.environ["DATABASE_URL"] = test_url

# Keep these two imports BELOW the line above.
from langgraph.checkpoint.postgres import PostgresSaver  # noqa: E402

from app.db import pool  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def tables():
    with pool.connection() as conn:
        connected = conn.info.dbname
        if not connected.endswith("_test"):
            pytest.exit(f"Refusing to run: connected to '{connected}'", 1)
        conn.execute(Path("app/schema.sql").read_text())
    PostgresSaver(pool).setup()
