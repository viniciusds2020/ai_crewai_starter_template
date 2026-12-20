"""Structured SQL security, real snapshots and native CrewAI planner contracts."""
import json
import sqlite3
import sys
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock, MagicMock

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import Workbook
from fastapi.testclient import TestClient
from pydantic import ValidationError
import yaml

from crewai_starter.api import create_app
from crewai_starter.structured.contracts import DataRequest, TableSpec, SQLPlan
from crewai_starter.structured.service import query_data,get_catalog,DataError
from crewai_starter.structured.sql_guard import validate_sql,InvalidSQL
from crewai_starter.structured.sources import load_rows
from crewai_starter.structured import planner
from crewai_starter.settings import ConfigurationError


class SQLGuardTests(TestCase):
    schemas={"sales":["amount","id","date","region"],"customers":["id","region"]}
    def test_aggregates_and_join(self):
        canonical,tables=validate_sql("SELECT c.region, SUM(s.amount) AS total FROM sales s LEFT JOIN customers c ON s.id = c.id GROUP BY c.region ORDER BY total DESC",self.schemas,30)
        self.assertIn("LIMIT 31",canonical)
        self.assertEqual(tables,["sales","customers"])
        self.assertIn("LEFT JOIN",canonical)

    def test_date_case_cast_limit(self):
        for query in (
            "SELECT DATE_TRUNC('month', date) AS m, SUM(amount) FROM sales GROUP BY m",
            "SELECT CASE WHEN amount > 0 THEN 'yes' ELSE 'no' END AS label FROM sales",
            "SELECT CAST(amount AS DECIMAL(18,2)) FROM sales WHERE date >= DATE '2026-01-01'",
            "SELECT COUNT(DISTINCT id) FROM sales",
            "SELECT region FROM sales WHERE region IN ('a','b')",
        ):
            with self.subTest(query=query):
                self.assertIn("LIMIT 11",validate_sql(query,self.schemas,10)[0])
        self.assertIn("LIMIT 2",validate_sql("SELECT * FROM sales LIMIT 2",self.schemas,10)[0])

    def test_adversarial_sql_rejected(self):
        payloads=[
            "DELETE FROM sales", "DROP TABLE sales", "SELECT * FROM sales; SELECT * FROM customers",
            "SELECT * FROM sales; COPY sales TO '/tmp/out.csv'", "COPY sales TO '/tmp/out.csv'",
            "ATTACH '/tmp/private.db' AS other", "PRAGMA show_tables", "INSTALL httpfs", "LOAD httpfs",
            "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM '/etc/passwd'",
            "SELECT * FROM read_parquet('https://example.com/private.parquet')",
            "SELECT query('DELETE FROM sales') FROM sales", "SELECT * FROM query_table('sales')",
            "SELECT getenv('SECRET') FROM sales", "SELECT current_setting('home_directory') FROM sales",
            "SELECT * FROM information_schema.tables", "SELECT * FROM main.sales",
            "SELECT * FROM duckdb_tables()", "SELECT * FROM sales, customers",
            "SELECT * FROM sales CROSS JOIN customers","SELECT * FROM sales s JOIN customers c ON 1=1",
            "SELECT * FROM sales s JOIN customers c ON s.id=s.id",
            "SELECT * FROM sales NATURAL JOIN customers", "SELECT * FROM sales JOIN customers USING(id)",
            "SELECT * FROM sales UNION SELECT * FROM customers",
            "WITH t AS (SELECT * FROM sales) SELECT * FROM t",
            "SELECT * FROM sales WHERE id IN (SELECT id FROM customers)",
            "SELECT ROW_NUMBER() OVER () FROM sales", "SELECT * FROM sales USING SAMPLE 1 ROWS",
            "SELECT * INTO foo FROM sales", "SELECT rowid FROM sales", "SELECT * FROM sales LIMIT -1",
            "SELECT * FROM sales OFFSET 1", "SELECT * FROM unknown", "SELECT rowid AS rowid FROM sales",
            "SELECT * FROM sales LIMIT (SELECT 2)", "SELECT * FROM sales FOR UPDATE",
            "SELECT * FROM sales WHERE id = (SELECT id FROM customers LIMIT 1)",
        ]
        for query in payloads:
            with self.subTest(query=query),self.assertRaises(InvalidSQL):
                validate_sql(query,self.schemas,10)

    def test_comment_canonicalization(self):
        canonical,_=validate_sql("SELECT amount FROM sales -- ; DROP TABLE sales",self.schemas,5)
        self.assertNotIn("DROP",canonical)
        self.assertIn("LIMIT 6",canonical)


