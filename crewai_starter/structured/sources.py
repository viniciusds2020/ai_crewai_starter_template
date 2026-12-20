"""Strictly bounded snapshots from approved sources. Model SQL never touches source systems."""
from contextlib import closing
import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
import math
import os
import re
import sqlite3
from zipfile import ZipFile
from pathlib import Path

import duckdb

from .catalog import safe_path
from ..settings import ConfigurationError

MAX_ROWS = 10000
MAX_TOTAL_ROWS = 40000
MAX_CELL = 4096
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_UNCOMPRESSED = 64 * 1024 * 1024

SAFE_DB_CONFIG = {
    "enable_external_access":"false", "autoload_known_extensions":"false",
    "autoinstall_known_extensions":"false", "allow_community_extensions":"false",
    "python_enable_replacements":"false", "threads":"1", "memory_limit":"128MB",
    "max_temp_directory_size":"0B",
}


def quote(name):
    # Catalog identifiers are independently constrained; quote defensively.
    return '"' + name.replace('"','""') + '"'


def _indexes(header, columns):
    if len(header) > 256 or len(set(header)) != len(header) or any(c not in header for c in columns):
        raise ConfigurationError("Source headers do not match the approved columns.")
    return [header.index(c) for c in columns]


def _csv(path, spec):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        reader = csv.reader(stream,strict=True)
        header = next(reader,[])
        indices = _indexes(header,list(spec.columns))
        for row in reader:
            if len(row)!=len(header):
                raise ConfigurationError("Malformed CSV row.")
            yield [row[i] if row[i] != "" else None for i in indices]


def _excel(path,spec):
    from openpyxl import load_workbook
    with ZipFile(path) as archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_UNCOMPRESSED:
            raise ConfigurationError("Excel uncompressed size exceeds the limit.")
    book = load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        sheet = book[spec.sheet]
        if (sheet.max_column or 0)>256 or (sheet.max_row or 0)>MAX_ROWS+1:
            raise ConfigurationError("Excel sheet exceeds its dimensions limit.")
        iterator = sheet.iter_rows(values_only=True)
        header = list(next(iterator,[]))
        indices = _indexes(header,list(spec.columns))
        for row in iterator:
            if any(value is not None for value in row):
                yield [row[i] if i<len(row) else None for i in indices]
    finally:
        book.close()


def _parquet(path,spec):
    import pyarrow.parquet as pq
    reader = pq.ParquetFile(path)
    metadata = reader.metadata
    if metadata.num_rows>MAX_ROWS or sum(metadata.row_group(i).total_byte_size for i in range(metadata.num_row_groups))>MAX_UNCOMPRESSED:
        raise ConfigurationError("Parquet exceeds the row or decompressed size limit.")
    _indexes(reader.schema_arrow.names,list(spec.columns))
    for batch in reader.iter_batches(batch_size=256,columns=list(spec.columns)):
        columns=[batch.column(batch.schema.get_field_index(c)).to_pylist() for c in spec.columns]
        yield from zip(*columns)


def _duckdb(path,spec):
    schema=spec.schema_name or "main"
    with closing(duckdb.connect(str(path),read_only=True,config=SAFE_DB_CONFIG)) as source:
        found=source.execute("SELECT table_type FROM information_schema.tables WHERE table_catalog=current_database() AND table_schema=? AND table_name=?",
                             [schema,spec.source_table]).fetchone()
        if found!=("BASE TABLE",):
            raise ConfigurationError("DuckDB source must be an approved base table.")
        query=f"SELECT {', '.join(map(quote,spec.columns))} FROM {quote(schema)}.{quote(spec.source_table)} LIMIT {MAX_ROWS+1}"
        cursor=source.execute(query)
        while rows:=cursor.fetchmany(256):
            yield from rows


