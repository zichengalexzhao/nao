from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from nao_core.config.exceptions import InitError
from nao_core.ui import ask_text

if TYPE_CHECKING:
    from ibis import BaseBackend

from .base import DatabaseConfig, Routine
from .context import DatabaseContext
from .ssh_tunnel import SSHTunnelConfig, connect_through_ssh_tunnel

SYSTEM_SCHEMAS = ("information_schema", "mysql", "performance_schema", "sys")


class MysqlDatabaseContext(DatabaseContext):
    """MySQL context with information_schema description discovery."""

    def _quote(self, name: str) -> str:
        return f"`{name}`"

    def description(self) -> str | None:
        try:
            query = f"""
                SELECT TABLE_COMMENT
                FROM information_schema.TABLES
                WHERE TABLE_SCHEMA = '{self._schema}' AND TABLE_NAME = '{self._table_name}'
            """
            row = self._conn.raw_sql(query).fetchone()  # type: ignore[union-attr]
            if row and row[0]:
                return str(row[0]).strip() or None
        except Exception:
            pass
        return None

    def columns(self) -> list[dict[str, Any]]:
        cols = super().columns()
        try:
            col_descs = self._fetch_column_descriptions()
            for col in cols:
                if desc := col_descs.get(col["name"]):
                    col["description"] = desc
        except Exception:
            pass
        return cols

    def _fetch_column_descriptions(self) -> dict[str, str]:
        query = f"""
            SELECT COLUMN_NAME, COLUMN_COMMENT
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = '{self._schema}' AND TABLE_NAME = '{self._table_name}'
        """
        rows = self._conn.raw_sql(query).fetchall()  # type: ignore[union-attr]
        return {row[0]: str(row[1]) for row in rows if row[1]}


class MysqlConfig(DatabaseConfig):
    """MySQL-specific configuration."""

    type: Literal["mysql"] = "mysql"
    host: str = Field(description="MySQL host")
    port: int = Field(default=3306, description="MySQL port")
    database: str = Field(description="Database name")
    user: str = Field(description="Username")
    password: str = Field(description="Password")
    schema_name: str | None = Field(default=None, description="Default schema (optional)")
    ssh_tunnel: SSHTunnelConfig | None = Field(default=None, description="SSH tunnel configuration (optional)")

    @classmethod
    def promptConfig(cls) -> "MysqlConfig":
        """Interactively prompt the user for MySQL configuration."""
        name = ask_text("Connection name:", default="mysql-prod") or "mysql-prod"
        host = ask_text("Host:", default="localhost") or "localhost"
        port_str = ask_text("Port:", default="3306") or "3306"

        if not port_str.isdigit():
            raise InitError("Port must be a valid integer.")

        database = ask_text("Database name:", required_field=True)
        user = ask_text("Username:", required_field=True)
        password = ask_text("Password:", password=True) or ""
        schema_name = ask_text("Default schema (optional):")

        return MysqlConfig(
            name=name,
            host=host,
            port=int(port_str),
            database=database,  # type: ignore[arg-type]
            user=user,  # type: ignore[arg-type]
            password=password,
            schema_name=schema_name,
        )

    def connect(self) -> BaseBackend:
        """Create an Ibis MySQL connection."""
        from nao_core.deps import require_database_backend

        require_database_backend("mysql")
        import ibis

        def connect_to_mysql(host: str, port: int) -> BaseBackend:
            return ibis.mysql.connect(
                host=host,
                port=port,
                database=self.database,
                user=self.user,
                password=self.password,
            )

        return connect_through_ssh_tunnel(
            self.ssh_tunnel,
            self.host,
            self.port,
            connect_to_mysql,
            "mysql",
        )

    def get_database_name(self) -> str:
        return self.database

    def get_schemas(self, conn: BaseBackend) -> list[str]:
        if self.schema_name:
            return [self.schema_name]
        list_databases = getattr(conn, "list_databases", None)
        if list_databases:
            schemas = list_databases()
            return [s for s in schemas if s not in SYSTEM_SCHEMAS]
        return []

    def create_context(self, conn: BaseBackend, schema: str, table_name: str) -> MysqlDatabaseContext:
        return MysqlDatabaseContext(conn, schema, table_name)

    def get_routines(self, conn: BaseBackend, schema: str) -> list[Routine]:
        schema_literal = "'" + schema.replace("'", "''") + "'"
        parameters = conn.raw_sql(f"""
            SELECT SPECIFIC_NAME, ROUTINE_TYPE, PARAMETER_MODE, PARAMETER_NAME, DTD_IDENTIFIER
            FROM information_schema.PARAMETERS
            WHERE SPECIFIC_SCHEMA = {schema_literal} AND ORDINAL_POSITION > 0
            ORDER BY ORDINAL_POSITION
        """).fetchall()  # type: ignore[union-attr]
        arguments: dict[tuple[str, str], list[str]] = {}
        for name, routine_type, mode, parameter, data_type in parameters:
            mode = mode if _text(routine_type) == "PROCEDURE" else None
            arguments.setdefault((name, routine_type), []).append(
                " ".join(_text(part) for part in (mode, parameter, data_type) if part)
            )

        routines = conn.raw_sql(f"""
            SELECT ROUTINE_NAME, ROUTINE_TYPE, DTD_IDENTIFIER, ROUTINE_COMMENT, ROUTINE_DEFINITION
            FROM information_schema.ROUTINES
            WHERE ROUTINE_SCHEMA = {schema_literal}
            ORDER BY ROUTINE_NAME, ROUTINE_TYPE
        """).fetchall()  # type: ignore[union-attr]
        return [
            Routine(
                name=name,
                kind=_text(routine_type).lower(),
                arguments=", ".join(arguments.get((name, routine_type), [])),
                return_type=_text(return_type) if return_type else None,
                comment=_text(comment) if comment else None,
                definition=_text(definition) if definition else None,
            )
            for name, routine_type, return_type, comment, definition in routines
        ]

    def check_connection(self) -> tuple[bool, str]:
        """Test connectivity to MySQL."""
        conn = None
        try:
            conn = self.connect()
            if self.schema_name:
                tables = conn.list_tables()
                return True, f"Connected successfully ({len(tables)} tables found)"
            if list_databases := getattr(conn, "list_databases", None):
                schemas = list_databases()
                return True, f"Connected successfully ({len(schemas)} schemas found)"
            return True, "Connected successfully"
        except Exception as e:
            return False, str(e)
        finally:
            if conn is not None:
                conn.disconnect()


def _text(value: str | bytes) -> str:
    """Some MySQL servers return information_schema text columns as binary."""
    return value.decode() if isinstance(value, bytes) else value
