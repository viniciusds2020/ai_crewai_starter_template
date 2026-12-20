"""Structured analytics contracts; catalog paths and credentials are operator-only."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
SourceKind = Literal["csv", "parquet", "excel", "duckdb", "sqlite", "postgresql", "sqlserver"]
Scalar = str | int | float | bool | None


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TableSpec(StrictModel):
    name: Identifier
    kind: SourceKind
    path: str | None = Field(default=None, max_length=250)
    sheet: str | None = Field(default=None, max_length=100)
    schema_name: Identifier | None = None
    source_table: Identifier | None = None
    connection_env: Identifier | None = None
    columns: dict[Identifier, str] = Field(min_length=1, max_length=32)
    description: str = Field(default="", max_length=500)
    dbt_model: str | None = Field(default=None, max_length=250)

    @model_validator(mode="after")
    def validate_source(self):
        import re
        if len({k.casefold() for k in self.columns}) != len(self.columns):
            raise ValueError("Duplicate column names.")
        for kind in self.columns.values():
            if kind not in {"VARCHAR","BIGINT","DOUBLE","BOOLEAN","DATE","TIMESTAMP"}:
                match = re.fullmatch(r"DECIMAL\(([1-9]|[12][0-9]|3[0-8]),([0-9]|[12][0-9]|3[0-8])\)", kind)
                if not match or int(match[2]) > int(match[1]):
                    raise ValueError("Unsupported column type.")
        remote = self.kind in {"postgresql", "sqlserver"}
        database = remote or self.kind in {"duckdb","sqlite"}
        if remote != bool(self.connection_env) or remote == bool(self.path):
            raise ValueError("Specify exactly the appropriate file path or connection environment variable.")
        if database != bool(self.source_table) or (self.schema_name and not database):
            raise ValueError("Database sources require a source table.")
        if (self.kind == "excel") != bool(self.sheet):
            raise ValueError("Excel sources require a sheet name.")
        return self


class CatalogSpec(StrictModel):
    tables: list[TableSpec] = Field(min_length=1,max_length=8)
    dbt_manifest: str | None = Field(default=None,max_length=250)

    @model_validator(mode="after")
    def unique(self):
        if len({t.name.casefold() for t in self.tables}) != len(self.tables):
            raise ValueError("Duplicate table aliases.")
        return self


class ColumnInfo(StrictModel):
    name: str
    type: str
    description: str = ""


class TableInfo(StrictModel):
    name: str
    kind: SourceKind
    description: str
    columns: list[ColumnInfo]
    rows: int | None = None
    dbt_model: str | None = None
    depends_on: list[str] = Field(default_factory=list)


class DataCatalog(StrictModel):
    tables: list[TableInfo]


class DataRequest(StrictModel):
    question: str | None = Field(default=None, min_length=1,max_length=1000)
    sql: str | None = Field(default=None,min_length=1,max_length=4000)
    tables: list[Identifier] | None = Field(default=None,min_length=1,max_length=8)
    max_rows: int = Field(default=100,ge=1,le=200,strict=True)

    @model_validator(mode="after")
    def one_query(self):
        if (self.question is None) == (self.sql is None):
            raise ValueError("Provide exactly one question or SQL statement.")
        if not (self.question or self.sql or "").strip():
            raise ValueError("Empty query.")
        if self.tables and len({t.casefold() for t in self.tables}) != len(self.tables):
            raise ValueError("Duplicate table aliases.")
        return self


class SQLPlan(StrictModel):
    sql: str = Field(min_length=1,max_length=4000)


class DataResult(StrictModel):
    sql: str
    columns: list[ColumnInfo]
    rows: list[list[Scalar]]
    row_count: int
    truncated: bool
    tables: list[TableInfo]
    mode: Literal["sql","text_to_sql"]
