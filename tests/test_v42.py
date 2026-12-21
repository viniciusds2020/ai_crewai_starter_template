"""LLMOps budget isolation, model pins and offline tooling; synthetic fixtures only."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.platform import worker, store
from crewai_starter.platform.contracts import Review
from crewai_starter.schemas import Article
from crewai_starter.settings import Settings, ConfigurationError
from crewai_starter.observability import record_usage
from crewai_starter.llmops import budget, offline
from crewai_starter.evaluation.contracts import Dataset, Answers, Gates

ROOT=Path(__file__).resolve().parents[1]/"examples"
ARTICLE=Article(title="Draft",content="Synthetic",knowledge_sources=[{"document":"test.md","chunk_id":"a"*32}])
A="a"*40
B="b"*40
ADMIN="c"*40


def generation(_):
    record_usage({},SimpleNamespace(prompt_tokens=20,completion_tokens=10,total_tokens=30))
    return ARTICLE


def review(*_):
    record_usage({},SimpleNamespace(prompt_tokens=10,completion_tokens=5,total_tokens=15))
    return Review(recommendation="approve")


class CostTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        policy=self.root/"policy.yaml"
        plan={"code":"trial","jobs_per_day":10,"max_active_jobs":10,"max_active_processes":1,
              "max_active_schedules":1,"trigger_runs_per_day":1,"automation_records_per_day":2,
              "observed_tokens_per_job":1000}
        policy.write_text(yaml.safe_dump({"tenants":[{"id":n,"allow_model_processing":True,"plan":plan} for n in ("alpha","beta")],
            "principals":[{"id":"a","tenant":"alpha","roles":["writer"],"key_env":"STARTER_PRINCIPAL_A"},
                          {"id":"b","tenant":"beta","roles":["writer"],"key_env":"STARTER_PRINCIPAL_B"},
                          {"id":"admin","tenant":"alpha","roles":["tenant_admin"],"key_env":"STARTER_PRINCIPAL_ADMIN"}]}))
        self.path=self.root/"profile.json"
        self.data={"route":"groq/test","artifact_revision":"test-v1","input_micro_usd_per_mtok":1000000,
                   "output_micro_usd_per_mtok":2000000,"max_job_micro_usd":100,
                   "max_tenant_day_micro_usd":60,"max_deployment_day_micro_usd":120}
        self.write()
        env=patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on",
          "STARTER_PRODUCTION_MODE":"off","STARTER_GOVERNANCE_POLICY":str(policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),"STARTER_PRINCIPAL_A":A,"STARTER_PRINCIPAL_B":B,
          "STARTER_PRINCIPAL_ADMIN":ADMIN,"STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"test",
          "STARTER_LLMOPS_PROFILE":str(self.path)})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))

    def write(self):
        self.path.write_text(json.dumps(self.data))

    def submit(self,key=A):
        r=self.client.post("/v1/jobs",json={"topic":"synthetic"},headers={"X-API-Key":key})
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["job_id"]

    def status(self,id_,key=A):
        r=self.client.post("/v1/jobs/status",json={"job_id":id_},headers={"X-API-Key":key})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def test_daily_tenant_and_deployment_budget(self):
        with patch.object(worker,"generate_article",side_effect=generation) as gen, patch.object(worker,"review",side_effect=review):
            a=self.submit()
            worker.run_once(25,0)
            self.assertEqual(self.status(a)["status"],"review")
            self.assertEqual(self.status(a)["usage"]["llmops_cost_micro_usd"],60)
            second=self.submit()
            worker.run_once(25,0)
            self.assertEqual(self.status(second)["error_code"],"cost_budget")
            self.assertEqual(self.status(second)["usage"]["llmops_cost_micro_usd"],0)
            beta=self.submit(B)
            worker.run_once(25,0)
            self.assertEqual(self.status(beta,B)["status"],"review")
            self.assertEqual(gen.call_count,2)
            response=self.client.get("/v1/llmops/usage",headers={"X-API-Key":ADMIN})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["known_micro_usd"],60)
            self.assertEqual(response.json()["tenant_known_remaining_micro_usd"],0)
            self.assertEqual(self.client.get("/v1/llmops/usage",headers={"X-API-Key":A}).status_code,403)

    def test_stop_before_review_and_quarantine_overshoot(self):
        self.data["max_job_micro_usd"]=40;self.write()
        id_=self.submit()
        with patch.object(worker,"generate_article",side_effect=generation), patch.object(worker,"review") as supervisor:
            worker.run_once(25,0)
            supervisor.assert_not_called()
        self.assertEqual(self.status(id_)["error_code"],"cost_budget")
        self.assertEqual(self.status(id_)["usage"]["llmops_cost_micro_usd"],40)

    def test_final_over_budget_draft_quarantined_cost_retained(self):
        self.data["max_job_micro_usd"]=50;self.write()
        id_=self.submit()
        with patch.object(worker,"generate_article",side_effect=generation),patch.object(worker,"review",side_effect=review) as supervisor:
            worker.run_once(25,0)
            supervisor.assert_called_once()
        status=self.status(id_)
        self.assertEqual(status["error_code"],"cost_budget")
        self.assertEqual(status["usage"]["llmops_cost_micro_usd"],60)
        self.assertEqual(self.client.post("/v1/jobs/preview",json={"job_id":id_},headers={"X-API-Key":A}).status_code,409)

    def test_unknown_usage_blocks_other_tenant(self):
        first=self.submit()
        with patch.object(worker,"generate_article",return_value=ARTICLE), patch.object(worker,"review") as supervisor:
            worker.run_once(25,0)
            supervisor.assert_not_called()
        self.assertIsNone(self.status(first)["usage"]["llmops_cost_micro_usd"])
        second=self.submit(B)
        with patch.object(worker,"generate_article") as gen:
            worker.run_once(25,0);gen.assert_not_called()
        self.assertEqual(self.status(second,B)["error_code"],"cost_budget")
        report=self.client.get("/v1/llmops/usage",headers={"X-API-Key":ADMIN}).json()
        self.assertFalse(report["estimate_complete"])
        self.assertIsNone(report["tenant_known_remaining_micro_usd"])

    def test_profile_drift_and_interrupted_run(self):
        id_=self.submit()
        self.data["artifact_revision"]="test-v2";self.write()
        with patch.object(worker,"generate_article") as gen:
            worker.run_once(25,0);gen.assert_not_called()
        self.assertEqual(self.status(id_)["error_code"],"configuration")
        interrupted=self.submit()
        self.assertEqual(store.claim(25)["id"],interrupted)
        store.recover()
        second=self.submit()
        with patch.object(worker,"generate_article") as gen:
            worker.run_once(25,0);gen.assert_not_called()
        self.assertEqual(self.status(second)["error_code"],"cost_budget")

    def test_missing_review_usage_and_invalid_profile(self):
        id_=self.submit()
        with patch.object(worker,"generate_article",side_effect=generation),patch.object(worker,"review",return_value=Review(recommendation="approve")):
            worker.run_once(25,0)
        self.assertEqual(self.status(id_)["error_code"],"cost_budget")
        self.assertIsNone(self.status(id_)["usage"]["llmops_cost_micro_usd"])
        self.data["route"]="groq/other";self.write()
        with self.assertRaises(ConfigurationError):
            Settings.from_env().admission_route

    def test_scope_blocks_new_crews_and_unknown_kickoff(self):
        from unittest.mock import Mock
        settings=Settings.from_env()
        profile=budget.profile_for(settings)
        totals={"reports":0,"incomplete":0,"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}
        crew=Mock();crew.kickoff.side_effect=RuntimeError("synthetic")
        with budget.scoped(profile,settings.admission_route,100,totals) as scoped:
            with self.assertRaises(RuntimeError):
                budget.tracked_kickoff(crew,inputs={})
            self.assertEqual(totals["incomplete"],1)
            with self.assertRaises(ConfigurationError):
                budget.check_model(settings)
            self.assertTrue(scoped.blocked)
        crew.kickoff.assert_called_once()


class OfflineTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local","STARTER_SAAS_MODE":"off","STARTER_PRODUCTION_MODE":"off","STARTER_LLMOPS_PROFILE":""})
        env.start();self.addCleanup(env.stop)

    def comparison(self, gate=None,candidate=None):
        r=offline.read_model
        return offline.compare(r(ROOT/"evaluation/goldens.json",Dataset),ROOT/"evaluation/corpus",
            r(ROOT/"evaluation/gates.json",Gates),r(ROOT/"llmops/baseline-answers.json",Answers),
            candidate or r(ROOT/"llmops/candidate-answers.json",Answers),
            r(ROOT/"llmops/baseline-profile.json",budget.Profile),r(ROOT/"llmops/candidate-profile.json",budget.Profile),
            gate or offline.ComparisonGate())

    def test_recorded_model_comparison_and_gate(self):
        result=self.comparison()
        self.assertTrue(result["passed"])
        self.assertEqual(result["cases"],13)
        self.assertLess(result["candidate"]["estimated_micro_usd"],result["baseline"]["estimated_micro_usd"])
        self.assertFalse(self.comparison(offline.ComparisonGate(max_candidate_cost_ratio=.01))["passed"])

    def test_missing_measurement_and_quality_regression(self):
        a=offline.read_model(ROOT/"llmops/candidate-answers.json",Answers)
        missing=a.model_copy(update={"records":[a.records[0].model_copy(update={"latency_ms":None}),*a.records[1:]]})
        with self.assertRaises(ValueError):
            self.comparison(candidate=missing)
        wrong=a.model_copy(update={"records":[a.records[0].model_copy(update={"answer":"unrelated"}),*a.records[1:]]})
        self.assertIn("candidate_quality",self.comparison(candidate=wrong)["failures"])

    def test_group_split_deterministic_and_private(self):
        data=offline.read_model(ROOT/"llmops/training.json",offline.TrainingDataset)
        with TemporaryDirectory() as root:
            a=Path(root)/"a";b=Path(root)/"b"
            report=offline.prepare(data,a)
            self.assertEqual(report,offline.prepare(data,b))
            mapping={r.instruction:r.group for r in data.records}
            def groups(name):
                return {mapping[json.loads(line)["messages"][0]["content"]] for line in (a/name).read_text().splitlines()}
            self.assertFalse(groups("train.jsonl") & groups("validation.jsonl"))
            self.assertEqual((a/"train.jsonl").stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError):
                offline.prepare(data,a)

    def test_dataset_approval_and_sensitive_rejection(self):
        raw=json.loads((ROOT/"llmops/training.json").read_text())
        raw["records"][0]["approved_for_training"]=False
        with self.assertRaises(ValueError):
            offline.TrainingDataset.model_validate(raw)
        raw["records"][0]["approved_for_training"]=True
        raw["records"][0]["instruction"]="Email foo@example.com"
        with self.assertRaises(ValueError):
            offline.TrainingDataset.model_validate(raw)
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"enforced"}):
            with self.assertRaises(ConfigurationError):
                offline.local_only()


if __name__=="__main__":
    unittest.main()
