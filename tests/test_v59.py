"""Process mining from real native transitions and synthetic historical usage."""
import json
import os
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
import test_v46 as fixture
from crewai_starter.platform import store as jobs
from crewai_starter.processes import worker
from crewai_starter.process_intelligence import service
from crewai_starter.platform.contracts import Usage

A=fixture.A
B=fixture.B
ADMIN=fixture.ADMIN
NOW=datetime(2026,12,28,10,0,tzinfo=timezone.utc)

class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkflowTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_PROCESS_INTELLIGENCE":"on","STARTER_AUTOMATION_SANDBOX":"off"})
        env.start();self.addCleanup(env.stop)
        self.now=NOW
        stamp=patch.object(jobs,"now",side_effect=lambda:self.now.isoformat());stamp.start();self.addCleanup(stamp.stop)
        clock=patch.object(service,"clock",side_effect=lambda:self.now+timedelta(seconds=1));clock.start();self.addCleanup(clock.stop)

    def post(self,path,body,key=A):
        return self.client.post(path,json=body,headers={"X-API-Key":key})

    def advance(self,seconds=1):self.now+=timedelta(seconds=seconds)

    def create(self,draft=None,key=A,event="design"):
        r=self.post("/v1/workflows",{"event_id":event,"draft":draft or fixture.draft()},key)
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["workflow_id"]

    def run_wf(self,wid,event,version=1,key=A):
        r=self.post("/v1/workflows/run",{"workflow_id":wid,"version":version,"event_id":event},key)
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["process_id"]

    def report(self,wid,version=1,key=A,days=30):
        return self.post("/v1/process-intelligence/report",{"workflow_id":wid,"version":version,"days":days},key)

    def human_run(self,wid,i,decision):
        pid=self.run_wf(wid,"run"+str(i))
        for _ in range(3):
            self.advance();self.assertTrue(worker.run_once())
        self.advance(3600)
        r=self.post("/v1/processes/decision",{"process_id":pid,"step_id":"approval","decision":decision})
        self.assertEqual(r.status_code,200,r.text)
        if decision=="approve":
            self.advance();self.assertTrue(worker.run_once())
        return pid

    def test_native_paths_latency_and_version_cohorts(self):
        wid=self.create()
        for i in range(3):self.human_run(wid,i,"reject" if i==2 else "approve")
        r=self.report(wid);self.assertEqual(r.status_code,200,r.text)
        result=r.json();m=result["metrics"]
        self.assertEqual(m["matched_runs"],3)
        self.assertEqual(m["states"]["completed"],2)
        self.assertEqual(m["completion_bps"],6666)
        self.assertEqual(m["human_wait"]["samples"],3)
        self.assertEqual(m["human_wait"]["p95_ms"],3600000)
        self.assertEqual(m["intervention_bps"],10000)
        self.assertEqual(m["invalid_traces"],0)
        self.assertEqual(m["branch_transitions"],[{"step_id":"condition","target":"approval","count":3}])
        self.assertEqual(len(m["paths"]),2)
        self.assertIn("review_human_wait",[x["code"] for x in result["recommendations"]])
        self.assertNotIn("record-1",r.text)
        updated=self.post("/v1/workflows/update",{"workflow_id":wid,"expected_version":1,"draft":fixture.draft("changed")})
        self.assertEqual(updated.status_code,200,updated.text)
        m2=self.report(wid,2).json()["metrics"]
        self.assertEqual(m2["matched_runs"],0);self.assertIsNone(m2["completion_bps"])
        self.assertEqual(self.report(wid,1).json()["metrics"]["matched_runs"],3)
        self.assertEqual(self.report(wid,3).status_code,404)

    def test_cost_coverage_and_agent_wait(self):
        draft={"title":"Agent workflow","steps":[{"kind":"automation","id":"intake","automation":fixture.BATCH,"next":"agent"},
              {"kind":"agent","id":"agent","job":{"template":"knowledge_briefing","topic":"Private topic"},"next":"end"},{"kind":"end","id":"end"}]}
        wid=self.create(draft)
        for i in range(2):
            pid=self.run_wf(wid,"agent"+str(i))
            self.advance();self.assertTrue(worker.run_once())
            self.advance();self.assertTrue(worker.run_once())
            # Synthetic terminal worker history: no real provider call or billing.
            with jobs.db() as conn:
                jid=conn.execute("SELECT job_id FROM processes WHERE id=?",(pid,)).fetchone()[0]
                usage=Usage(reports=1,incomplete=0,prompt_tokens=30,completion_tokens=20,total_tokens=50,llmops_cost_micro_usd=125) if i==0 else Usage(reports=0,incomplete=1)
                conn.execute("UPDATE jobs SET status='approved',usage=? WHERE id=?",(usage.model_dump_json(),jid))
            self.advance(120);self.assertTrue(worker.run_once())
            self.advance();self.assertTrue(worker.run_once())
        r=self.report(wid);self.assertEqual(r.status_code,200,r.text);m=r.json()["metrics"]
        self.assertEqual(m["agent_wait"]["p95_ms"],120000)
        self.assertEqual(m["model_cost"]["linked_jobs"],2)
        self.assertEqual(m["model_cost"]["known_jobs"],1)
        self.assertEqual(m["model_cost"]["known_estimated_micro_usd"],125)
        self.assertEqual(m["model_cost"]["known_tokens"],50)
        self.assertFalse(m["model_cost"]["complete"])
        self.assertNotIn("Private topic",r.text)

    def test_proposal_and_independent_review_no_mutation(self):
        wid=self.create()
        r=self.report(wid).json()
        packet={"workflow_id":wid,"version":1,"days":30,"event_id":"proposal","recommendation":"collect_history","evidence_digest":r["evidence_digest"]}
        p=self.post("/v1/process-intelligence/propose",packet);self.assertEqual(p.status_code,201,p.text);body=p.json()
        self.assertEqual(self.post("/v1/process-intelligence/propose",packet).json(),body)
        self.assertEqual(self.post("/v1/process-intelligence/propose",{**packet,"event_id":"duplicate"}).status_code,409)
        payload={"proposal_id":body["proposal_id"],"digest":body["digest"],"decision":"acknowledge"}
        self.assertEqual(self.post("/v1/process-intelligence/review/decision",payload).status_code,403)
        self.assertEqual(self.post("/v1/process-intelligence/review/decision",payload,"d"*40).status_code,404)
        self.assertEqual(self.post("/v1/process-intelligence/review/decision",{**payload,"digest":"a"*64},ADMIN).status_code,409)
        accepted=self.post("/v1/process-intelligence/review/decision",payload,ADMIN)
        self.assertEqual(accepted.status_code,200,accepted.text)
        self.assertFalse(accepted.json()["workflow_modified"]);self.assertFalse(accepted.json()["publication_authorized"])
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM workflow_versions").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT count(*) FROM processes").fetchone()[0],0)
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
        self.run_wf(wid,"new")
        self.assertEqual(self.post("/v1/process-intelligence/propose",{**packet,"event_id":"stale"}).status_code,409)

    def test_tenant_privacy_and_missing_links(self):
        wid=self.create()
        pid=self.run_wf(wid,"missing")
        other=self.create(key=B,event="other")
        self.run_wf(other,"other",key=B)
        self.assertEqual(self.report(wid,key=B).status_code,404)
        self.assertEqual(self.report(wid,key=ADMIN).status_code,403)
        with jobs.db() as conn:conn.execute("DELETE FROM processes WHERE id=?",(pid,))
        r=self.report(wid).json()
        self.assertEqual(r["metrics"]["missing_links"],1)
        self.assertFalse(r["metrics"]["model_cost"]["complete"])
        admin=self.post("/v1/process-intelligence/tenant",{"days":30},ADMIN)
        self.assertEqual(admin.status_code,200,admin.text)
        self.assertEqual(admin.json()["metrics"]["retained_links"],1)
        self.assertNotIn(other,admin.text);self.assertNotIn(wid,admin.text);self.assertNotIn("recent_runs",admin.text)
        other_admin=self.post("/v1/process-intelligence/tenant",{"days":30},"d"*40).json()
        self.assertEqual(other_admin["metrics"]["matched_runs"],1)
        self.assertEqual(self.post("/v1/process-intelligence/tenant",{"days":30,"tenant":"demo_b"},ADMIN).status_code,422)
        self.assertEqual(self.client.get("/portal/process-intelligence.js").status_code,200)
        with patch.dict(os.environ,{"STARTER_PROCESS_INTELLIGENCE":"off"}):
            self.assertEqual(self.report(wid).status_code,404)

if __name__=="__main__":unittest.main()
