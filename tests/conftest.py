"""
Pytest configuration and fixtures for RSMate tests.

Two tiers:
- Unit tests use FakeRedshift (tests/fakes.py) and need no database.
- Integration tests use the Postgres "Redshift emulator" (see
  docker-compose.yml). When no emulator is reachable they are skipped,
  unless RSMATE_REQUIRE_EMULATOR=1 (set in CI) -- then unreachable means
  failure, so CI can never silently go green without running them.
"""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakes import FakeRedshift  # noqa: E402

from redshift.database import Redshift  # noqa: E402


def emulator_params():
    return dict(
        host=os.getenv("REDSHIFT_HOST", "localhost"),
        port=int(os.getenv("REDSHIFT_PORT", "5439")),
        database=os.getenv("REDSHIFT_DB", "dev"),
        user=os.getenv("REDSHIFT_USER", "admin"),
        password=os.getenv("REDSHIFT_PASSWORD", "Admin123!"),
    )


@pytest.fixture
def fake_rs():
    """Recording FakeRedshift for SQL-generation unit tests."""
    return FakeRedshift()


@pytest.fixture(scope="session")
def db_connection():
    """Direct psycopg2 connection to the Postgres emulator."""
    psycopg2 = pytest.importorskip("psycopg2")
    params = emulator_params()
    # CI starts the emulator as a service with a healthcheck, but give it
    # a few seconds anyway. Locally, fail fast and skip.
    wait = int(os.getenv("RSMATE_EMULATOR_WAIT", "10"))
    deadline = time.time() + wait
    last_error = None
    while True:
        try:
            conn = psycopg2.connect(
                connect_timeout=2,
                options="-c search_path=public,pg_catalog",
                **params,
            )
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
            break
        except Exception as e:  # psycopg2.OperationalError and friends
            last_error = e
            if time.time() >= deadline:
                msg = (
                    f"Redshift emulator not reachable at "
                    f"{params['host']}:{params['port']} ({last_error}). "
                    f"Start it with: docker compose up -d"
                )
                if os.getenv("RSMATE_REQUIRE_EMULATOR") == "1":
                    raise RuntimeError(msg)
                pytest.skip(msg)
            time.sleep(1)

    yield conn
    conn.close()


@pytest.fixture(scope="function")
def seeded_db(db_connection):
    """Emulator connection with fixtures applied; verifies schema exists."""
    cursor = db_connection.cursor()
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
        "WHERE table_name = '_pg_users')"
    )
    schema_exists = cursor.fetchone()[0]
    cursor.close()
    if not schema_exists:
        raise RuntimeError(
            "Emulator schema not initialized. Apply tests/fixtures/"
            "init_schema.sql and seed_data.sql (docker compose does this "
            "automatically on first start)."
        )
    yield db_connection
    db_connection.rollback()


@pytest.fixture
def rs_database():
    """Real Redshift params object pointed at the emulator.

    Note: redshift_connector speaks the Redshift wire protocol; the
    emulator is plain Postgres, so integration tests query it via
    psycopg2 (seeded_db) rather than through this object.
    """
    p = emulator_params()
    return Redshift(host=p["host"], port=p["port"], name=p["database"],
                    user=p["user"], pwd=p["password"])


@pytest.fixture
def session_dict():
    """Fresh session dictionary for session-helper tests."""
    return {}
