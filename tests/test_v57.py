"""Sandbox covers native rules without enqueuing work; publication is explicit."""
import os
import unittest
from unittest.mock import patch
import test_v46 as fixture
from crewai_starter.platform import store as jobs
from crewai_starter.processes import worker
from crewai_starter.sandbox import engine
from crewai_starter.workflows.contracts import Draft
from crewai_starter.workflows import service as workflows
from crewai_starter.sandbox.contracts import Scenario

def case(name,mode,path,status,counts,decision="approve",agents=None):
    return {"name":name,"fixtures":{"intake":mode},"approvals":{"approval":decision},"agents":agents or {},
            "expected_path":path,"expected_status":status,"expected_results":{"intake":dict(zip(("ready","review","blocked"),counts))}}

def scenarios():
    return [case("ready","ready",["intake","condition","end"],"completed",(1,0,0)),
            case("review","review",["intake","condition","approval","end"],"completed",(0,1,0)),
            case("rejection","review",["intake","condition","approval"],"rejected",(0,1,0),"reject")]

class SandboxTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkflowTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_AUTOMATION_SANDBOX":"on"})
        env.start();self.addCleanup(env.stop)

    def post(self,path,body,key=fixture.A):
        return self.client.post(path,json=body,headers={"X-API-Key":key})

    def create(self):
        r=self.post("/v1/workflows",{"event_id":"wf","draft":fixture.draft()})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["workflow_id"]

    def simulate(self,id_,cases=None,event="suite",version=1):
        return self.post("/v1/sandbox/run",{"workflow_id":id_,"version":version,"event_id":event,"scenarios":cases or scenarios()})

    def review(self,r,decision="publish",key=fixture.ADMIN):
        return self.post("/v1/sandbox/review/decision",{"report_id":r["report_id"],"digest":r["digest"],"decision":decision},key)

    def ask(self,r):
        return self.post("/v1/sandbox/request-review",{"report_id":r["report_id"]})

    def run_wf(self,id_,version=1,event="run"):
        return self.post("/v1/workflows/run",{"workflow_id":id_,"version":version,"event_id":event})

    def test_publish_native_gate_and_revoke(self):
        id_=self.create()
        self.assertEqual(self.run_wf(id_).status_code,409)
        with patch("crewai_starter.processes.store.insert_prepared",side_effect=AssertionError("production queue")) as admission, patch("crewai_starter.automation.service.run_automation",side_effect=AssertionError("production rule")):
            r=self.simulate(id_);self.assertEqual(r.status_code,200,r.text)
            report=r.json();self.assertTrue(report["passed"],report)
            self.assertEqual(report["report"]["external_calls"],0)
            self.assertEqual(report["report"]["llm_calls"],0)
            self.assertEqual(self.simulate(id_).json()["report_id"],report["report_id"])
            self.assertEqual(self.ask(report).status_code,200)
            self.assertEqual(self.review(report,key=fixture.A).status_code,403)
            self.assertEqual(self.review(report,key="d"*40).status_code,404)
            self.assertEqual(self.review({**report,"digest":"a"*64}).status_code,409)
            self.assertEqual(self.review(report).json()["state"],"published")
            admission.assert_not_called()
        with jobs.db() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name=\'processes\'").fetchone():
                self.assertEqual(db.execute("SELECT count(*) FROM processes").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
        launched=self.run_wf(id_);self.assertEqual(launched.status_code,202,launched.text)
        self.assertTrue(worker.run_once())
        self.assertEqual(self.review(report,"revoke").json()["state"],"revoked")
        self.assertEqual(self.run_wf(id_,event="new").status_code,409)
        self.assertEqual(self.run_wf(id_).json()["process_id"],launched.json()["process_id"])
        self.assertEqual(self.client.get("/portal/sandbox.js").status_code,200)

    def test_coverage_failures_idempotency_and_scope(self):
        id_=self.create()
        r=self.simulate(id_,scenarios()[:1]);self.assertEqual(r.status_code,200,r.text)
        report=r.json();self.assertFalse(report["passed"])
        self.assertEqual(report["report"]["coverage"]["missing_branches"],[["condition",False]])
        self.assertEqual(self.ask(report).status_code,409)
        self.assertEqual(self.simulate(id_).status_code,409)
        bad=scenarios();bad[0]["expected_results"]["intake"]["ready"]=0
        wrong=self.simulate(id_,bad,"wrong").json()
        self.assertFalse(wrong["passed"])
        self.assertEqual(self.post("/v1/sandbox/detail",{"report_id":report["report_id"]},fixture.B).status_code,404)
        self.assertEqual(self.post("/v1/sandbox/review/detail",{"report_id":report["report_id"]},fixture.ADMIN).status_code,404)
        with patch.dict(os.environ,{"STARTER_AUTOMATION_SANDBOX":"off"}):
            self.assertEqual(self.simulate(id_,event="off").status_code,404)
            self.assertEqual(self.run_wf(id_).status_code,202)

    def test_version_is_pinned_and_atomic_replacement(self):
        id_=self.create()
        r=self.simulate(id_).json();self.ask(r);self.assertEqual(self.review(r).status_code,200)
        v2=self.post("/v1/workflows/update",{"workflow_id":id_,"expected_version":1,"draft":fixture.draft("Changed")})
        self.assertEqual(v2.status_code,200,v2.text)
        self.assertEqual(self.run_wf(id_,2).status_code,409)
        other=self.simulate(id_,event="next",version=2).json();self.ask(other);self.assertEqual(self.review(other).status_code,200)
        self.assertEqual(self.run_wf(id_,1).status_code,409)
        self.assertEqual(self.run_wf(id_,2).status_code,202)

    def test_agent_outcomes_and_hypothetical_cost(self):
        d=fixture.draft()
        d["steps"][1]["if_true"]="agent"
        d["steps"].insert(2,{"kind":"agent","id":"agent","job":{"template":"knowledge_briefing","topic":"Synthetic advice"},"next":"end"})
        p=workflows._compile(Draft.model_validate(d),"test")
        cases=scenarios()
        for s in cases:s["agents"]={"agent":"approved"}
        cases[0]["expected_path"].insert(2,"agent")
        cases.extend([case("agent_"+outcome,"ready",["intake","condition","agent"],outcome,(1,0,0),agents={"agent":outcome}) for outcome in ("rejected","failed")])
        result=engine.suite(p,[Scenario.model_validate(s) for s in cases],25)
        self.assertTrue(result["passed"],result)
        self.assertEqual(result["scenarios"][0]["estimated_agent_cost_brl_cents"],25)
        self.assertEqual(result["scenarios"][1]["estimated_agent_cost_brl_cents"],0)
        self.assertEqual(result["llm_calls"],0)

if __name__=="__main__":unittest.main()
