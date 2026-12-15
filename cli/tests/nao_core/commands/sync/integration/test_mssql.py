"""Integration tests for the database sync pipeline against a real MSSQL database.

Connection is configured via environment variables:
    MSSQL_HOST, MSSQL_PORT (default 1433), MSSQL_USER (default sa),
    MSSQL_PASSWORD, MSSQL_DRIVER (default FreeTDS),
    MSSQL_SCHEMA (default dbo).

The test suite is skipped entirely when MSSQL_HOST is not set.

To run locally with Docker:
    docker run -e "ACCEPT_EULA=Y" -e "SA_PASSWORD=naoTesting123!" \\
        -p 1433:1433 mcr.microsoft.com/mssql/server:2022-latest

    MSSQL_HOST=localhost MSSQL_PASSWORD="naoTesting123!" \\
        MSSQL_DRIVER="/opt/homebrew/opt/freetds/lib/libtdsodbc.so" \\
        uv run pytest tests/nao_core/commands/sync/integration/test_mssql.py -v
"""

import os
import uuid

import pyodbc
import pytest

from nao_core.config.databases.mssql import MssqlConfig

from .base import BaseSyncIntegrationTests, SyncTestSpec, dml_statements

MSSQL_HOST = os.environ.get("MSSQL_HOST")

pytestmark = pytest.mark.skipif(MSSQL_HOST is None, reason="MSSQL_HOST not set — skipping MSSQL integration tests")


def _pyodbc_conn(database: str = "master") -> pyodbc.Connection:
    """Create a raw pyodbc connection with autocommit for DDL operations."""
    host = os.environ["MSSQL_HOST"]
    port = int(os.environ.get("MSSQL_PORT", "1433"))
    user = os.environ.get("MSSQL_USER", "sa")
    password = os.environ["MSSQL_PASSWORD"]
    driver = os.environ.get("MSSQL_DRIVER", "FreeTDS")

    conn = pyodbc.connect(
        driver=driver,
        server=f"{host},{port}",
        database=database,
        user=user,
        password=password,
        autocommit=True,
    )
    return conn


@pytest.fixture(scope="module")
def temp_database():
    """Create a temporary database and populate it with test data, then clean up."""
    db_name = f"nao_unit_tests_{uuid.uuid4().hex[:8].lower()}"

    # Use raw pyodbc with autocommit for DDL (MSSQL forbids CREATE/ALTER DATABASE in transactions)
    master_conn = _pyodbc_conn("master")

    try:
        master_conn.execute(f"CREATE DATABASE [{db_name}]")
        master_conn.close()

        # Populate the test database
        db_conn = _pyodbc_conn(db_name)
        for statement in dml_statements("mssql.sql"):
            try:
                db_conn.execute(statement)
            except Exception:
                pass

        db_conn.close()

        yield db_name

    finally:
        # Reconnect to master and force-drop the test database
        master_conn = _pyodbc_conn("master")
        try:
            master_conn.execute(f"ALTER DATABASE [{db_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
            master_conn.execute(f"DROP DATABASE [{db_name}]")
        except Exception:
            pass
        master_conn.close()


@pytest.fixture(scope="module")
def db_config(temp_database):
    """Build a MssqlConfig from environment variables using the temporary database."""
    return MssqlConfig(
        name="test-mssql",
        host=os.environ["MSSQL_HOST"],
        port=int(os.environ.get("MSSQL_PORT", "1433")),
        database=temp_database,
        user=os.environ.get("MSSQL_USER", "sa") or "sa",
        password=os.environ["MSSQL_PASSWORD"],
        driver=os.environ.get("MSSQL_DRIVER", "FreeTDS"),
        schema_name=os.environ.get("MSSQL_SCHEMA", "dbo"),
    )


@pytest.fixture(scope="module")
def spec():
    return SyncTestSpec(
        db_type="mssql",
        primary_schema="dbo",
        users_column_assertions=(
            "# users",
            "**Dataset:** `dbo`",
            "## Columns (4)",
            "- id",
            "- name",
            "- email",
            "- active",
        ),
        orders_column_assertions=(
            "# orders",
            "**Dataset:** `dbo`",
            "## Columns (3)",
            "- id",
            "- user_id",
            "- amount",
        ),
        schema_field="schema_name",
        another_schema="another",
        another_table="whatever",
        routines={
            "add_tax": (
                "## function add_tax(@amount decimal(10,2))",
                "**Returns:** `decimal(10,2)`",
                "Adds tax to an amount",
                "RETURN @amount * 1.2",
            ),
            "archive_orders": (
                "## procedure archive_orders(@max_id int, @label nvarchar(20), @deleted int OUTPUT)",
                "DELETE FROM dbo.orders WHERE id < @max_id",
            ),
            "recent_orders": (
                "## function recent_orders()",
                "**Returns:** `TABLE`",
                "SELECT id FROM dbo.orders",
            ),
        },
        # Longer than the 8,000 bytes a non-max column holds, to show the SQL is not cut off
        short_lived_routine=(
            f"CREATE PROCEDURE dbo.short_lived AS /* {'x' * 9000} */ SELECT 'short-lived body'",
            "DROP PROCEDURE dbo.short_lived",
        ),
    )


@pytest.fixture
def execute_only_config(db_config):
    """A login that may run the routines of the test database but not read their SQL."""
    user = f"nao_reader_{uuid.uuid4().hex[:8]}"
    password = f"Reader-{uuid.uuid4().hex}"
    master_conn = _pyodbc_conn("master")
    db_conn = _pyodbc_conn(db_config.database)
    try:
        master_conn.execute(f"CREATE LOGIN [{user}] WITH PASSWORD = '{password}'")
        db_conn.execute(f"CREATE USER [{user}] FOR LOGIN [{user}]")
        db_conn.execute(f"GRANT SELECT, EXECUTE ON SCHEMA::dbo TO [{user}]")
        yield db_config.model_copy(update={"user": user, "password": password})
    finally:
        db_conn.execute(f"DROP USER IF EXISTS [{user}]")
        db_conn.close()
        # The test's pooled session would otherwise block dropping its login
        sessions = master_conn.execute("SELECT session_id FROM sys.dm_exec_sessions WHERE login_name = ?", user)
        for session in sessions.fetchall():
            master_conn.execute(f"KILL {session.session_id}")
        master_conn.execute(f"DROP LOGIN [{user}]")
        master_conn.close()


class TestMssqlSyncIntegration(BaseSyncIntegrationTests):
    """Verify the sync pipeline produces correct output against a live MSSQL database."""

    def test_unreadable_routine_keeps_its_signature(self, tmp_path_factory, execute_only_config, spec):
        _, base = self._sync_routines(tmp_path_factory.mktemp("unreadable"), execute_only_config, spec)

        content = (base / "routine=archive_orders" / "definition.md").read_text()
        assert "## procedure archive_orders(@max_id int," in content
        assert "The SQL is not readable" in content
        assert "DELETE FROM dbo.orders" not in content