def _sqlite(path,spec):
    if spec.schema_name not in {None,"main"} or any(Path(str(path)+suffix).exists() for suffix in ("-wal","-journal")):
        raise ConfigurationError("SQLite source must be a checkpointed standalone snapshot.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as source:
        source.execute("PRAGMA trusted_schema=OFF")
        source.execute("PRAGMA query_only=ON")
        found=source.execute("SELECT type FROM pragma_table_list WHERE schema='main' AND name=?",[spec.source_table]).fetchone()
        if found!=("table",):
            raise ConfigurationError("SQLite source must be an approved base table.")
        query=f"SELECT {', '.join(map(quote,spec.columns))} FROM {quote(spec.source_table)} LIMIT {MAX_ROWS+1}"
        cursor=source.execute(query)
        while rows:=cursor.fetchmany(256):
            yield from rows


def _remote(spec):
    """Only fixed SELECT with approved identifiers; no generated SQL at remote DB."""
    dsn=os.getenv(spec.connection_env or "")
    if not dsn:
        raise ConfigurationError("Remote data connection is not configured.")
    cols=", ".join(map(quote,spec.columns))
    if spec.kind=="postgresql":
        import psycopg
        schema=spec.schema_name or "public"
        with psycopg.connect(dsn,connect_timeout=10,options="-c statement_timeout=10000 -c default_transaction_read_only=on") as conn:
            conn.read_only=True
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {cols} FROM {quote(schema)}.{quote(spec.source_table)} LIMIT {MAX_ROWS+1}")
                while rows:=cursor.fetchmany(256):
                    yield from rows
    else:
        import pyodbc
        # ApplicationIntent alone is NOT authorization; require a SELECT-only account.
        # ODBC connection strings are operator-managed, never from the request.
        schema=spec.schema_name or "dbo"
        with closing(pyodbc.connect(dsn,timeout=10,autocommit=False)) as conn:
            conn.timeout=10
            with closing(conn.cursor()) as cursor:
                cursor.execute(f"SELECT TOP ({MAX_ROWS+1}) {', '.join('['+c+']' for c in spec.columns)} FROM [{schema}].[{spec.source_table}]")
                while rows:=cursor.fetchmany(256):
                    yield from rows
            conn.rollback()


def _value(value,kind):
    if value is None:
        return None
    # Reject structured values and binary blobs rather than stringify hidden fields.
    if not isinstance(value,(str,bool,int,float,Decimal,date,datetime)) or len(str(value))>MAX_CELL:
        raise ConfigurationError("Unsupported or oversized source cell.")
    if kind=="VARCHAR":
        return str(value)
    if kind=="BOOLEAN":
        if isinstance(value,bool): return value
        if str(value).lower() in {"true","false","0","1"}: return str(value).lower() in {"true","1"}
        raise ValueError()
    if kind=="BIGINT":
        if isinstance(value,bool): raise ValueError()
        parsed=Decimal(str(value))
        if not parsed.is_finite() or parsed!=parsed.to_integral_value() or not -(2**63)<=parsed<2**63: raise ValueError()
        return int(parsed)
    if kind=="DOUBLE":
        parsed=float(value)
        if not math.isfinite(parsed): raise ValueError()
        return parsed
    if kind.startswith("DECIMAL("):
        precision,scale=map(int,re.findall(r"\d+",kind))
        parsed=Decimal(str(value))
        with localcontext() as ctx:
            ctx.prec=80
            if not parsed.is_finite() or abs(parsed)>=Decimal(10)**(precision-scale) or parsed.quantize(Decimal(1).scaleb(-scale))!=parsed:
                raise ValueError()
        return parsed
    if kind=="DATE":
        if isinstance(value,datetime): raise ValueError()
        return value if isinstance(value,date) else date.fromisoformat(str(value))
    if kind=="TIMESTAMP":
        parsed=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
        if parsed.tzinfo is not None: raise ValueError()
        return parsed
    raise ValueError()


def load_rows(root,spec):
    """Reject overlarge sources instead of sampling them and misreporting aggregates."""
    try:
        if spec.kind in {"postgresql","sqlserver"}:
            iterator=_remote(spec)
        else:
            path=safe_path(root,spec.path)
            suffix={"csv":".csv","excel":".xlsx","parquet":".parquet","duckdb":".duckdb","sqlite":".sqlite"}[spec.kind]
            if path.suffix.lower()!=suffix:
                raise ConfigurationError("Source file extension does not match its catalog type.")
            iterator={"csv":_csv,"excel":_excel,"parquet":_parquet,"duckdb":_duckdb,"sqlite":_sqlite}[spec.kind](path,spec)
        rows=[]
        size=0
        with closing(iterator):
            for raw in iterator:
                if len(rows)>=MAX_ROWS:
                    raise ConfigurationError("Data source exceeds the row limit; prepare a smaller approved snapshot.")
                if len(raw)!=len(spec.columns):
                    raise ConfigurationError("Source columns do not match the catalog.")
                row=tuple(_value(v,t) for v,t in zip(raw,spec.columns.values()))
                size+=sum(len(str(v).encode("utf-8")) for v in row)
                if size>MAX_TOTAL_BYTES:
                    raise ConfigurationError("Data source exceeds its byte limit.")
                rows.append(row)
        return rows,size
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Data source unavailable or values do not match the declared schema.") from None
