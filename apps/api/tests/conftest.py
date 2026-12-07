"""Shared test fixtures.

Database tests run against a separate `<db>_test` database on the same server
as HIREHOUND_DATABASE_URL, created fresh and migrated with Alembic once per
test run. Each test runs inside a transaction that is rolled back afterwards.

No database reachable: database tests are skipped locally, but fail in CI.
"""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.config import Settings

API_DIR = Path(__file__).resolve().parents[1]


def _test_db_url() -> URL | None:
    try:
        url = make_url(Settings().database_url.get_secret_value())
    except Exception:  # no database_url configured
        return None
    return url.set(database=f"{url.database}_test")


def _psycopg_dsn(url: URL, database: str) -> str:
    """SQLAlchemy URL -> plain psycopg connection string for another database."""
    plain = url.set(drivername="postgresql", database=database)
    return plain.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def migrated_db_url() -> Iterator[str]:
    url = _test_db_url()
    if url is None or url.database is None:
        if os.environ.get("CI"):
            pytest.fail("HIREHOUND_DATABASE_URL must be set in CI")
        pytest.skip("no HIREHOUND_DATABASE_URL: run `docker compose up -d` and set up .env")

    test_db = url.database
    try:
        admin = psycopg.connect(_psycopg_dsn(url, "postgres"), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"database not reachable ({error.__class__.__name__}): docker compose up -d")

    # Fresh test database every run (only ever the *_test one)
    name = sql.Identifier(test_db)
    with admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))

    rendered = url.render_as_string(hide_password=False)
    config = Config(API_DIR / "alembic.ini")
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", rendered.replace("%", "%%"))
    config.attributes["configure_logger"] = False  # keep pytest's log output clean
    command.upgrade(config, "head")

    yield rendered


@pytest.fixture
async def session(migrated_db_url: str) -> AsyncIterator[AsyncSession]:
    """A session whose changes are rolled back after each test."""
    engine = create_async_engine(migrated_db_url)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        # Savepoints: code under test may commit; the outer rollback still undoes it
        async with AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as db_session:
            yield db_session
        await transaction.rollback()
    await engine.dispose()
