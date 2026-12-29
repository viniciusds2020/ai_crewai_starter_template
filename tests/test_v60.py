"""Synthetic end-to-end pilot admission using the existing native worker and review gates."""
import os
import unittest
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace
import test_v58 as fixture
from crewai_starter.platform import store as jobs,worker
from crewai_starter.supervisor.contracts import Assessment
from crewai_starter.observability import record_usage
from crewai_starter.enterprise_pilot import service as pilot
from crewai_starter.enterprise_pilot.contracts import Attestations
from crewai_starter.processes import worker as process_worker

A,ADMIN,B=fixture.A,fixture.ADMIN,fixture.B

class EnterprisePilotTests(unittest.TestCase):
    def setUp(self):
        fixture.SupervisorTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_PROCESS_INTELLIGENCE":"on","STARTER_ENTERPRISE_PILOT":"on"})
        env.start();self.addCleanup(env.stop)

    post=fixture.SupervisorTests.post
    report=fixture.SupervisorTests.report
    new_case=fixture.SupervisorTests.new_case
    detail=fixture.SupervisorTests.detail
    create=fixture.fixture.SandboxTests.create
    simulate=fixture.fixture.SandboxTests.simulate

    def prepare(self,verdict="no_issue_observed"):
        wid,rid=self.report()
        r=self.post("/v1/sandbox/detail",{"report_id":rid}).json()
        self.assertEqual(self.post("/v1/sandbox/request-review",{"report_id":rid}).status_code,200)
        self.assertEqual(self.post("/v1/sandbox/review/decision",{"report_id":rid,"digest":r["digest"],"decision":"publish"},ADMIN).status_code,200)
        case=self.new_case(rid)
        self.assertEqual(case.status_code,202,case.text)
        cid=case.json()["case_id"]
        def assess(*args):
            record_usage({},SimpleNamespace(prompt_tokens=30,completion_tokens=20,total_tokens=50))
            return Assessment(verdict=verdict,findings=[] if verdict=="no_issue_observed" else [{"evidence":"limitations","severity":"high","recommendation":"Review live controls."}])
        with patch("crewai_starter.supervisor.crew.assess",side_effect=assess):
            for _ in range(3):self.assertTrue(worker.run_once(25,15000))
        for m in self.detail(cid).json()["result"]["specialists"]:
            self.assertEqual(self.post("/v1/jobs/decision",{"job_id":m["job"]["job_id"],"decision":"approve"}).status_code,200)
        sent=self.post("/v1/supervisor/request-review",{"case_id":cid})
        self.assertEqual(sent.status_code,200,sent.text)
        acknowledged=self.post("/v1/supervisor/review/decision",{"case_id":cid,"digest":sent.json()["review_digest"],"decision":"acknowledge"},ADMIN)
        self.assertEqual(acknowledged.status_code,200,acknowledged.text)
        return {"event_id":"pilot","workflow_id":wid,"version":1,"case_id":cid,"evidence_ref":"external-validation-1",
                "attestations":dict.fromkeys(Attestations.model_fields,True),"max_runs":1,"days":7},r

    def submit(self,data,key=A):
        return self.post("/v1/enterprise-pilot/create",data,key)

    def decide(self,r,decision="authorize",key=ADMIN):
        return self.post("/v1/enterprise-pilot/review/decision",{"candidate_id":r["candidate_id"],"digest":r["digest"],"decision":decision},key)

    def run_wf(self,data,event="one"):
        return self.post("/v1/workflows/run",{"workflow_id":data["workflow_id"],"version":1,"event_id":event})

    def test_bounded_pilot_native_admission_and_replay(self):
        data,_=self.prepare()
        self.assertEqual(self.run_wf(data).status_code,409)
        created=self.submit(data);self.assertEqual(created.status_code,201,created.text);r=created.json()
        self.assertEqual(self.submit(data).json()["candidate_id"],r["candidate_id"])
        self.assertEqual(self.submit({**data,"max_runs":2}).status_code,409)
        self.assertEqual(self.decide(r,key=A).status_code,403)
        self.assertEqual(self.decide(r,key="d"*40).status_code,404)
        self.assertEqual(self.decide({**r,"digest":"a"*64}).status_code,409)
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM enterprise_pilot_admissions").fetchone()[0],0)
        self.assertEqual(self.decide(r).json()["state"],"authorized")
        admitted=self.run_wf(data);self.assertEqual(admitted.status_code,202,admitted.text)
        self.assertEqual(self.run_wf(data).json()["process_id"],admitted.json()["process_id"])
        self.assertEqual(self.run_wf(data,"two").status_code,409)
        self.assertTrue(process_worker.run_once())
        report=self.post("/v1/process-intelligence/report",{"workflow_id":data["workflow_id"],"version":1,"days":7})
        self.assertEqual(report.status_code,200,report.text)
        current=self.post("/v1/enterprise-pilot/detail",{"candidate_id":r["candidate_id"]}).json()
        self.assertEqual(current["status"],"exhausted");self.assertEqual(current["admitted_runs"],1)
        self.assertEqual(self.decide(r,"revoke").json()["state"],"revoked")
        self.assertEqual(self.run_wf(data,"three").status_code,409)
        self.assertEqual(self.client.get("/portal/enterprise-pilot.js").status_code,200)

    def test_expiry_stale_evidence_and_feature_dependency(self):
        data,report=self.prepare()
        created=self.submit({**data,"max_runs":3});self.assertEqual(created.status_code,201,created.text);r=created.json()
        self.assertEqual(self.decide(r).status_code,200)
        with patch.object(pilot,"clock",return_value=pilot.clock()+timedelta(days=8)):
            self.assertEqual(self.run_wf(data).status_code,409)
        self.assertEqual(self.post("/v1/sandbox/review/decision",{"report_id":report["report_id"],"digest":report["digest"],"decision":"revoke"},ADMIN).status_code,200)
        self.assertEqual(self.run_wf(data).status_code,409)
        self.assertEqual(self.post("/v1/enterprise-pilot/detail",{"candidate_id":r["candidate_id"]}).json()["status"],"stale")
        with patch.dict(os.environ,{"STARTER_MULTI_AGENT_SUPERVISOR":"off"}):
            self.assertEqual(self.post("/v1/enterprise-pilot/detail",{"candidate_id":r["candidate_id"]}).status_code,503)
        with patch.dict(os.environ,{"STARTER_ENTERPRISE_PILOT":"off"}):
            self.assertEqual(self.post("/v1/enterprise-pilot/detail",{"candidate_id":r["candidate_id"]}).status_code,404)

    def test_incomplete_attestations_and_supervisor_escalation(self):
        data,_=self.prepare("escalate")
        self.assertEqual(self.submit({**data,"attestations":{**data["attestations"],"rollback_exercised":False}}).status_code,422)
        self.assertEqual(self.submit(data).status_code,409)

if __name__=="__main__":unittest.main()
