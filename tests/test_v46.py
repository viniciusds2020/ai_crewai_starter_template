"""Versioned workflow builder uses real native process transitions; no network."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.billing import service as billing
from crewai_starter.platform import store as jobs
from crewai_starter.processes import worker
from crewai_starter.workflows import service as workflows

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
ADMIN="c"*40
BATCH={"batch":{"workflow":"document_intake","records":[{"record_id":"record-1","category":"legal","metadata_complete":False}]}}


def draft(title="Workflow"):
    return {"title":title,"steps":[{"kind":"automation","id":"intake","automation":BATCH,"next":"condition"},
        {"kind":"branch","id":"condition","source":"intake","predicate":"all_ready","if_true":"end","if_false":"approval"},
        {"kind":"approval","id":"approval","next":"end"},{"kind":"end","id":"end"}]}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.policy=self.root/"policy.yaml"
        self.policy.write_bytes((ROOT/"examples/saas/policy.yaml").read_bytes())
        env=patch.dict(os.environ,{"STARTER_PORTAL":"on","STARTER_WORKFLOW_BUILDER":"on","STARTER_BILLING":"off",
          "STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off",
          "STARTER_INTEGRATIONS":"off","STARTER_GOVERNANCE_POLICY":str(self.policy),
          "STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),"STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),
          "STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),"STARTER_PRINCIPAL_DEMO_A":A,
          "STARTER_PRINCIPAL_DEMO_B":B,"STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,"STARTER_PRINCIPAL_DEMO_B_ADMIN":"d"*40,
          "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"synthetic"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))

    def post(self,suffix,body,key=A):
        return self.client.post("/v1/workflows"+suffix,json=body,headers={"X-API-Key":key})

    def get(self,key=A):
        return self.client.get("/v1/workflows",headers={"X-API-Key":key})

    def create(self,body=None,key=A,event="create-1"):
        r=self.post("",{"event_id":event,"draft":body or draft()},key)
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def test_validate_no_execution_and_asset_csp(self):
        r=self.post("/validate",draft())
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["execution"],"not_started")
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='processes'").fetchone())
        asset=self.client.get("/portal/workflow.js")
        self.assertEqual(asset.status_code,200)
        self.assertIn("script-src 'self'",asset.headers["Content-Security-Policy"])
        for bad in ("innerHTML","localStorage","sessionStorage","eval("):
            self.assertNotIn(bad,asset.text)

    def test_invalid_graphs_and_untrusted_node_types(self):
        cases=[]
        d=draft();d["steps"][1]["if_false"]="intake";cases.append(d)
        d=draft();d["steps"][1]["if_false"]="end";cases.append(d) # unreachable approval
        d=draft();d["steps"][1]["source"]="approval";cases.append(d)
        d=draft();d["steps"][0]["kind"]="shell";cases.append(d)
        d=draft();d["steps"][0]["next"]="unknown";cases.append(d)
        d=draft();d["steps"][0]["command"]="synthetic";cases.append(d)
        # Prior automation on only one branch cannot be referenced after merge.
        d={"title":"bad merge","steps":[{"kind":"automation","id":"a","automation":BATCH,"next":"b"},
            {"kind":"branch","id":"b","source":"a","predicate":"all_ready","if_true":"c","if_false":"d"},
            {"kind":"automation","id":"c","automation":BATCH,"next":"d"},
            {"kind":"branch","id":"d","source":"c","predicate":"has_review","if_true":"e","if_false":"e"},
            {"kind":"end","id":"e"}]};cases.append(d)
        for i,case in enumerate(cases):
            with self.subTest(i=i):
                self.assertEqual(self.post("/validate",case).status_code,422)
                self.assertEqual(self.post("",{"event_id":"bad"+str(i),"draft":case}).status_code,422)
        self.assertEqual(self.get().json(),{"workflows":[]})

    def test_scope_and_policy_revision_invalidation(self):
        created=self.create()
        id_=created["workflow_id"]
        self.assertEqual(self.get(B).json(),{"workflows":[]})
        self.assertEqual(self.post("/detail",{"workflow_id":id_},B).status_code,404)
        self.assertEqual(self.post("/update",{"workflow_id":id_,"expected_version":1,"draft":draft("Intruder")},B).status_code,404)
        self.assertEqual(self.post("/run",{"workflow_id":id_,"version":1,"event_id":"run"},B).status_code,404)
        self.assertEqual(self.get(ADMIN).status_code,403)
        self.policy.write_text(self.policy.read_text()+"\n# policy revision\n")
        self.assertEqual(self.post("/detail",{"workflow_id":id_}).status_code,404)
        self.assertEqual(self.get().json(),{"workflows":[]})

    def test_immutable_versions_and_optimistic_conflict(self):
        first=self.create()
        id_=first["workflow_id"]
        self.assertEqual(first["version"],1)
        self.assertEqual(self.create()["workflow_id"],id_)
        self.assertEqual(self.post("",{"event_id":"create-1","draft":draft("Different")}).status_code,409)
        update={"workflow_id":id_,"expected_version":1,"draft":draft("Changed")}
        v2=self.post("/update",update)
        self.assertEqual(v2.status_code,200,v2.text)
        self.assertEqual(v2.json()["version"],2)
        self.assertEqual(self.post("/update",update).json()["version"],2)
        self.assertEqual(self.post("/update",{**update,"draft":draft("Conflict")}).status_code,409)
        original=self.post("/detail",{"workflow_id":id_,"version":1}).json()
        self.assertEqual(original["draft"]["title"],"Workflow")
        self.assertEqual(original["versions"],[2,1])
        self.assertEqual(self.get().json()["workflows"][0]["title"],"Changed")
        self.assertEqual(self.post("/detail",{"workflow_id":id_,"version":3}).status_code,404)

    def test_agent_step_permission_and_secret_screening(self):
        d={"title":"Agent","steps":[{"kind":"automation","id":"a","automation":BATCH,"next":"b"},
            {"kind":"agent","id":"b","job":{"topic":"Analyze test evidence","template":"knowledge_briefing"},"next":"e"},
            {"kind":"end","id":"e"}]}
        self.assertEqual(self.post("/validate",d,B).status_code,403)
        self.assertEqual(self.post("/validate",d,A).status_code,200)
        d["steps"][1]["job"]["topic"]="password: secret123456"
        self.assertEqual(self.post("/validate",d,A).status_code,403)

    def test_run_executes_native_branch_approval_and_billing_once(self):
        price=self.root/"pricing.json"
        price.write_bytes((ROOT/"examples/billing/pricing.json").read_bytes())
        with patch.dict(os.environ,{"STARTER_BILLING":"on","STARTER_BILLING_PRICING":str(price)}):
            period=billing.month()
            billing.open_period("demo_a",period)
            created=self.create()
            id_=created["workflow_id"]
            request={"workflow_id":id_,"version":1,"event_id":"run-1"}
            first=self.post("/run",request)
            self.assertEqual(first.status_code,202,first.text)
            pid=first.json()["process_id"]
            self.assertEqual(self.post("/run",request).json()["process_id"],pid)
            for _ in range(3):
                self.assertTrue(worker.run_once())
            r=self.client.post("/v1/processes/status",json={"process_id":pid},headers={"X-API-Key":A}).json()
            self.assertEqual(r["status"],"waiting_approval")
            self.assertEqual(r["current_step"],"approval")
            result=self.client.post("/v1/processes/decision",json={"process_id":pid,"step_id":"approval","decision":"approve"},headers={"X-API-Key":A})
            self.assertEqual(result.status_code,200,result.text)
            self.assertTrue(worker.run_once())
            r=self.client.post("/v1/processes/status",json={"process_id":pid},headers={"X-API-Key":A}).json()
            self.assertEqual(r["status"],"completed")
            self.assertEqual([x["event"] for x in r["events"]],["automation","branch","approval_requested","approved","completed"])
            self.assertEqual(self.post("/run",request).json()["process_id"],pid)
            report=billing.operator_report("demo_a",period)
            meter={l["unit"]:l["used"] for l in report["lines"]}
            self.assertEqual(meter,{"agent_jobs":0,"automation_records":1,"process_runs":1})
            info=self.post("/detail",{"workflow_id":id_}).json()
            self.assertEqual(len(info["runs"]),1)
            self.assertEqual(info["runs"][0]["process_id"],pid)
            # Simulate an operator moving out old process records: retry never creates a new one.
            with jobs.db() as conn:
                conn.execute("DELETE FROM processes WHERE id=?",(pid,))
            self.assertEqual(self.post("/run",request).status_code,404)
            self.assertEqual(billing.operator_report("demo_a",period)["lines"][2]["used"],1)

    def test_feature_off_capacity_and_preflight(self):
        with patch.dict(os.environ,{"STARTER_WORKFLOW_BUILDER":"off"}):
            self.assertEqual(self.get().status_code,404)
            self.assertEqual(self.post("/validate",draft()).status_code,404)
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"off"}):
            self.assertEqual(self.get().status_code,503)
        workflows.preflight()
        first=self.create()
        with patch.object(workflows,"MAX_OWNER",1):
            self.assertEqual(self.post("",{"event_id":"second","draft":draft()}).status_code,429)
        with patch.object(workflows,"MAX_TOTAL_BYTES",1):
            self.assertEqual(self.post("/update",{"workflow_id":first["workflow_id"],"expected_version":1,"draft":draft("New version")}).status_code,429)
        self.assertEqual(self.post("/detail",{"workflow_id":first["workflow_id"]}).json()["version"],1)
