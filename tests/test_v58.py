"""Real admission, mocked provider, native worker and independent human review."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_v57 as fixture
from crewai_starter.platform import store as jobs,worker
from crewai_starter.supervisor.contracts import Assessment
from crewai_starter.observability import record_usage

A=fixture.fixture.A
ADMIN=fixture.fixture.ADMIN
B=fixture.fixture.B

class SupervisorTests(unittest.TestCase):
    def setUp(self):
        fixture.SandboxTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_MULTI_AGENT_SUPERVISOR":"on"})
        env.start();self.addCleanup(env.stop)

    def post(self,path,body,key=A):
        return self.client.post(path,json=body,headers={"X-API-Key":key})

    def report(self):
        wid=fixture.SandboxTests.create(self)
        res=fixture.SandboxTests.simulate(self,wid)
        self.assertEqual(res.status_code,200,res.text)
        return wid,res.json()["report_id"]

    def new_case(self,rid,event="supervision"):
        return self.post("/v1/supervisor/create",{"report_id":rid,"event_id":event})

    def detail(self,id_,key=A):
        return self.post("/v1/supervisor/detail",{"case_id":id_},key)

    def test_three_metered_specialists_and_review_no_publish(self):
        wid,rid=self.report()
        r=self.new_case(rid);self.assertEqual(r.status_code,202,r.text);data=r.json();id_=data["case_id"]
        self.assertEqual(self.new_case(rid).json()["case_id"],id_)
        self.assertEqual(self.new_case(rid,"duplicate").status_code,409)
        self.assertEqual(len(data["result"]["specialists"]),3)
        self.assertEqual(self.post("/v1/supervisor/request-review",{"case_id":id_}).status_code,409)
        roles=[]
        def assess(role,evidence,settings):
            roles.append(role)
            self.assertNotIn("record-1",evidence)
            self.assertNotIn("intake",evidence)
            self.assertNotIn("synthetic-1",evidence)
            record_usage({},SimpleNamespace(prompt_tokens=30,completion_tokens=20,total_tokens=50))
            return Assessment(verdict="escalate",findings=[{"evidence":"limitations","severity":"high","recommendation":"Validate production controls."}])
        with patch("crewai_starter.supervisor.crew.assess",side_effect=assess):
            for _ in range(3):self.assertTrue(worker.run_once(25,15000))
            self.assertFalse(worker.run_once(25,15000))
        self.assertEqual(set(roles),{"quality","governance","operations"})
        for m in self.detail(id_).json()["result"]["specialists"]:
            self.assertEqual(m["job"]["status"],"review",m)
            self.assertEqual(m["job"]["usage"]["total_tokens"],50)
            jid=m["job"]["job_id"]
            self.assertEqual(self.post("/v1/jobs/preview",{"job_id":jid}).json()["specialist"],m["specialist"])
            self.assertEqual(self.post("/v1/jobs/decision",{"job_id":jid,"decision":"approve"}).status_code,200)
        sent=self.post("/v1/supervisor/request-review",{"case_id":id_})
        self.assertEqual(sent.status_code,200,sent.text)
        body=sent.json();self.assertEqual(body["result"]["disposition"],"escalate")
        self.assertFalse(body["result"]["publication_authorized"])
        review={"case_id":id_,"digest":body["review_digest"],"decision":"acknowledge"}
        self.assertEqual(self.post("/v1/supervisor/review/decision",review,A).status_code,403)
        self.assertEqual(self.post("/v1/supervisor/review/decision",review,"d"*40).status_code,404)
        self.assertEqual(self.post("/v1/supervisor/review/decision",{**review,"digest":"a"*64},ADMIN).status_code,409)
        self.assertEqual(self.post("/v1/supervisor/review/decision",review,ADMIN).json()["state"],"acknowledged")
        self.assertEqual(self.post("/v1/workflows/run",{"workflow_id":wid,"version":1,"event_id":"blocked"}).status_code,409)
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],3)
            self.assertEqual(conn.execute("SELECT count(*) FROM sandbox_publications").fetchone()[0],0)

    def test_explicit_retry_and_missing_escalation(self):
        _,rid=self.report();r=self.new_case(rid).json();id_=r["case_id"]
        member=r["result"]["specialists"][0]
        self.assertEqual(self.post("/v1/jobs/cancel",{"job_id":member["job"]["job_id"]}).status_code,200)
        retry={"case_id":id_,"specialist":member["specialist"],"event_id":"retry-1","confirm_paid_retry":True}
        self.assertEqual(self.post("/v1/supervisor/retry",{**retry,"confirm_paid_retry":False}).status_code,422)
        rr=self.post("/v1/supervisor/retry",retry);self.assertEqual(rr.status_code,202,rr.text)
        self.assertEqual(self.post("/v1/supervisor/retry",retry).json(),rr.json())
        for m in rr.json()["result"]["specialists"]:
            self.assertEqual(self.post("/v1/jobs/cancel",{"job_id":m["job"]["job_id"]}).status_code,200)
        self.assertEqual(self.post("/v1/supervisor/retry",{**retry,"event_id":"retry-2"}).status_code,409)
        final=self.post("/v1/supervisor/request-review",{"case_id":id_}).json()
        self.assertEqual(final["result"]["disposition"],"escalate")
        self.assertEqual(len(final["result"]["missing_specialists"]),3)

    def test_scope_flags_and_reserved_job(self):
        _,rid=self.report()
        self.assertEqual(self.post("/v1/jobs",{"template":"supervisor_review","topic":"supervisor:quality"}).status_code,403)
        self.assertEqual(self.post("/v1/supervisor/create",{"report_id":rid,"event_id":"bad"},B).status_code,403)
        r=self.new_case(rid).json()
        self.assertEqual(self.detail(r["case_id"],B).status_code,403)
        self.assertEqual(self.post("/v1/supervisor/review/detail",{"case_id":r["case_id"]},ADMIN).status_code,404)
        with patch.dict(os.environ,{"STARTER_MULTI_AGENT_SUPERVISOR":"off"}):
            self.assertEqual(self.detail(r["case_id"]).status_code,404)
            with patch("crewai_starter.supervisor.crew.assess") as call:
                self.assertTrue(worker.run_once(25,15000))
                call.assert_not_called()
        self.assertEqual(self.client.get("/portal/supervisor.js").status_code,200)

    def test_atomic_admission_on_quota_failure(self):
        _,rid=self.report();original=jobs.insert_prepared
        calls=0
        def fail_second(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==2:raise jobs.JobError(429,"Synthetic quota failure.")
            return original(*args,**kwargs)
        with patch.object(jobs,"insert_prepared",side_effect=fail_second):
            self.assertEqual(self.new_case(rid).status_code,429)
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
        self.assertEqual(self.new_case(rid).status_code,202)

if __name__=="__main__":unittest.main()
