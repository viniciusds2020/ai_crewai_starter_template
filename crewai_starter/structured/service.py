"""Materialize approved snapshots, validate a read-only plan, execute in isolated DuckDB."""
from contextlib import contextmanager, closing
from datetime import date, datetime, time
from decimal import Decimal
import math
from threading import Timer

import duckdb

from .contracts import ColumnInfo, DataCatalog, DataRequest, DataResult
from .catalog import read_catalog, selected_tables, dbt_metadata, table_info
from .sources import SAFE_DB_CONFIG, MAX_TOTAL_ROWS, MAX_TOTAL_BYTES, MAX_CELL, load_rows, quote
from .sql_guard import InvalidSQL, validate_sql
from .planner import plan_sql
from ..service import _slots
from ..settings import ConfigurationError
from ..governance.policy import assert_action, table_allowed, screen_model, GovernanceError
from ..observability import observe, traced_operation

QUERY_TIMEOUT=8
MAX_RESULT_BYTES=1024*1024


class DataError(RuntimeError):
    messages={"busy":"The service is busy; try again later.",
              "configuration":"Structured data catalog or source is unavailable.",
              "invalid_sql":"The query does not meet the approved SELECT policy.",
              "planning_failed":"The SQL planner did not produce a valid plan.",
              "query_failed":"The analytical query could not be completed within its limits."}
    def __init__(self,code):
        self.code=code
        super().__init__(self.messages[code])


@contextmanager
def snapshot(root,tables,metadata):
    allowed_models={t.dbt_model for t in tables if t.dbt_model}
    info=[]
    total_rows=total_bytes=0
    with closing(duckdb.connect(":memory:",config=SAFE_DB_CONFIG)) as db:
        for table in tables:
            rows,size=load_rows(root,table)
            total_rows+=len(rows)
            total_bytes+=size
            if total_rows>MAX_TOTAL_ROWS or total_bytes>MAX_TOTAL_BYTES:
                raise ConfigurationError("Structured catalog snapshot exceeds aggregate limits.")
            definitions=", ".join(f"{quote(c)} {t}" for c,t in table.columns.items())
            db.execute(f"CREATE TABLE {quote(table.name)} ({definitions})")
            if rows:
                db.execute("BEGIN TRANSACTION")
                db.executemany(f"INSERT INTO {quote(table.name)} VALUES ({','.join('?' for _ in table.columns)})",rows)
                db.execute("COMMIT")
            info.append(table_info(table,len(rows),metadata,allowed_models))
        db.execute("SET lock_configuration=true")
        yield db,DataCatalog(tables=info)


def _cell(v):
    if v is None or type(v) in {int,bool}:
        return v
    if type(v) is float:
        if not math.isfinite(v): return None
        return v
    if isinstance(v,(Decimal,date,datetime,time)):
        return str(v)
    if isinstance(v,str) and len(v)<=MAX_CELL:
        return v
    raise DataError("query_failed")


def _execute(db,sql,max_rows):
    timer=Timer(QUERY_TIMEOUT,db.interrupt)
    timer.daemon=True
    timer.start()
    try:
        cursor=db.execute(sql)
        columns=[ColumnInfo(name=d[0],type=str(d[1])) for d in cursor.description]
        raw=cursor.fetchmany(max_rows+1)
        rows=[]
        size=0
        for row in raw[:max_rows]:
            cells=[_cell(v) for v in row]
            size+=sum(len(str(v).encode("utf-8")) for v in cells)
            if size>MAX_RESULT_BYTES: raise DataError("query_failed")
            rows.append(cells)
        return columns,rows,len(raw)>max_rows
    finally:
        timer.cancel()
        timer.join()


def get_catalog(path=None):
    assert_action("catalog")
    if not _slots.acquire(blocking=False): raise DataError("busy")
    try:
        root,spec=read_catalog(path)
        spec=spec.model_copy(update={"tables":[t for t in spec.tables if table_allowed(t.name)]})
        metadata=dbt_metadata(root,spec)
        return describe(spec.tables,metadata)
    except DataError: raise
    except Exception:
        raise DataError("configuration") from None
    finally:
        _slots.release()


def describe(tables,metadata):
    approved_models={t.dbt_model for t in tables if t.dbt_model}
    return DataCatalog(tables=[table_info(t,None,metadata,approved_models) for t in tables])


@traced_operation("structured-flow")
def query_data(request:DataRequest,path=None):
    access=assert_action("data_query")
    if request.question is not None:
        from ..saas.limits import require_metered_model
        require_metered_model()
        screen_model(request.question)
    if not _slots.acquire(blocking=False): raise DataError("busy")
    try:
        try:
            root,spec=read_catalog(path)
            spec=spec.model_copy(update={"tables":[t for t in spec.tables if table_allowed(t.name,model=request.question is not None)]})
            candidates=selected_tables(spec,request.tables)
            metadata=dbt_metadata(root,spec)
            catalog=describe(candidates,metadata)
            sql=request.sql
            if request.question is not None:
                screen_model(catalog.model_dump_json())
                try:
                    sql=plan_sql(request.question,catalog)
                except Exception:
                    raise DataError("planning_failed") from None
            schemas={t.name:[c.name for c in t.columns] for t in catalog.tables}
            canonical,referenced=validate_sql(sql,schemas,request.max_rows)
            # Only validated, referenced tables are read. No invalid model SQL
            # can trigger a remote snapshot or arbitrary source query.
            tables=[t for t in candidates if t.name.casefold() in referenced]
            with observe("structured-snapshot",**{"langfuse.observation.type":"chain"}) as metrics:
                with snapshot(root,tables,metadata) as (db,actual):
                    metrics["starter.table_count"]=len(actual.tables)
                    metrics["starter.snapshot_rows"]=sum(t.rows for t in actual.tables)
                    with observe("structured-query",**{"langfuse.observation.type":"chain"}) as query_metrics:
                        columns,rows,truncated=_execute(db,canonical,request.max_rows)
                        query_metrics["starter.result_rows"]=len(rows)
                        query_metrics["starter.truncated"]=truncated
                    return DataResult(sql=canonical,columns=columns,rows=rows,row_count=len(rows),truncated=truncated,
                                      tables=actual.tables,mode="text_to_sql" if request.question is not None else "sql")
        except DataError: raise
        except GovernanceError: raise
        except ConfigurationError: raise DataError("configuration") from None
        except InvalidSQL: raise DataError("invalid_sql") from None
        except Exception: raise DataError("query_failed") from None
    finally:
        _slots.release()