class StructuredTests(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.catalog=self.root/"catalog.yaml"
        (self.root/"sales.csv").write_text("id,region,amount,secret\n1,Rio,10.25,hush\n2,Rio,20.75,hush\n3,SP,8.90,hush\n")
        self.sales={"name":"sales","kind":"csv","path":"sales.csv","columns":{"id":"BIGINT","region":"VARCHAR","amount":"DECIMAL(18,2)"}}
        self.write_catalog([self.sales])
    def write_catalog(self,tables,**kwargs):
        self.catalog.write_text(yaml.safe_dump({"tables":tables,**kwargs},sort_keys=False))
    def run_query(self,sql,**kwargs):
        return query_data(DataRequest(sql=sql,**kwargs),self.catalog)

    def test_exact_decimal_aggregation_and_no_unapproved_columns(self):
        result=self.run_query("SELECT region,SUM(amount) AS total FROM sales GROUP BY region ORDER BY total DESC")
        self.assertEqual(result.rows,[["Rio","31.00"],["SP","8.90"]])
        self.assertEqual(result.tables[0].rows,3)
        self.assertFalse(result.truncated)
        self.assertNotIn("secret",result.model_dump_json())
        with self.assertRaises(DataError) as ctx: self.run_query("SELECT secret FROM sales")
        self.assertEqual(ctx.exception.code,"invalid_sql")

    def test_result_cap_and_exact_limit(self):
        result=self.run_query("SELECT id FROM sales ORDER BY id",max_rows=2)
        self.assertEqual(result.rows,[[1],[2]])
        self.assertTrue(result.truncated)
        self.assertFalse(self.run_query("SELECT id FROM sales LIMIT 1",max_rows=2).truncated)

    def test_invalid_sql_and_metadata_never_touch_source(self):
        with patch("crewai_starter.structured.service.load_rows") as source:
            self.assertIsNone(get_catalog(self.catalog).tables[0].rows)
            with self.assertRaises(DataError) as ctx:self.run_query("SELECT read_csv('/etc/passwd') FROM sales")
            self.assertEqual(ctx.exception.code,"invalid_sql")
            source.assert_not_called()

    def test_only_referenced_sources_loaded(self):
        remote={"name":"remote","kind":"postgresql","source_table":"private","connection_env":"MISSING_SECRET","columns":{"id":"BIGINT"}}
        self.write_catalog([self.sales,remote])
        self.assertEqual(self.run_query("SELECT COUNT(*) FROM sales").rows,[[3]])
        with self.assertRaises(DataError) as ctx:self.run_query("SELECT * FROM remote")
        self.assertEqual(ctx.exception.code,"configuration")

    def test_caller_table_selection_restricts_query(self):
        self.write_catalog([self.sales,{"name":"other","kind":"csv","path":"sales.csv","columns":{"id":"BIGINT"}}])
        with self.assertRaises(DataError) as ctx:self.run_query("SELECT * FROM other",tables=["sales"])
        self.assertEqual(ctx.exception.code,"invalid_sql")

    def test_excel_and_parquet(self):
        wb=Workbook()
        s=wb.active; s.title="Sales"; s.append(["id","amount"]);s.append([1,12]);s.append([2,3])
        wb.save(self.root/"sales.xlsx")
        pq.write_table(pa.table({"id":[1,2],"amount":[100,50]}),self.root/"sales.parquet")
        self.write_catalog([{"name":"excel_data","kind":"excel","path":"sales.xlsx","sheet":"Sales","columns":{"id":"BIGINT","amount":"BIGINT"}},
                            {"name":"parquet_data","kind":"parquet","path":"sales.parquet","columns":{"id":"BIGINT","amount":"BIGINT"}}])
        result=self.run_query("SELECT SUM(e.amount+p.amount) AS total FROM excel_data e JOIN parquet_data p ON e.id=p.id")
        self.assertEqual(result.rows,[[165]])

    def test_duckdb_and_sqlite_source_readonly(self):
        db=self.root/"facts.duckdb"
        with duckdb.connect(str(db)) as c:
            c.execute("CREATE TABLE facts(id INTEGER, amount INTEGER)")
            c.execute("INSERT INTO facts VALUES(1,15),(2,20)")
            c.execute("CREATE VIEW bad AS SELECT * FROM facts")
        sq=self.root/"facts.sqlite"
        with sqlite3.connect(sq) as c:
            c.execute("CREATE TABLE facts(id INTEGER,amount INTEGER)")
            c.execute("INSERT INTO facts VALUES(1,10)")
        before=db.read_bytes(),sq.read_bytes()
        self.write_catalog([{"name":"warehouse","kind":"duckdb","path":"facts.duckdb","source_table":"facts","columns":{"id":"BIGINT","amount":"BIGINT"}},
                            {"name":"snapshot","kind":"sqlite","path":"facts.sqlite","source_table":"facts","columns":{"id":"BIGINT","amount":"BIGINT"}}])
        self.assertEqual(self.run_query("SELECT SUM(amount) FROM warehouse").rows,[[35]])
        self.assertEqual(self.run_query("SELECT SUM(amount) FROM snapshot").rows,[[10]])
        self.assertEqual(before,(db.read_bytes(),sq.read_bytes()))
        self.write_catalog([{"name":"bad","kind":"duckdb","path":"facts.duckdb","source_table":"bad","columns":{"id":"BIGINT"}}])
        with self.assertRaises(DataError):self.run_query("SELECT * FROM bad")

    def test_no_silent_snapshot_truncation_and_precision_loss(self):
        with patch("crewai_starter.structured.sources.MAX_ROWS",2):
            with self.assertRaises(DataError) as ctx:self.run_query("SELECT SUM(amount) FROM sales")
        self.assertEqual(ctx.exception.code,"configuration")
        (self.root/"sales.csv").write_text("id,region,amount\n1,Rio,1.001\n")
        with self.assertRaises(DataError):self.run_query("SELECT * FROM sales")

    def test_file_traversal_and_symlink_rejected(self):
        for path in ("../secret.csv","/etc/passwd"):
            self.write_catalog([{**self.sales,"path":path}])
            with self.assertRaises(DataError):self.run_query("SELECT * FROM sales")
        (self.root/"linked.csv").symlink_to(self.root/"sales.csv")
        self.write_catalog([{**self.sales,"path":"linked.csv"}])
        with self.assertRaises(DataError):self.run_query("SELECT * FROM sales")

    def test_dbt_metadata_only_no_compiled_sql(self):
        (self.root/"manifest.json").write_text(json.dumps({"nodes":{"model.demo.sales":{"description":"Sales facts","compiled_code":"SELECT 'private-key'","columns":{"amount":{"description":"BRL revenue"}},"depends_on":{"nodes":["model.hidden"]}}}}))
        self.write_catalog([{**self.sales,"dbt_model":"model.demo.sales"}],dbt_manifest="manifest.json")
        result=get_catalog(self.catalog)
        self.assertIn("BRL revenue",result.model_dump_json())
        self.assertNotIn("private-key",result.model_dump_json())
        self.assertEqual(result.tables[0].depends_on,[])

    @patch("crewai_starter.structured.service.plan_sql",return_value="SELECT SUM(amount) FROM sales")
    def test_text_to_sql_uses_schema_only_then_validates(self,plan):
        result=query_data(DataRequest(question="total de vendas"),self.catalog)
        self.assertEqual(result.rows,[["39.90"]])
        self.assertEqual(result.mode,"text_to_sql")
        self.assertIsNone(plan.call_args.args[1].tables[0].rows)
        self.assertNotIn("hush",plan.call_args.args[1].model_dump_json())
        plan.return_value="DROP TABLE sales"
        with patch("crewai_starter.structured.service.load_rows") as load:
            with self.assertRaises(DataError) as ctx:query_data(DataRequest(question="delete"),self.catalog)
        self.assertEqual(ctx.exception.code,"invalid_sql")
        load.assert_not_called()

    def test_api_auth_and_validation(self):
        key="test_"+"x"*32
        with patch.dict(os.environ,{"STARTER_DATA_CATALOG":str(self.catalog)}):
            with TestClient(create_app(key)) as client:
                self.assertEqual(client.get("/v1/data/catalog").status_code,401)
                headers={"X-API-Key":key}
                self.assertEqual(client.get("/v1/data/catalog",headers=headers).status_code,200)
                result=client.post("/v1/data/query",headers=headers,json={"sql":"SELECT COUNT(*) FROM sales"})
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.json()["rows"],[[3]])
                self.assertEqual(client.post("/v1/data/query",headers=headers,json={"sql":"DROP TABLE sales"}).status_code,422)
                self.assertEqual(client.post("/v1/data/query",headers=headers,json={"sql":"SELECT * FROM sales","path":"/etc/passwd"}).status_code,422)

    def test_planner_native_crew_toolfree(self):
        with patch.dict(os.environ,{"GROQ_API_KEY":"fake-key"}):
            crew=planner.build_sql_crew()
        self.assertEqual(len(crew.agents),1)
        self.assertFalse(crew.agents[0].tools)
        self.assertIs(crew.tasks[0].output_pydantic,SQLPlan)


