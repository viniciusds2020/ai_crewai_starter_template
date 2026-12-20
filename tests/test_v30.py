"""Durable workflow, gateway, approval state transitions and governance tests."""
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
import yaml
from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.platform import store,worker,supervisor
from crewai_starter.platform.contracts import JobRequest,Decision,Review
from crewai_starter.schemas import Article
from crewai_starter.settings import Settings,ConfigurationError,build_llm
from crewai_starter.observability import record_usage
from crewai_starter.governance.policy import authorize
from crewai_starter.mcp_server import call_tool
import anyio

KEY="local-service-key-"*3
ARTICLE=Article(title="Draft",content="Synthetic draft",
                knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}])


def generation(request):
    record_usage({},SimpleNamespace(prompt_tokens=20,completion_tokens=10,total_tokens=30))
    return ARTICLE


def review(topic,article,settings):
    record_usage({},SimpleNamespace(prompt_tokens=10,completion_tokens=5,total_tokens=15))
    return Review(recommendation="approve",issues=[])


class PlatformTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.env=patch.dict(os.environ,{"STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),
                                        "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"fake",
                                        "GROQ_MODEL":"test-model","STARTER_GOVERNANCE_MODE":"local",
                                        "STARTER_TELEMETRY":"false","STARTER_INPUT_USD_PER_MTOK":"1",
                                        "STARTER_OUTPUT_USD_PER_MTOK":"2"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client=TestClient(create_app(KEY))
        self.headers={"X-API-Key":KEY}

    def post(self,path,body):
        return self.client.post("/v1/jobs"+path,json=body,headers=self.headers)

    def process(self,token_limit=0):
        with patch("crewai_starter.platform.worker.generate_article",side_effect=generation),patch(
                "crewai_starter.platform.worker.review",side_effect=review):
            return worker.run_once(25,token_limit)

    def test_rest_queue_lifecycle_and_human_gate(self):
        submitted=self.post("",{"template":"technical_runbook","topic":"Manual"});self.assertEqual(submitted.status_code,202,submitted.text)
        id=submitted.json()["job_id"];ref={"job_id":id}
        self.assertEqual(self.post("/result",ref).status_code,409)
        self.assertEqual(self.post("/decision",{**ref,"decision":"approve"}).status_code,409)
        self.assertTrue(self.process())
        state=self.post("/status",ref).json()
        self.assertEqual(state["status"],"review")
        self.assertEqual(state["usage"]["total_tokens"],45)
        self.assertAlmostEqual(state["usage"]["estimated_cost_usd"],60/1e6)
        self.assertEqual(self.post("/result",ref).status_code,409)
        self.assertEqual(self.post("/preview",ref).json()["article"]["title"],"Draft")
        self.assertEqual(self.post("/decision",{**ref,"decision":"approve"}).json()["status"],"approved")
        self.assertEqual(self.post("/result",ref).json()["review"]["recommendation"],"approve")
        self.assertEqual(self.post("/decision",{**ref,"decision":"reject"}).status_code,409)

    def test_cancel_reject_and_no_duplicate_execution(self):
        one=store.submit(JobRequest(topic="one"));store.cancel(one.job_id)
        self.assertFalse(self.process())
        two=store.submit(JobRequest(topic="two"));self.assertTrue(self.process())
        store.decide(Decision(job_id=two.job_id,decision="reject"))
        with self.assertRaises(store.JobError):store.draft(two.job_id)
        self.assertFalse(self.process())

    def test_atomic_claim_and_recovery(self):
        job=store.submit(JobRequest(topic="one"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows=list(pool.map(lambda _:store.claim(25),range(4)))
        self.assertEqual(sum(r is not None for r in rows),1)
        self.assertEqual(store.recover(),1)
        self.assertEqual(store.status(job.job_id).error_code,"interrupted")
        self.assertIsNone(store.claim(25))

    def test_daily_limit_and_token_quarantine(self):
        one=store.submit(JobRequest(topic="one"))
        two=store.submit(JobRequest(topic="two"))
        self.assertTrue(self.process(token_limit=40))
        self.assertEqual(store.status(one.job_id).error_code,"token_budget")
        self.assertIsNone(store.claim(1))
        self.assertEqual(store.status(two.job_id).status,"queued")

    def test_missing_usage_blocks_budget_before_supervisor(self):
        job=store.submit(JobRequest(topic="one"))
        with patch("crewai_starter.platform.worker.generate_article",return_value=ARTICLE),patch(
                "crewai_starter.platform.worker.review") as reviewer:
            worker.run_once(25,100)
            reviewer.assert_not_called()
        self.assertEqual(store.status(job.job_id).error_code,"token_budget")

    def test_model_route_change_and_no_untrusted_fields(self):
        job=store.submit(JobRequest(topic="one"))
        with patch.dict(os.environ,{"GROQ_MODEL":"changed"}),patch("crewai_starter.platform.worker.generate_article") as run:
            worker.run_once(25,0);run.assert_not_called()
        self.assertEqual(store.status(job.job_id).error_code,"configuration")
        self.assertEqual(self.post("",{"topic":"one","tenant":"fake"}).status_code,422)
        self.assertEqual(self.post("",{"topic":"one","provider":"openai"}).status_code,422)
        self.assertEqual(self.client.get("/v1/jobs").status_code,401)

    def test_gateway_and_supervisor_construction(self):
        with patch.dict(os.environ,{"STARTER_LLM_PROVIDER":"openai","OPENAI_API_KEY":"not-real","OPENAI_MODEL":"gpt-4o-mini"}):
            settings=Settings.from_env()
            self.assertEqual(settings.route,"openai/gpt-4o-mini")
            self.assertNotIn("not-real",repr(settings))
            with patch("crewai.LLM") as llm:
                build_llm(settings,temperature=0,timeout=30)
                self.assertEqual(llm.call_args.kwargs["model"],settings.route)
        with patch.dict(os.environ,{"STARTER_LLM_PROVIDER":"other"}):
            with self.assertRaises(ConfigurationError):Settings.from_env()
        crew=supervisor.build_review_crew(Settings.from_env())
        self.assertEqual(crew.agents[0].tools,[])
        self.assertFalse(crew.memory)

    def test_admin_shell_no_secrets_or_untrusted_html(self):
        result=self.client.get("/admin")
        self.assertEqual(result.status_code,200)
        self.assertIn("frame-ancestors 'none'",result.headers["Content-Security-Policy"])
        self.assertIn("CrewAI Workflow Console",result.text)
        self.assertNotIn(KEY,result.text)
        self.assertNotIn("innerHTML",result.text)

    def test_mcp_submit_status_and_result_gate(self):
        async def run():
            job=await call_tool("submit_job",{"topic":"one"})
            id=job["job_id"]
            result=await call_tool("get_job_status",{"job_id":id})
            self.assertEqual(result["status"],"queued")
            denied=await call_tool("get_job_result",{"job_id":id})
            self.assertTrue(denied.isError)
            listing=await call_tool("list_jobs",{})
            self.assertEqual(listing["jobs"][0]["job_id"],id)
        anyio.run(run)

    def setup_governance(self):
        policy=self.root/"policy.yaml"
        data={"tenants":[{"id":"a","allow_model_processing":True},{"id":"b","allow_model_processing":True}],
              "principals":[{"id":"alice","tenant":"a","key_env":"STARTER_PRINCIPAL_A","roles":["writer"]},
                            {"id":"bob","tenant":"b","key_env":"STARTER_PRINCIPAL_B","roles":["writer"]}]}
        policy.write_text(yaml.safe_dump(data))
        os.environ.update({"STARTER_GOVERNANCE_MODE":"enforced","STARTER_GOVERNANCE_POLICY":str(policy),
                           "STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),"STARTER_PRINCIPAL_A":"a"*40,
                           "STARTER_PRINCIPAL_B":"b"*40})
        return policy,data

    def test_governed_owner_isolation_and_worker_reauthorization(self):
        policy,data=self.setup_governance()
        with authorize("a"*40,"generate"):
            a=store.submit(JobRequest(topic="one"))
        with authorize("b"*40,"generate"):
            self.assertEqual(store.list_jobs().jobs,[])
            with self.assertRaises(store.JobError):store.status(a.job_id)
        def governed(req):
            from crewai_starter.governance.policy import current
            self.assertEqual(current().principal.id,"alice")
            self.assertTrue(req.require_sources)
            return generation(req)
        with patch("crewai_starter.platform.worker.generate_article",side_effect=governed),patch(
                "crewai_starter.platform.worker.review",side_effect=review):
            worker.run_once(25,0)
        with authorize("a"*40,"generate"):
            self.assertEqual(store.status(a.job_id).status,"review")
            store.decide(Decision(job_id=a.job_id,decision="approve"))
            self.assertEqual(store.draft(a.job_id,approved=True).article.title,"Draft")
        data["tenants"][0]["allow_model_processing"]=False
        policy.write_text(yaml.safe_dump(data))
        with authorize("b"*40,"generate"):
            with self.assertRaises(store.JobError):store.draft(a.job_id,approved=True)

    def test_policy_change_fails_job_and_db_mode_binding(self):
        policy,data=self.setup_governance()
        with authorize("a"*40,"generate"):
            a=store.submit(JobRequest(topic="one"))
        data["tenants"][0]["allow_model_processing"]=False
        policy.write_text(yaml.safe_dump(data))
        with patch("crewai_starter.platform.worker.generate_article") as gen:
            worker.run_once(25,0);gen.assert_not_called()
        with store.db() as conn:
            row=conn.execute("SELECT status,error,request FROM jobs WHERE id=?",(a.job_id,)).fetchone()
            self.assertEqual(row["error"],"authorization_changed")
            self.assertNotIn("a"*40,row["request"])
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local"}):
            with self.assertRaises(store.JobError):store.list_jobs()

    def test_governed_openai_forbidden_and_sensitive_topic(self):
        self.setup_governance()
        with authorize("a"*40,"generate"):
            with patch.dict(os.environ,{"STARTER_LLM_PROVIDER":"openai"}):
                with self.assertRaises(ConfigurationError):Settings.from_env()
            from crewai_starter.governance.policy import GovernanceError
            with self.assertRaises(GovernanceError):store.submit(JobRequest(topic="password=syntheticsecret123"))
            self.assertEqual(store.list_jobs().jobs,[])


if __name__=="__main__":
    unittest.main()
