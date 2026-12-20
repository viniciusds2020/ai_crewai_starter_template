"""SaaS trust mode, atomic quotas, tenant reports, model gate and isolation."""
import os
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from types import SimpleNamespace
import yaml
import anyio
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.governance.policy import authorize, GovernanceError
from crewai_starter.saas import limits
from crewai_starter.platform import store as jobs, worker as job_worker
from crewai_starter.platform.contracts import JobRequest, Usage
from crewai_starter.triggers import store as triggers, worker as trigger_worker
from crewai_starter.processes import store as processes, worker as process_worker
from crewai_starter.automation.contracts import AutomationRequest
from crewai_starter.automation.service import run_automation
from crewai_starter.schemas import Article
from crewai_starter.observability import record_usage
from crewai_starter.settings import Settings, build_llm
from crewai_starter.mcp_server import call_tool

A="a"*40
A2="c"*40
B="b"*40
ADMIN="d"*40
ADMIN_B="e"*40
BATCH={"batch":{"workflow":"invoice_reconciliation","records":[
    {"record_id":"opaque1","expected_cents":100,"received_cents":100}]}}
PLAN={"code":"trial","jobs_per_day":2,"max_active_jobs":2,"max_active_processes":1,
      "max_active_schedules":1,"trigger_runs_per_day":1,"automation_records_per_day":2,
      "observed_tokens_per_job":40}
ROOT=Path(__file__).resolve().parents[1]/"examples"/"processes"


class SaaSTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.policy=self.root/"policy.yaml"
        self.data={"tenants":[{"id":"alpha","allow_model_processing":True,"plan":dict(PLAN)},
                              {"id":"beta","allow_model_processing":True,"plan":dict(PLAN)}],
                   "principals":[{"id":"a","tenant":"alpha","roles":["writer","analyst"],"key_env":"STARTER_PRINCIPAL_A"},
                                 {"id":"a2","tenant":"alpha","roles":["writer"],"key_env":"STARTER_PRINCIPAL_A2"},
                                 {"id":"b","tenant":"beta","roles":["writer"],"key_env":"STARTER_PRINCIPAL_B"},
                                 {"id":"admin","tenant":"alpha","roles":["tenant_admin"],"key_env":"STARTER_PRINCIPAL_ADMIN"},
                                 {"id":"admin","tenant":"beta","roles":["tenant_admin"],"key_env":"STARTER_PRINCIPAL_ADMIN_B"}]}
        self.write_policy()
        env=patch.dict(os.environ,{"STARTER_SAAS_MODE":"on","STARTER_GOVERNANCE_MODE":"enforced",
            "STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
            "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),
            "STARTER_PRINCIPAL_A":A,"STARTER_PRINCIPAL_A2":A2,"STARTER_PRINCIPAL_B":B,
            "STARTER_PRINCIPAL_ADMIN":ADMIN,"STARTER_PRINCIPAL_ADMIN_B":ADMIN_B,
            "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"test",
            "STARTER_TELEMETRY":"false","STARTER_INPUT_USD_PER_MTOK":"1","STARTER_OUTPUT_USD_PER_MTOK":"2"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused-service-key-"*3))

    def write_policy(self):
        self.policy.write_text(yaml.safe_dump(self.data))

    def post(self,path,body,key=A):
        return self.client.post(path,json=body,headers={"X-API-Key":key})

    def get(self,path,key=ADMIN):
        return self.client.get(path,headers={"X-API-Key":key})

    def report(self,key=ADMIN):
        r=self.get("/v1/saas/usage",key)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def test_plan_roles_and_suspension(self):
        self.assertEqual(self.get("/v1/saas/plan").json()["plan"]["code"],"trial")
        self.assertEqual(self.get("/v1/saas/plan",A).status_code,403)
        self.assertEqual(self.post("/v1/automations/run",BATCH,ADMIN).status_code,403)
        self.assertEqual(self.post("/v1/jobs",{"topic":"test"},ADMIN).status_code,403)
        self.data["tenants"][0]["plan"]["active"]=False;self.write_policy()
        self.assertEqual(self.post("/v1/automations/run",BATCH).status_code,403)
        self.assertEqual(self.get("/v1/saas/plan").status_code,403)
        self.assertEqual(self.get("/v1/saas/plan",ADMIN_B).status_code,200)

    def test_saas_requires_enforcement_and_complete_plans(self):
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local"}):
            self.assertEqual(self.get("/v1/saas/plan").status_code,503)
        del self.data["tenants"][0]["plan"];self.write_policy()
        self.assertEqual(self.get("/v1/saas/plan").status_code,503)
        self.data["tenants"][0]["plan"]={**PLAN,"jobs_per_day":True};self.write_policy()
        self.assertEqual(self.get("/v1/saas/plan").status_code,503)

    def test_daily_jobs_across_principals_and_revisions(self):
        one=self.post("/v1/jobs",{"topic":"one"});self.assertEqual(one.status_code,202,one.text)
        two=self.post("/v1/jobs",{"topic":"two"},A2);self.assertEqual(two.status_code,202)
        self.assertEqual(self.post("/v1/jobs",{"topic":"quota"}).status_code,429)
        self.assertEqual(self.post("/v1/jobs",{"topic":"other"},B).status_code,202)
        self.assertEqual(self.post("/v1/jobs/status",{"job_id":one.json()["job_id"]},A2).status_code,404)
        self.assertEqual(self.report()["jobs_submitted_today"],2)
        self.assertEqual(self.report(ADMIN_B)["jobs_submitted_today"],1)
        self.data["tenants"][0]["plan"]["code"]="changed";self.write_policy()
        self.assertEqual(self.post("/v1/jobs",{"topic":"still quota"}).status_code,429)
        self.assertEqual(self.report()["jobs_submitted_today"],2)

    def test_atomic_concurrent_automation_budget(self):
        req=AutomationRequest.model_validate(BATCH)
        def attempt(i):
            try:
                with authorize(A if i%2 else A2,"automation"):
                    limits.reserve_automation(len(req.batch.records))
                return True
            except limits.QuotaError:
                return False
        with ThreadPoolExecutor(max_workers=5) as pool:
            results=list(pool.map(attempt,range(10)))
        self.assertEqual(sum(results),2)
        self.assertEqual(self.post("/v1/automations/run",BATCH).status_code,429)
        self.assertEqual(self.post("/v1/automations/run",BATCH,B).status_code,200)
        self.assertEqual(self.report()["automation_records_today"],2)
        self.assertEqual(self.report(ADMIN_B)["automation_records_today"],1)

    def test_process_trigger_admissions_and_replay(self):
        p=json.loads((ROOT/"invoice_review.json").read_text())
        one=self.post("/v1/processes",p);self.assertEqual(one.status_code,202,one.text)
        self.assertEqual(self.post("/v1/processes",p).json()["process_id"],one.json()["process_id"])
        p["event_id"]="next"
        self.assertEqual(self.post("/v1/processes",p,A2).status_code,429)
        self.assertEqual(self.post("/v1/processes",p,B).status_code,202)
        schedule={"automation":BATCH,"first_run_at":triggers.now().isoformat()}
        self.assertEqual(self.post("/v1/triggers/schedules",schedule).status_code,201)
        self.assertEqual(self.post("/v1/triggers/schedules",schedule,A2).status_code,429)
        self.assertEqual(self.post("/v1/triggers/schedules",schedule,B).status_code,201)
        event={"event_id":"one","automation":BATCH}
        r=self.post("/v1/triggers/webhook",event);self.assertEqual(r.status_code,202)
        self.assertEqual(self.post("/v1/triggers/webhook",event).json()["run_id"],r.json()["run_id"])
        event["event_id"]="two"
        self.assertEqual(self.post("/v1/triggers/webhook",event,A2).status_code,429)
        # Alpha's saturated schedule doesn't starve beta.
        self.assertTrue(triggers.dispatch_due())
        self.assertFalse(triggers.dispatch_due())
        self.assertEqual(self.report()["trigger_runs_today"],1)
        self.assertEqual(self.report(ADMIN_B)["trigger_runs_today"],1)
        self.assertEqual(self.report()["active_processes"],1)
        self.assertEqual(self.report()["active_schedules"],1)

    def test_worker_quota_includes_real_automation_and_hybrid(self):
        # Two records consumed synchronously, hybrid cannot bypass.
        for _ in range(2):
            self.assertEqual(self.post("/v1/automations/run",BATCH).status_code,200)
        hybrid={"automation":BATCH,"review_job":{"topic":"review"}}
        self.assertEqual(self.post("/v1/automations/hybrid",hybrid).status_code,429)
        event={"event_id":"one","automation":BATCH}
        id=self.post("/v1/triggers/webhook",event).json()["run_id"]
        self.assertTrue(trigger_worker.run_once())
        self.assertEqual(self.post("/v1/triggers/runs/status",{"run_id":id}).json()["error_code"],"tenant_quota")
        p=json.loads((ROOT/"invoice_review.json").read_text())
        id=self.post("/v1/processes",p).json()["process_id"]
        self.assertTrue(process_worker.run_once())
        self.assertEqual(self.post("/v1/processes/status",{"process_id":id}).json()["error_code"],"tenant_quota")

    def test_model_gate_and_observed_token_limit(self):
        payload={"topic":"one","use_knowledge":True}
        with patch("crewai_starter.service._run_flow") as flow:
            self.assertEqual(self.post("/v1/articles",payload).status_code,403)
            flow.assert_not_called()
        with patch("crewai_starter.structured.service.plan_sql") as planner:
            self.assertEqual(self.post("/v1/data/query",{"question":"select rows"},A).status_code,403)
            planner.assert_not_called()
        # MCP direct generation is also blocked; the worker can construct a model.
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MCP_KEY":A}):
            result=anyio.run(call_tool,"generate_article",payload)
            self.assertTrue(result.isError)
        with authorize(A,"generate"):
            with self.assertRaises(GovernanceError):
                build_llm(Settings.from_env(),temperature=0,timeout=30)
            with limits.worker_model_scope(),patch("crewai.LLM") as llm:
                build_llm(Settings.from_env(),temperature=0,timeout=30)
                llm.assert_called_once()
        id=self.post("/v1/jobs",{"topic":"metered"}).json()["job_id"]
        def generate(request):
            record_usage({},SimpleNamespace(prompt_tokens=30,completion_tokens=20,total_tokens=50))
            return Article(title="Test",content="Synthetic",knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}])
        with patch("crewai_starter.platform.worker.generate_article",side_effect=generate),patch("crewai_starter.platform.worker.review") as review:
            self.assertTrue(job_worker.run_once(25,0))
            review.assert_not_called()
        status=self.post("/v1/jobs/status",{"job_id":id}).json()
        self.assertEqual(status["error_code"],"token_budget")
        report=self.report()
        self.assertEqual(report["observed_tokens_this_month"],50)
        self.assertEqual(report["jobs_with_complete_tokens"],1)
        self.assertAlmostEqual(report["estimated_known_cost_usd"],70/1e6)
        self.assertEqual(self.report(ADMIN_B)["observed_tokens_this_month"],0)

    def test_unknown_usage_and_trust_binding(self):
        id=self.post("/v1/jobs",{"topic":"one"}).json()["job_id"]
        self.assertEqual(jobs.claim(25)["id"],id)
        jobs.recover()
        report=self.report()
        self.assertEqual(report["jobs_with_unknown_tokens"],1)
        self.assertIsNone(report["estimated_known_cost_usd"])
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"off"}):
            self.assertEqual(self.post("/v1/jobs",{"topic":"not downgrade"}).status_code,503)
            self.assertEqual(self.post("/v1/triggers/webhook",{"event_id":"x","automation":BATCH}).status_code,503)

    def test_atomic_job_admission_and_retained_capacity(self):
        self.data["tenants"][0]["plan"]["max_active_jobs"]=1
        self.data["tenants"][0]["plan"]["max_retained_jobs"]=1
        self.data["tenants"][0]["plan"]["max_retained_processes"]=1
        self.data["tenants"][0]["plan"]["max_retained_schedules"]=1
        self.write_policy()
        def submit(i):
            try:
                with authorize(A if i%2 else A2,"generate"):
                    return jobs.submit(JobRequest(topic="parallel")).job_id
            except limits.QuotaError:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids=[id for id in pool.map(submit,range(8)) if id]
        self.assertEqual(len(ids),1)
        row=jobs.claim(25)
        self.assertEqual(row["id"],ids[0])
        jobs.finish(ids[0],None,Usage(reports=0,incomplete=0),"execution")
        self.assertEqual(self.post("/v1/jobs",{"topic":"retained"}).status_code,429)
        p=json.loads((ROOT/"invoice_review.json").read_text())
        id=self.post("/v1/processes",p).json()["process_id"]
        self.assertEqual(self.post("/v1/processes/cancel",{"process_id":id}).status_code,200)
        p["event_id"]="another"
        self.assertEqual(self.post("/v1/processes",p).status_code,429)
        schedule={"automation":BATCH,"first_run_at":triggers.now().isoformat()}
        id=self.post("/v1/triggers/schedules",schedule).json()["schedule_id"]
        self.assertEqual(self.post("/v1/triggers/schedules/cancel",{"schedule_id":id}).status_code,200)
        self.assertEqual(self.post("/v1/triggers/schedules",schedule).status_code,429)
        report=self.report()
        self.assertEqual((report["retained_jobs"],report["retained_processes"],report["retained_schedules"]),(1,1,1))
        self.assertEqual((report["active_jobs"],report["active_processes"],report["active_schedules"]),(0,0,0))

    def test_claim_skips_saturated_tenant(self):
        # Yesterday's retained backlog must not bypass today's start quota.
        first=self.post("/v1/jobs",{"topic":"one"}).json()["job_id"]
        second=self.post("/v1/jobs",{"topic":"two"},A2).json()["job_id"]
        self.assertEqual(jobs.claim(25)["id"],first)
        jobs.finish(first,None,Usage(reports=0,incomplete=0),"execution")
        self.assertEqual(jobs.claim(25)["id"],second)
        jobs.finish(second,None,Usage(reports=0,incomplete=0),"execution")
        with jobs.db() as conn:
            conn.execute("UPDATE jobs SET created='2020-01-01T00:00:00+00:00'")
        backlog=self.post("/v1/jobs",{"topic":"backlog"}).json()["job_id"]
        other=self.post("/v1/jobs",{"topic":"beta"},B).json()["job_id"]
        self.assertEqual(jobs.claim(25)["id"],other)
        self.assertIsNone(jobs.claim(25))
        with authorize(A,"generate"):
            self.assertEqual(jobs.status(backlog).status,"queued")


if __name__=="__main__":
    unittest.main()