class RemoteTests(TestCase):
    def test_postgres_fixed_read_only_query(self):
        spec=TableSpec(name="x",kind="postgresql",connection_env="TEST_DSN",source_table="sales",columns={"id":"BIGINT"})
        conn=MagicMock();cursor=conn.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchmany.side_effect=[[(1,)],[]]
        connect=Mock(return_value=conn)
        with patch.dict(os.environ,{"TEST_DSN":"secret"}),patch.dict(sys.modules,{"psycopg":SimpleNamespace(connect=connect)}):
            rows,_=load_rows(Path("."),spec)
        self.assertEqual(rows,[(1,)])
        self.assertIn("default_transaction_read_only=on",connect.call_args.kwargs["options"])
        self.assertEqual(cursor.execute.call_args.args[0],'SELECT "id" FROM "public"."sales" LIMIT 10001')

    def test_sqlserver_fixed_select_and_rollback(self):
        spec=TableSpec(name="x",kind="sqlserver",connection_env="TEST_DSN",source_table="sales",columns={"id":"BIGINT"})
        conn=MagicMock();cursor=conn.cursor.return_value
        cursor.fetchmany.side_effect=[[(1,)],[]]
        with patch.dict(os.environ,{"TEST_DSN":"secret"}),patch.dict(sys.modules,{"pyodbc":SimpleNamespace(connect=Mock(return_value=conn))}):
            rows,_=load_rows(Path("."),spec)
        self.assertEqual(rows,[(1,)])
        self.assertEqual(cursor.execute.call_args.args[0],"SELECT TOP (10001) [id] FROM [dbo].[sales]")
        conn.rollback.assert_called_once()
