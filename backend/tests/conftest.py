"""When the tests run against PostgreSQL (set DATABASE_URL), start every test with empty tables."""
import os

import pytest


@pytest.fixture(autouse=True)
def _clean_postgres():
    url = os.getenv("DATABASE_URL")
    if url:
        from app import db

        with db.connect() as c:
            c.execute("TRUNCATE users, sessions, favorites RESTART IDENTITY CASCADE")
    yield