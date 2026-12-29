from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings
import atexit

pool = ConnectionPool(
    settings.database_url,
    min_size=0,  # start even if the database is asleep
    max_size=5,  # at most 5 connections open at once
    open=True,
    check=ConnectionPool.check_connection,  # replace dead connections
    kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": None},
)

atexit.register(pool.close)
