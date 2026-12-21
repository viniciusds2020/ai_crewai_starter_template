"""Digital workforce: native specialties, explicit mission approval, atomic delegation."""
import os
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from types import SimpleNamespace
import anyio
import yaml
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.workforce import store
from crewai_starter.workforce.catalog import SPECIALISTS
from crewai_starter.workforce.contracts import MissionRequest, MissionDecision
from crewai_starter.platform import store as jobs, worker as job_worker
from crewai_starter.platform.contracts import JobRequest, Decision, Review
from crewai_starter.processes import worker as process_worker
from crewai_starter.schemas import Article
from crewai_starter.observability import record_usage
from crewai_starter.crew import build_crew
from crewai_starter.settings import Settings
from crewai_starter.mcp_server import call_tool

KEY="jarvis-service-key-"*3
A="a"*40
B="b"*40
ADMIN="d"*40
ROOT=Path(__file__).resolve().parents[1]/"examples"/"workforce"


def example(name="operations"):
    return json.loads((ROOT/(name+".json")).read_text())


class WorkforceTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        env=patch.dict(os.environ,{"STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),
            "STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),
            "STARTER_GOVERNANCE_MODE":"local","STARTER_SAAS_MODE":"off",
            "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"fake","GROQ_MODEL":"test-model",
            "STARTER_TELEMETRY":"false"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app(KEY))

    def post(self,path,body,key=KEY):
        return self.client.post("/v1/workforce/missions"+path,json=body,headers={"X-API-Key":key})

    def create(self,name="operations",key=KEY):
        r=self.post("",example(name),key)
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["mission_id"]

    def decision(self,id,decision="approve",key=KEY):
        return self.post("/decision",{"mission_id":id,"decision":decision},key)

    def test_catalog_and_native_specialists(self):
        catalog=store.catalog()
        self.assertEqual(catalog.coordinator,"Jarvis")
        self.assertEqual(len(catalog.specialists),7)
        for specialty,(role,_) in SPECIALISTS.items():
            req=JobRequest(template="workforce_"+specialty,topic="Synthetic").article_request()
            self.assertEqual(req.specialty,specialty)
            self.assertTrue(req.use_knowledge and req.require_sources)
        # Native CrewAI agent construction, no provider invocation.
        crew=build_crew("Synthetic",Settings(api_key="fake-test-key"),specialty="architecture")
        self.assertEqual(crew.agents[1].role,"AI and Data Solutions Architect")
        self.assertTrue(all(not a.tools and not a.allow_delegation for a in crew.agents))
        self.assertIn("Draft architecture alternatives",crew.tasks[1].description)

    def test_console_and_native_flow_specialty_propagation(self):
        from crewai_starter.service import generate_article, ServiceError
        from crewai_starter.retrieval import RetrievalContext
        from crewai_starter.knowledge import KnowledgeHit
        page=self.client.get("/workforce")
        self.assertEqual(page.status_code,200)
        self.assertIn("Jarvis",page.text)
        self.assertIn("frame-ancestors 'none'",page.headers["Content-Security-Policy"])
        self.assertNotIn("innerHTML",page.text)
        self.assertNotIn(KEY,page.text)
        hit=KnowledgeHit(document="test.md",chunk_id="a"*32,excerpt="Synthetic",score=1)
        article=Article(title="Draft",content="Synthetic",knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}])
        req=JobRequest(template="workforce_marketing",topic="Synthetic").article_request()
        with patch("crewai_starter.flow.prepare_context",return_value=RetrievalContext(knowledge=[hit],private_mode=True)),patch("crewai_starter.flow.run_article",return_value=article) as crew:
            result=generate_article(req)
            self.assertEqual(result.title,"Draft")
            self.assertEqual(crew.call_args.kwargs["specialty"],"marketing")
        # A specialist cannot cite a non-retrieved document.
        article.knowledge_sources[0].document="unretrieved.md"
        with patch("crewai_starter.flow.prepare_context",return_value=RetrievalContext(knowledge=[hit],private_mode=True)),patch("crewai_starter.flow.run_article",return_value=article):
            with self.assertRaises(ServiceError):
                generate_article(req)

    def test_mission_validation_and_reject_no_execution(self):
        self.assertEqual(self.post("",example(),key="bad").status_code,401)
        p=example();p["tasks"][0]["tool"]="execute"
        self.assertEqual(self.post("",p).status_code,422)
        p=example();p["tasks"][1]["id"]=p["tasks"][0]["id"]
        self.assertEqual(self.post("",p).status_code,422)
        p=example("architecture_review");p["tasks"][0]["work_type"]="arbitrary"
        self.assertEqual(self.post("",p).status_code,422)
        id=self.create()
        self.assertEqual(store.status(id).status,"pending_approval")
        self.assertFalse(process_worker.run_once())
        self.assertEqual(self.decision(id,"reject").json()["status"],"rejected")
        self.assertEqual(self.decision(id).status_code,409)
        self.assertEqual(self.decision(id,"reject").json()["status"],"rejected")
        self.assertEqual(jobs.list_jobs().jobs,[])
        self.assertFalse(process_worker.run_once())

    def test_real_deterministic_mission_and_exception_status(self):
        id=self.create()
        with patch("crewai_starter.settings.Settings.from_env",side_effect=AssertionError("model call")):
            result=self.decision(id)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()["status"],"in_progress")
            self.assertEqual([t["specialist"] for t in result.json()["tasks"]],["finance","commercial","administration"])
            for _ in range(6):
                self.assertTrue(process_worker.run_once())
            self.assertFalse(process_worker.run_once())
        status=store.status(id)
        self.assertEqual(status.status,"attention_required")
        self.assertEqual(status.completed,2)
        self.assertEqual(status.attention_required,1)
        self.assertEqual(status.tasks[0].review,1)
        self.assertEqual(status.tasks[0].child_status,"completed")
        self.assertEqual(jobs.list_jobs().jobs,[])
        self.assertEqual(self.decision(id).json()["status"],"attention_required")

    def test_advisory_approval_and_specialty_handoff(self):
        id=self.create("architecture_review")
        self.assertEqual(jobs.list_jobs().jobs,[])
        approval=self.decision(id)
        self.assertEqual(approval.status_code,200,approval.text)
        self.assertEqual(len(jobs.list_jobs().jobs),2)
        seen=[]
        def generate(req):
            seen.append(req.specialty)
            record_usage({},SimpleNamespace(prompt_tokens=10,completion_tokens=5,total_tokens=15))
            return Article(title="Draft",content="Synthetic result",knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}])
        def review(*_):
            record_usage({},SimpleNamespace(prompt_tokens=5,completion_tokens=2,total_tokens=7))
            return Review(recommendation="approve")
        with patch("crewai_starter.platform.worker.generate_article",side_effect=generate),patch("crewai_starter.platform.worker.review",side_effect=review):
            self.assertTrue(job_worker.run_once(25,0))
            self.assertTrue(job_worker.run_once(25,0))
        self.assertEqual(set(seen),{"architecture","quality"})
        status=store.status(id)
        self.assertEqual(status.status,"awaiting_review")
        self.assertEqual(status.awaiting_review,2)
        self.assertNotIn("Synthetic result",status.model_dump_json())
        for task in status.tasks:
            jobs.decide(Decision(job_id=task.child_id,decision="approve"))
        self.assertEqual(store.status(id).status,"completed")
        self.assertEqual(len(jobs.list_jobs().jobs),2)

    def test_atomic_rollback_and_replay(self):
        p=example("architecture_review")
        p["tasks"].insert(0,example()["tasks"][0])
        req=MissionRequest.model_validate(p)
        response=self.post("",p);id=response.json()["mission_id"]
        original=jobs.insert_prepared
        def fail(conn,request,scope,route):
            if request.template=="workforce_quality":
                raise jobs.JobError(429,"Queue capacity reached.")
            return original(conn,request,scope,route)
        with patch.object(jobs,"insert_prepared",side_effect=fail):
            self.assertEqual(self.decision(id).status_code,429)
        self.assertEqual(store.status(id).status,"pending_approval")
        self.assertEqual(jobs.list_jobs().jobs,[])
        self.assertFalse(process_worker.run_once())
        # Same mission and same approval can be retried; exactly one child per task.
        self.assertEqual(self.post("",p).json()["mission_id"],id)
        self.assertEqual(self.decision(id).status_code,200)
        self.assertEqual(self.decision(id).status_code,200)
        self.assertEqual(len(jobs.list_jobs().jobs),2)
        with store.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM processes").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT count(*) FROM workforce_children").fetchone()[0],3)
        p["title"]="Different"
        self.assertEqual(self.post("",p).status_code,409)

    def test_concurrent_mission_idempotency_and_approval(self):
        req=MissionRequest.model_validate(example("architecture_review"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids=list(pool.map(lambda _:store.submit(req).mission_id,range(8)))
        self.assertEqual(len(set(ids)),1)
        decision=MissionDecision(mission_id=ids[0],decision="approve")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:store.decide(decision).status,range(8)))
        self.assertEqual(set(results),{"in_progress"})
        self.assertEqual(len(jobs.list_jobs().jobs),2)

    def test_mcp_planning_without_approval(self):
        async def run():
            catalog=await call_tool("get_workforce_catalog",{})
            self.assertEqual(len(catalog["specialists"]),7)
            mission=await call_tool("plan_mission",example())
            self.assertEqual(mission["status"],"pending_approval")
            status=await call_tool("get_mission_status",{"mission_id":mission["mission_id"]})
            self.assertEqual(status["status"],"pending_approval")
            listed=await call_tool("list_missions",{})
            self.assertEqual(len(listed["missions"]),1)
        anyio.run(run)
        self.assertFalse(process_worker.run_once())

    def test_governance_and_saas_quotas(self):
        policy=self.root/"policy.yaml"
        plan={"code":"trial","jobs_per_day":1,"max_active_jobs":1,"max_active_processes":3,
              "max_active_schedules":1,"trigger_runs_per_day":1,"automation_records_per_day":10,
              "max_pending_missions":1,"max_retained_missions":3}
        data={"tenants":[{"id":"alpha","allow_model_processing":True,"plan":plan},
                         {"id":"beta","allow_model_processing":False,"plan":plan}],
              "principals":[{"id":"alice","tenant":"alpha","roles":["writer"],"key_env":"STARTER_PRINCIPAL_A"},
                            {"id":"bob","tenant":"beta","roles":["analyst"],"key_env":"STARTER_PRINCIPAL_B"},
                            {"id":"admin","tenant":"alpha","roles":["tenant_admin"],"key_env":"STARTER_PRINCIPAL_ADMIN"}]}
        policy.write_text(yaml.safe_dump(data))
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"on","STARTER_GOVERNANCE_MODE":"enforced",
            "STARTER_GOVERNANCE_POLICY":str(policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
            "STARTER_PRINCIPAL_A":A,"STARTER_PRINCIPAL_B":B,"STARTER_PRINCIPAL_ADMIN":ADMIN}):
            self.assertEqual(self.post("",example("architecture_review"),B).status_code,403)
            id=self.create("architecture_review",A)
            self.assertEqual(self.post("/status",{"mission_id":id},B).status_code,404)
            self.assertEqual(self.decision(id,key=B).status_code,404)
            p=example()
            self.assertEqual(self.post("",p,A).status_code,429)
            self.assertEqual(self.decision(id,key=A).status_code,429)
            # Two planned jobs cannot evade one-job tenant quota by mission batching.
            with store.db() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertEqual(self.client.get("/v1/saas/usage",headers={"X-API-Key":ADMIN}).json()["pending_missions"],1)
            self.assertEqual(self.decision(id,"reject",A).status_code,200)
            beta=self.create(key=B)
            self.assertEqual(self.decision(beta,key=B).status_code,200)
            self.assertEqual(self.client.get("/v1/saas/usage",headers={"X-API-Key":ADMIN}).json()["retained_missions"],1)
            # Policy revision change hides old mission, preventing stale approval.
            data["tenants"][0]["plan"]["code"]="changed"
            policy.write_text(yaml.safe_dump(data))
            self.assertEqual(self.post("/status",{"mission_id":id},A).status_code,404)

if __name__=="__main__":
    unittest.main()
