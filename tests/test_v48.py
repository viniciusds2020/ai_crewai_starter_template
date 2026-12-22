"""Operational observability: deterministic clocks, no external model or monitor."""
import io
import json
from contextlib import redirect_stdout
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.operations import service as ops
from crewai_starter.platform import store as jobs
from crewai_starter.processes import store as processes
from crewai_starter.governance.policy import GovernanceError
from crewai_starter.ops import main

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,21,0,14,tzinfo=timezone.utc)
A="a"*40
ADMIN="c"*40
OTHER="d"*40


class OperationalTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.profile=root/"profile.json"
        self.profile.write_bytes((ROOT/"examples/operations/profile.json").read_bytes())
        config={"STARTER_OPERATIONAL_OBSERVABILITY":"on","STARTER_OPERATIONAL_PROFILE":str(self.profile),
          "STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off",
          "STARTER_GOVERNANCE_POLICY":str(ROOT/"examples/saas/policy.yaml"),
          "STARTER_GOVERNANCE_AUDIT":str(root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":A,"STARTER_PRINCIPAL_DEMO_B":"b"*40,
          "STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,"STARTER_PRINCIPAL_DEMO_B_ADMIN":OTHER}
        env=patch.dict(os.environ,config);env.start();self.addCleanup(env.stop)
        clock=patch.object(ops,"clock",return_value=NOW);clock.start();self.addCleanup(clock.stop)
        self.client=TestClient(create_app("unused"*8))

    def report(self,key=ADMIN,body=None):
        return self.client.post("/v1/operations/report",headers={"X-API-Key":key},json={"days":1} if body is None else body)

    def test_boundaries_and_real_http_metrics(self):
        self.assertEqual(self.report(A).status_code,403)
        self.assertEqual(self.report("x"*40).status_code,401)
        self.assertEqual(self.report(body={"days":1,"tenant":"demo_b"}).status_code,422)
        self.assertEqual(self.report(body={"days":2}).status_code,422)
        self.assertEqual(self.client.get("/v1/saas/plan",headers={"X-API-Key":ADMIN}).status_code,200)
        self.assertEqual(self.client.get("/v1/saas/plan",headers={"X-API-Key":OTHER}).status_code,200)
        for _ in range(2):
            result=self.report().json()
            self.assertEqual(result["tenant"],"demo_a")
            self.assertEqual(result["api"]["successful"],1)
            self.assertEqual(result["objectives"]["api_p95_ms"]["status"],"no_data")
        self.assertEqual(self.report(OTHER).json()["api"]["successful"],1)
        with patch.dict(os.environ,{"STARTER_OPERATIONAL_OBSERVABILITY":"off"}):
            self.assertEqual(self.report().status_code,404)

    def test_histogram_error_rates_and_isolation(self):
        for i in range(19):
            ops.observe("demo_a",200,100)
        ops.observe("demo_a",201,800)
        ops.observe("demo_a",429,900)
        ops.observe("demo_a",503,900)
        ops.observe("demo_b",200,5)
        r=self.report().json()
        self.assertEqual(r["api"]["p95_upper_ms"],100)
        self.assertEqual(r["api"]["success_bps"],9523)
        self.assertEqual(r["api"]["client_errors"],1)
        self.assertEqual(r["objectives"]["api_success_bps"]["status"],"fail")
        self.assertEqual(r["objectives"]["api_p95_ms"]["status"],"pass")
        for _ in range(20):
            ops.observe("demo_a",200,100000)
        r=self.report().json()
        self.assertTrue(r["api"]["p95_overflow"])
        self.assertEqual(r["objectives"]["api_p95_ms"]["status"],"fail")
        self.assertEqual(self.report(OTHER).json()["api"]["successful"],1)

    def test_cohorts_and_human_rejection(self):
        created="2026-12-21T00:00:00+00:00"
        started="2026-12-21T00:00:01+00:00"
        ended="2026-12-21T00:00:03+00:00"
        updated="2026-12-21T00:10:00+00:00"
        with processes.db() as conn:
            for id,tenant,status in (("a","demo_a","rejected"),("b","demo_a","failed"),("c","demo_b","approved")):
                conn.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (id,tenant,"private-principal","private-revision","legal_research","private topic","synthetic",status,created,updated,started,None,None,"private error"))
                conn.execute("INSERT INTO events VALUES(?,?,?)",(id,"failed" if status=="failed" else "review",ended))
            conn.execute("INSERT INTO processes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a","demo_a","private-principal","private-revision","event","private payload","completed","end",None,created,updated,None))
        r=self.report().json()
        self.assertEqual(r["jobs"]["execution_success_bps"],5000)
        self.assertEqual(r["jobs"]["queue_p95_ms"],1000)
        self.assertEqual(r["jobs"]["execution_p95_ms"],2000)
        self.assertEqual(r["processes"]["end_to_end_p95_ms"],600000)
        self.assertNotIn("private",json.dumps(r))
        self.assertEqual(self.report(OTHER).json()["jobs"]["states"]["approved"],1)

    def test_readiness_coverage_and_first_sample(self):
        r=ops.operator_status(1)
        self.assertEqual(r["expected_slots"],3)
        self.assertIsNone(r["observed_readiness_bps"])
        with patch("crewai_starter.ops.preflight",return_value={"ready":True}):
            self.assertTrue(ops.sample()["ready"])
        with patch("crewai_starter.ops.preflight",return_value={"ready":False}):
            self.assertTrue(ops.sample()["ready"])
        r=ops.operator_status(1)
        self.assertEqual(r["missing_slots"],2)
        self.assertEqual(r["observed_readiness_bps"],10000)
        self.assertEqual(r["objective"]["status"],"no_data")

    def test_actual_http_failures_and_cli(self):
        with patch("crewai_starter.api.saas.plan",side_effect=HTTPException(503,"synthetic")):
            self.assertEqual(self.client.get("/v1/saas/plan",headers={"X-API-Key":ADMIN}).status_code,503)
        with patch("crewai_starter.api.saas.plan",side_effect=HTTPException(429,"synthetic")):
            self.assertEqual(self.client.get("/v1/saas/plan",headers={"X-API-Key":ADMIN}).status_code,429)
        r=self.report().json()
        self.assertEqual(r["api"]["server_errors"],1)
        self.assertEqual(r["api"]["client_errors"],1)
        self.assertEqual(r["api"]["success_bps"],0)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["operational-report","--tenant","demo_a","--days","1"]),0)
        self.assertEqual(json.loads(out.getvalue())["tenant"],"demo_a")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["operational-status","--days","1"]),0)
        self.assertEqual(json.loads(out.getvalue())["missing_slots"],3)

    def test_retention_and_coverage_objective(self):
        with jobs.db() as conn:
            ops.init(conn)
            conn.execute("INSERT INTO operational_api_daily VALUES(?,?,?,?,?,?)",("demo_a","2026-10-01",1,0,0,json.dumps([1]+[0]*10)))
        ops.observe("demo_a",200,1)
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM operational_api_daily").fetchone()[0],1)
        with patch("crewai_starter.ops.preflight",return_value={"ready":True}):
            for minute in (1,6,11):
                with patch.object(ops,"clock",return_value=NOW.replace(minute=minute)):
                    ops.sample()
        r=ops.operator_status(1)
        self.assertEqual(r["coverage_bps"],10000)
        self.assertEqual(r["objective"]["status"],"pass")

    def test_invalid_profile_and_telemetry_failure(self):
        self.profile.write_text("{}")
        self.assertEqual(self.report().status_code,503)
        with self.assertRaises(GovernanceError):
            ops.operator_status(1)
        with patch.object(ops,"observe",side_effect=RuntimeError("private")):
            with self.assertLogs(ops.log,level="WARNING") as records:
                result=self.client.get("/v1/saas/plan",headers={"X-API-Key":ADMIN})
            self.assertEqual(result.status_code,200)
            self.assertNotIn("private",str(records.output))


if __name__=="__main__":
    unittest.main()
