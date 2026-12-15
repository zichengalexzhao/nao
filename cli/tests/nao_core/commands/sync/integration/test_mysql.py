"""Integration tests for the database sync pipeline against a real MySQL database.

Connection is configured via environment variables:
    MYSQL_HOST, MYSQL_PORT (default 3306),
    MYSQL_USER, MYSQL_PASSWORD.

The test suite is skipped entirely when MYSQL_HOST is not set.

To run locally with Docker:
    docker run -e MYSQL_ROOT_PASSWORD=naoTesting123! -p 3306:3306 mysql:8

    MYSQL_HOST=localhost MYSQL_USER=root MYSQL_PASSWORD="naoTesting123!" \\
        uv run pytest tests/nao_core/commands/sync/integration/test_mysql.py -v
"""

import os
import uuid

import ibis
import pytest

from nao_core.config.databases.mysql import MysqlConfig

from .base import USERS_PROFILING_ROWS, BaseSyncIntegrationTests, SyncTestSpec, dml_statements, with_integer_active

MYSQL_HOST = os.environ.get("MYSQL_HOST")

pytestmark = pytest.mark.skipif(MYSQL_HOST is None, reason="MYSQL_HOST not set — skipping MySQL integration tests")

_ANOTHER_SUFFIX = "_alt"


def _mysql_conn(database: str = "information_schema"):
    """Create an ibis MySQL connection for DDL operations."""
    return ibis.mysql.connect(
        host=os.environ["MYSQL_HOST"],
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        database=database,
        user=os.environ["MYSQL_USER"],
        password=os.environ.get("MYSQL_PASSWORD", ""),
    )


@pytest.fixture(scope="module")
def temp_database():
    """Create temporary databases and populate with test data, then clean up."""
    db_name = f"nao_test_{uuid.uuid4().hex[:8].lower()}"
    another_db = f"{db_name}{_ANOTHER_SUFFIX}"

    conn = _mysql_conn()

    try:
        conn.raw_sql(f"CREATE DATABASE `{db_name}`")
        conn.raw_sql(f"CREATE DATABASE `{another_db}`")
        conn.disconnect()

        # Populate main database
        conn = _mysql_conn(db_name)
        for statement in dml_statements("mysql.sql"):
            try:
                conn.raw_sql(statement).fetchall()
            except Exception:
                pass

        conn.disconnect()

        # Populate "another" database with a single table
        conn = _mysql_conn(another_db)
        conn.raw_sql("CREATE TABLE whatever (id INT NOT NULL, price DOUBLE NOT NULL)")
        conn.disconnect()

        yield db_name

    finally:
        conn = _mysql_conn()
        try:
            conn.raw_sql(f"DROP DATABASE IF EXISTS `{db_name}`")
            conn.raw_sql(f"DROP DATABASE IF EXISTS `{another_db}`")
        except Exception:
            pass
        conn.disconnect()


@pytest.fixture(scope="module")
def db_config(temp_database):
    """Build a MysqlConfig from environment variables using the temporary database."""
    return MysqlConfig(
        name="test-mysql",
        host=os.environ["MYSQL_HOST"],
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        database=temp_database,
        user=os.environ["MYSQL_USER"],
        password=os.environ.get("MYSQL_PASSWORD", ""),
        schema_name=temp_database,
    )


@pytest.fixture(scope="module")
def spec(temp_database):
    another_db = f"{temp_database}{_ANOTHER_SUFFIX}"
    return SyncTestSpec(
        db_type="mysql",
        primary_schema=temp_database,
        users_column_assertions=(
            "# users",
            f"**Dataset:** `{temp_database}`",
            "## Columns (4)",
            "- id",
            "- name",
            '"User email address"',
            "- active",
        ),
        orders_column_assertions=(
            "# orders",
            f"**Dataset:** `{temp_database}`",
            "## Columns (3)",
            "- id",
            "- user_id",
            "- amount",
        ),
        users_table_description="Registered user accounts",
        users_preview_rows=[
            {"id": 1, "name": "Alice", "email": "alice@example.com", "active": 1},
            {"id": 2, "name": "Bob", "email": None, "active": 0},
            {"id": 3, "name": "Charlie", "email": "charlie@example.com", "active": 1},
        ],
        users_profiling_rows=with_integer_active(USERS_PROFILING_ROWS, "int8"),
        schema_field="schema_name",
        another_schema=another_db,
        another_table="whatever",
        routines={
            "add_tax": (
                "## function add_tax(amount decimal(10,2))",
                "## procedure add_tax(OUT rate decimal(3,2))",
                "**Returns:** `decimal(10,2)`",
                "Adds tax to an amount",
                "RETURN amount * 1.2",
                "SET rate = 0.2",
            ),
            "archive_orders": (
                "## procedure archive_orders(IN max_id int)",
                "DELETE FROM orders WHERE id < max_id",
            ),
        },
        short_lived_routine=(
            "CREATE PROCEDURE short_lived() SELECT 'short-lived body'",
            "DROP PROCEDURE short_lived",
        ),
    )


@pytest.fixture
def execute_only_config(db_config):
    """A login that may run the routines of the test database but not read their SQL."""
    user = f"nao_reader_{uuid.uuid4().hex[:8]}"
    password = f"Reader-{uuid.uuid4().hex}"
    conn = _mysql_conn()
    try:
        conn.raw_sql(f"CREATE USER '{user}'@'%' IDENTIFIED BY '{password}'")
        conn.raw_sql(f"GRANT SELECT, EXECUTE ON `{db_config.database}`.* TO '{user}'@'%'")
        yield db_config.model_copy(update={"user": user, "password": password})
    finally:
        conn.raw_sql(f"DROP USER IF EXISTS '{user}'@'%'")
        conn.disconnect()


class TestMysqlSyncIntegration(BaseSyncIntegrationTests):
    """Verify the sync pipeline produces correct output against a live MySQL database."""

    def test_unreadable_routine_keeps_its_signature(self, tmp_path_factory, execute_only_config, spec):
        _, base = self._sync_routines(tmp_path_factory.mktemp("unreadable"), execute_only_config, spec)

        content = (base / "routine=archive_orders" / "definition.md").read_text()
        assert "## procedure archive_orders(IN max_id int)" in content
        assert "The SQL is not readable" in content
        assert "DELETE FROM orders" not in content
