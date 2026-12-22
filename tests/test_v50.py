"""Enterprise management layer: scoped data, real ledgers and no model calls."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.command_center import service as cc
from crewai_starter.operations import service as operational
from crewai_starter.billing import service as billing
from crewai_starter.platform import store as jobs
from crewai_starter.workflows import service as workflows
from crewai_starter import ops

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
ADMIN="c"*40
OTHER="d"*40


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.config=root/"command.json"
        self.config.write_bytes((ROOT/"examples/command-center/profile.json").read_bytes())
        config={"STARTER_COMMAND_CENTER":"on","STARTER_COMMAND_PROFILE":str(self.config),
          "STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off",
          "STARTER_GOVERNANCE_POLICY":str(ROOT/"examples/saas/policy.yaml"),
          "STARTER_GOVERNANCE_AUDIT":str(root/"audit.sqlite3"),"STARTER_JOBS_DB":str(root/"jobs.sqlite3"),
          "STARTER_TRIGGERS_DB":str(root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":A,"STARTER_PRINCIPAL_DEMO_B":B,"STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,
          "STARTER_PRINCIPAL_DEMO_B_ADMIN":OTHER,"STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic",
          "GROQ_MODEL":"synthetic","STARTER_PORTAL":"on","STARTER_IDENTITY":"off","STARTER_INTEGRATIONS":"off",
          "STARTER_WORKFLOW_BUILDER":"on","STARTER_MARKETPLACE":"off","STARTER_INCIDENTS":"off",
          "STARTER_OPERATIONAL_OBSERVABILITY":"on","STARTER_OPERATIONAL_PROFILE":str(ROOT/"examples/operations/profile.json"),
          "STARTER_BILLING":"on","STARTER_BILLING_PRICING":str(ROOT/"examples/billing/pricing.json")}
        env=patch.dict(os.environ,config);env.start();self.addCleanup(env.stop)
        ops.initialize()
        billing.open_period("demo_a",billing.month())
        self.client=TestClient(create_app("unused"*8))

    def dashboard(self,key=ADMIN,body=None):
        return self.client.post("/v1/command-center/dashboard",headers={"X-API-Key":key},json={"days":7} if body is None else body)

    def catalog(self,key=A):
        return self.client.get("/v1/command-center/catalog",headers={"X-API-Key":key})

    def test_scope_and_cost_isolation(self):
        self.assertEqual(self.dashboard(A).status_code,403)
        self.assertEqual(self.dashboard("x"*40).status_code,401)
        self.assertEqual(self.dashboard(body={"days":7,"tenant":"demo_b"}).status_code,422)
        self.assertEqual(self.dashboard(body={"days":2}).status_code,422)
        r=self.dashboard().json()
        self.assertEqual(r["tenant"],"demo_a")
        self.assertEqual(r["commercial"]["statement_total_brl_cents"],99000)
        self.assertNotIn("model_cost",json.dumps(r))
        self.assertNotIn("contract_ref",r)
        self.assertNotIn("demo_b",json.dumps(r))
        r=self.dashboard(OTHER).json()
        self.assertEqual(r["tenant"],"demo_b")
        self.assertEqual(r["commercial"]["status"],"no_cycle")
        self.assertNotIn("statement_total_brl_cents",r["commercial"])
        self.assertEqual(self.dashboard().headers["Cache-Control"],"no-store")

    def test_real_aggregate_scoping_and_recommendations(self):
        stamp=datetime.now(timezone.utc).isoformat()
        with jobs.db() as conn:
            for id_,tenant,status in (("a","demo_a","review"),("b","demo_b","approved")):
                conn.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(id_,tenant,"secret-principal","secret-revision","legal_research","private topic","synthetic",status,stamp,stamp,None,None,None,"private error"))
            for id_,tenant,state in (("a","demo_a","waiting_approval"),("b","demo_b","completed")):
                conn.execute("INSERT INTO processes VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(id_,tenant,"principal","revision","event","private payload",state,"step",None,stamp,stamp,None))
                conn.execute("INSERT INTO workflow_designs VALUES(?,?,?,?,?,?,?, ?,?)",(id_,tenant,"principal","revision","event","private title",1,stamp,stamp))
                conn.execute("INSERT INTO workflow_runs VALUES(?,?,?,?,?)",(id_,1,"event",id_,stamp))
            conn.execute("INSERT INTO workforce_missions VALUES(?,?,?,?,?,?,?,?,?)",("a","demo_a","principal","revision","event","private mission","pending_approval",stamp,None))
        r=self.dashboard().json()
        self.assertEqual(r["work"]["jobs"]["review"],1)
        self.assertEqual(r["work"]["jobs"]["approved"],0)
        self.assertEqual(r["work"]["processes"]["waiting_approval"],1)
        self.assertEqual(r["work"]["workflow_runs_retained"],1)
        codes={i["code"] for i in r["recommendations"]}
        self.assertTrue({"review_agent_outputs","review_process_approvals","review_missions"}<=codes)
        self.assertNotIn("private",json.dumps(r))
        r=self.dashboard(OTHER).json()
        self.assertEqual(r["work"]["jobs"]["approved"],1)
        self.assertEqual(r["work"]["jobs"]["review"],0)
        self.assertEqual(r["work"]["workflow_runs_retained"],1)

    def test_catalog_permission_and_deterministic_plan(self):
        a=self.catalog().json()
        self.assertEqual(len(a["specialists"]),7)
        self.assertIn("agents",{c["code"] for c in a["capabilities"]})
        b=self.catalog(B).json()
        self.assertNotIn("agents",{c["code"] for c in b["capabilities"]})
        self.assertTrue(b["specialists"])
        self.assertTrue(all(not s["advisory_types"] for s in b["specialists"]))
        admin=self.catalog(ADMIN).json()
        self.assertEqual(admin["specialists"],[])
        self.assertIn("billing",{c["code"] for c in admin["capabilities"]})
        self.assertEqual(self.catalog("x"*40).status_code,401)

    def test_operator_portfolio_coverage_and_cli(self):
        p=cc.portfolio(7)
        self.assertEqual(p["summary"]["registered_accounts"],2)
        self.assertEqual(p["summary"]["statement_accounts"],1)
        self.assertEqual(p["summary"]["statement_total_brl_cents"],99000)
        self.assertEqual(p["summary"]["known_model_cost_brl_cents"],0)
        self.assertEqual(p["summary"]["model_cost_complete_accounts"],1)
        self.assertEqual(p["accounts"][0]["contract_ref"],"DEMO-A-PILOT")
        self.assertIn("deployment",p)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ops.main(["enterprise-portfolio","--days","7"]),0)
        self.assertEqual(json.loads(out.getvalue())["summary"]["statement_accounts"],1)
        billing.open_period("demo_b",billing.month())
        self.assertEqual(cc.portfolio()["summary"]["statement_total_brl_cents"],148000)

    def test_configuration_and_missing_sources(self):
        with patch.object(cc,"_job_data",side_effect=RuntimeError("PRIVATE")):
            r=self.dashboard().json()
            self.assertEqual(r["work"],{"status":"unavailable"})
            self.assertIn("verify_state",{i["code"] for i in r["recommendations"]})
            self.assertNotIn("PRIVATE",json.dumps(r))
        with patch.dict(os.environ,{"STARTER_COMMAND_CENTER":"off"}):
            self.assertEqual(self.dashboard().status_code,404)
            self.assertEqual(self.catalog().status_code,404)
        data=json.loads(self.config.read_text())
        data["accounts"].pop()
        self.config.write_text(json.dumps(data))
        self.assertEqual(self.dashboard().status_code,503)

    def test_pilot_attestations_not_service_authorization(self):
        data=json.loads(self.config.read_text())
        a=data["accounts"][0]
        a["required_features"]=["portal","billing"]
        a["checklist"]={k:True for k in ("contract_reviewed","data_access_reviewed","acceptance_tests_passed","rollback_exercised","support_owner_assigned")}
        self.config.write_text(json.dumps(data))
        self.assertTrue(self.dashboard().json()["pilot"]["checklist_complete"])
        a["stage"]="paused"
        self.config.write_text(json.dumps(data))
        r=self.dashboard().json()
        self.assertFalse(r["pilot"]["checklist_complete"])
        self.assertTrue(r["policy_active"])
        self.assertEqual(self.catalog().status_code,200)

    def test_no_self_instrumentation_and_no_mutating_meter(self):
        with jobs.db() as conn:
            before=conn.execute("SELECT agent_jobs,automation_records,process_runs FROM billing_periods WHERE tenant='demo_a'").fetchone()
        self.dashboard();self.catalog();self.dashboard()
        with jobs.db() as conn:
            after=conn.execute("SELECT agent_jobs,automation_records,process_runs FROM billing_periods WHERE tenant='demo_a'").fetchone()
            n=conn.execute("SELECT count(*) FROM operational_api_daily").fetchone()[0]
        self.assertEqual(tuple(before),tuple(after))
        self.assertEqual(n,0)


if __name__=="__main__":
    unittest.main()
