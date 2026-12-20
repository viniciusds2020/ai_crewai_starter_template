"""Durable process lifecycle, validated DAG, real CrewAI, and atomic agent handoff."""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from crewai_starter.api import create_app
from crewai_starter.processes import store, worker
from crewai_starter.processes.contracts import ProcessRequest
from crewai_starter.platform import store as jobs
from crewai_starter.platform.contracts import Draft, Review, Usage, Decision
from crewai_starter.schemas import Article

KEY="process-service-key-"*3
ROOT=Path(__file__).resolve().parents[1]/"examples"/"processes"
A="a"*40
B="b"*40

def example(name="invoice_review"):
    return json.loads((ROOT/(name+".json")).read_text())


class ProcessTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,{"STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),
            "STARTER_GOVERNANCE_MODE":"local","STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"fake",
            "GROQ_MODEL":"test-model","STARTER_TELEMETRY":"false"})
        env.start()
        self.addCleanup(env.stop)
        self.client=TestClient(create_app(KEY))
        self.headers={"X-API-Key":KEY}

    def post(self,path,body,headers=None):
        return self.client.post("/v1/processes"+path,json=body,headers=self.headers if headers is None else headers)

    def create(self,name="invoice_review"):
        r=self.post("",example(name))
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["process_id"]

    def advance(self,count):
        for _ in range(count):
            self.assertTrue(worker.run_once())

    def approve(self,id,decision="approve",step="human"):
        return self.post("/decision",{"process_id":id,"step_id":step,"decision":decision})

    def test_graph_validation(self):
        original=example()
        mutations=[
            lambda p:p["steps"][1].update(if_true="validate"),
            lambda p:p["steps"][1].update(if_true="absent"),
            lambda p:p["steps"][1].update(source="classify"),
            lambda p:p["steps"][1].update(source="human"),
            lambda p:p["steps"][1].update(if_true="done"),
            lambda p:p["steps"][1].update(id="validate"),
            lambda p:p["steps"][0].update(next="validate"),
            lambda p:p["steps"][2].update(kind="python"),
        ]
        for change in mutations:
            p=copy.deepcopy(original);change(p)
            with self.assertRaises(ValidationError):
                ProcessRequest.model_validate(p)
        # Branch merging: source exists on only one incoming path.
        p=example()
        p["steps"][-1]={"kind":"branch","id":"done","source":"classify",
                         "predicate":"all_ready","if_true":"finish","if_false":"finish"}
        p["steps"].append({"kind":"end","id":"finish"})
        with self.assertRaises(ValidationError):
            ProcessRequest.model_validate(p)

    def test_real_automation_branch_and_approval(self):
        id=self.create()
        with patch("crewai_starter.settings.Settings.from_env",side_effect=AssertionError("LLM")):
            self.advance(3)
            waiting=store.status(id)
            self.assertEqual(waiting.status,"waiting_approval")
            self.assertEqual(waiting.events[0].result.llm_calls,0)
            self.assertEqual(waiting.events[0].result.review,1)
            self.assertEqual(waiting.events[1].target,"human")
            self.assertFalse(worker.run_once())
            self.assertEqual(self.approve(id,step="wrong").status_code,409)
            self.assertEqual(self.approve(id).status_code,200)
            self.assertEqual(self.approve(id).status_code,409)
            self.advance(2)
        result=store.status(id)
        self.assertEqual(result.status,"completed")
        self.assertEqual([e.event for e in result.events],
                         ["automation","branch","approval_requested","approved","automation","completed"])
        self.assertEqual(result.events[-2].result.ready,1)
        self.assertEqual(jobs.list_jobs().jobs,[])

    def test_branch_short_circuit_and_reject(self):
        p=example()
        p["steps"][0]["automation"]["batch"]["records"][0]["received_cents"]=10000
        id=self.post("",p).json()["process_id"]
        self.advance(3)
        self.assertEqual(store.status(id).status,"completed")
        self.assertEqual(store.status(id).events[1].target,"done")
        p["event_id"]="reject"
        p["steps"][0]["automation"]["batch"]["records"][0]["received_cents"]=9950
        id=self.post("",p).json()["process_id"]
        self.advance(3)
        self.assertEqual(self.approve(id,"reject").json()["status"],"rejected")
        self.assertFalse(worker.run_once())

    def test_idempotency_concurrent_and_cancel(self):
        req=ProcessRequest.model_validate(example())
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids=list(pool.map(lambda _:store.submit(req).process_id,range(8)))
        self.assertEqual(len(set(ids)),1)
        body=example()
        body["steps"][0]["automation"]["batch"]["records"][0]["received_cents"]=5
        self.assertEqual(self.post("",body).status_code,409)
        id=ids[0]
        self.assertEqual(self.post("/cancel",{"process_id":id}).json()["status"],"cancelled")
        self.assertEqual(self.post("",example()).json()["status"],"cancelled")
        self.assertFalse(worker.run_once())
        self.assertEqual(len(self.client.get("/v1/processes",headers=self.headers).json()),1)
        self.assertEqual(self.post("",example(),{}).status_code,401)

    def test_agent_transaction_and_existing_approval(self):
        id=self.create("agent_review")
        self.advance(3)
        self.assertEqual(self.approve(id).status_code,200)
        self.advance(1)
        state=store.status(id)
        self.assertEqual(state.status,"waiting_agent")
        job_id=state.job_id
        self.assertEqual(len(jobs.list_jobs().jobs),1)
        self.assertFalse(worker.run_once())
        self.assertEqual(self.post("/cancel",{"process_id":id}).status_code,409)
        row=jobs.claim(25)
        self.assertEqual(row["id"],job_id)
        self.assertNotIn("document-1",row["request"])
        draft=Draft(job_id=job_id,article=Article(title="Synthetic",content="Synthetic content",
            knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}]),
            review=Review(recommendation="approve"))
        jobs.finish(job_id,draft,Usage(reports=2,incomplete=0))
        self.assertFalse(worker.run_once())
        self.assertEqual(jobs.status(job_id).status,"review")
        jobs.decide(Decision(job_id=job_id,decision="approve"))
        self.advance(2)
        state=store.status(id)
        self.assertEqual(state.status,"completed")
        self.assertEqual(state.events[-2].event,"agent_approved")
        self.assertEqual(state.events[-2].job_id,job_id)
        self.assertEqual(len(jobs.list_jobs().jobs),1)
        self.assertNotIn("Synthetic content",state.model_dump_json())

    def test_agent_atomic_rollback_and_interrupted_recovery(self):
        id=self.create("agent_review")
        self.advance(3)
        self.approve(id)
        # Simulate a failure between job insertion and process state commit.
        original=store._event
        def fail(conn,row,event,**kwargs):
            if event=="agent_queued":
                raise RuntimeError("simulated")
            return original(conn,row,event,**kwargs)
        with patch.object(store,"_event",side_effect=fail):
            self.advance(1)
        self.assertEqual(store.status(id).status,"failed")
        self.assertEqual(jobs.list_jobs().jobs,[])
        p=example();p["event_id"]="interrupted"
        id=self.post("",p).json()["process_id"]
        self.assertIsNotNone(store.claim())
        store.recover()
        self.assertEqual(store.status(id).error_code,"interrupted")
        self.assertFalse(worker.run_once())

    def test_job_cancel_stops_process(self):
        id=self.create("agent_review")
        self.advance(3);self.approve(id);self.advance(1)
        jobs.cancel(store.status(id).job_id)
        self.advance(1)
        self.assertEqual(store.status(id).error_code,"agent_failed")
        self.assertFalse(worker.run_once())

    def test_governance_role_owner_and_revocation(self):
        policy=self.root/"policy.yaml"
        data={"tenants":[{"id":"a","allow_model_processing":True},{"id":"b"}],
              "principals":[{"id":"alice","tenant":"a","roles":["analyst"],"key_env":"STARTER_PRINCIPAL_A"},
                            {"id":"bob","tenant":"b","roles":["operator"],"key_env":"STARTER_PRINCIPAL_B"}]}
        policy.write_text(yaml.safe_dump(data))
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"enforced","STARTER_GOVERNANCE_POLICY":str(policy),
                "STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
                "STARTER_PRINCIPAL_A":A,"STARTER_PRINCIPAL_B":B}):
            a={"X-API-Key":A};b={"X-API-Key":B}
            self.assertEqual(self.post("",example("agent_review"),a).status_code,403)
            data["principals"][0]["roles"]=["writer"]
            policy.write_text(yaml.safe_dump(data))
            id=self.post("",example("agent_review"),a).json()["process_id"]
            self.assertEqual(self.post("/status",{"process_id":id},b).status_code,404)
            self.assertEqual(self.client.get("/v1/processes",headers=b).json(),[])
            self.advance(3)
            self.assertEqual(self.post("/decision",{"process_id":id,"step_id":"human","decision":"approve"},a).status_code,200)
            data["tenants"][0]["allow_model_processing"]=False
            policy.write_text(yaml.safe_dump(data))
            self.advance(1)
            with jobs.db() as db:
                self.assertEqual(db.execute("SELECT error FROM processes").fetchone()[0],"authorization_changed")
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertEqual(self.post("/status",{"process_id":id},a).status_code,404)

    def test_worker_process_lock_and_persistent_resume(self):
        from filelock import FileLock
        id=self.create()
        command=[sys.executable,"-m","crewai_starter.processes.worker","--once"]
        with FileLock(str(jobs.path())+".process-worker.lock",timeout=0):
            r=subprocess.run(command,capture_output=True,text=True,timeout=30)
            self.assertEqual(r.returncode,2,r.stderr)
            self.assertEqual(store.status(id).status,"queued")
        r=subprocess.run(command,capture_output=True,text=True,timeout=30)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(store.status(id).current_step,"route")
        self.advance(2)
        self.assertEqual(store.status(id).status,"waiting_approval")
        self.approve(id)
        self.advance(2)
        self.assertEqual(store.status(id).status,"completed")

    def test_capacity_and_disabled_storage(self):
        with patch.object(store,"MAX_PROCESSES",1):
            self.create()
            self.assertEqual(self.post("",example("agent_review")).status_code,429)
        with patch.dict(os.environ,{"STARTER_JOBS_DB":""}):
            self.assertEqual(self.post("",example()).status_code,503)


if __name__=="__main__":
    unittest.main()
