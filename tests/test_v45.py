"""Billing uses synthetic pricing, SQLite state, no external payment or provider."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.billing import service as billing
from crewai_starter.platform import store
from crewai_starter.platform.contracts import Usage
from crewai_starter.ops import main

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
ADMIN="c"*40
BADMIN="d"*40

BATCH={"batch":{"workflow":"document_intake","records":[{"record_id":"document-1","category":"legal","metadata_complete":True}]}}
PROCESS={"event_id":"process-1","steps":[{"kind":"automation","id":"intake","automation":BATCH,"next":"end"},{"kind":"end","id":"end"}]}


class BillingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.policy=self.root/"policy.yaml"
        self.policy.write_bytes((ROOT/"examples/saas/policy.yaml").read_bytes())
        self.pricing=self.root/"pricing.json"
        self.data=json.loads((ROOT/"examples/billing/pricing.json").read_text())
        self.data["plans"][0].update({"monthly_fee_brl_cents":10000,
            "agent_jobs":{"included":1,"overage_brl_cents":200},
            "automation_records":{"included":1,"overage_brl_cents":5},
            "process_runs":{"included":0,"overage_brl_cents":25}})
        self.write()
        env=patch.dict(os.environ,{"STARTER_PORTAL":"on","STARTER_IDENTITY":"off","STARTER_BILLING":"on",
          "STARTER_BILLING_PRICING":str(self.pricing),"STARTER_GOVERNANCE_MODE":"enforced",
          "STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off","STARTER_INTEGRATIONS":"off",
          "STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":A,"STARTER_PRINCIPAL_DEMO_B":B,
          "STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,"STARTER_PRINCIPAL_DEMO_B_ADMIN":BADMIN,
          "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"synthetic",
          "STARTER_LLMOPS_PROFILE":""})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))
        self.period=billing.month()

    def write(self):
        self.pricing.write_text(json.dumps(self.data))

    def open(self,tenant="demo_a"):
        return billing.open_period(tenant,self.period)

    def post(self,path,data,key=A):
        return self.client.post(path,json=data,headers={"X-API-Key":key})

    def run_auto(self,key=A):
        return self.post("/v1/automations/run",BATCH,key)

    def submit_job(self):
        r=self.post("/v1/jobs",{"topic":"synthetic"})
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["job_id"]

    def finish_job(self,expected,cost=1000000):
        row=store.claim(100)
        self.assertEqual(row["id"],expected)
        store.finish(expected,None,Usage(reports=1,incomplete=0,total_tokens=10,llmops_cost_micro_usd=cost),"synthetic")

    def report(self,tenant="demo_a"):
        return billing.operator_report(tenant,self.period)

    def test_opt_in_and_missing_cycle_fails_before_meter(self):
        self.assertEqual(self.run_auto().status_code,409)
        self.assertEqual(self.post("/v1/processes",PROCESS).status_code,409)
        self.assertEqual(self.post("/v1/jobs",{"topic":"synthetic"}).status_code,409)
        self.open()
        self.assertEqual(self.report()["total_brl_cents"],10000)
        with patch.dict(os.environ,{"STARTER_BILLING":"off"}):
            self.assertEqual(self.post("/v1/billing/statement",{"period":self.period},ADMIN).status_code,404)
            self.assertEqual(self.run_auto().status_code,503)
            self.assertEqual(self.post("/v1/jobs",{"topic":"synthetic"}).status_code,503)
            self.assertEqual(self.post("/v1/processes",PROCESS).status_code,503)
        self.assertEqual(self.report()["automation_runs"],0)
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"off"}):
            self.assertEqual(self.run_auto().status_code,503)

    def test_metering_rounding_idempotency_and_real_api_authorization(self):
        self.open()
        self.open("demo_b")
        self.assertEqual(self.run_auto().status_code,200)
        self.assertEqual(self.run_auto().status_code,200)
        p=self.post("/v1/processes",PROCESS)
        self.assertEqual(p.status_code,202,p.text)
        self.assertEqual(self.post("/v1/processes",PROCESS).json()["process_id"],p.json()["process_id"])
        first=self.submit_job(); self.finish_job(first)
        second=self.submit_job(); self.finish_job(second)
        cancelled=self.submit_job()
        self.assertEqual(self.post("/v1/jobs/cancel",{"job_id":cancelled}).status_code,200)
        r=self.report()
        self.assertEqual(r["total_brl_cents"],10230)
        self.assertEqual(r["model_cost"]["known_micro_usd"],2000000)
        self.assertEqual(r["model_cost"]["known_brl_cents"],1000)
        self.assertEqual(r["model_cost"]["revenue_less_model_cost_brl_cents"],9230)
        self.assertEqual(r["automation_runs"],2)
        self.assertEqual({l["unit"]:l["used"] for l in r["lines"]},{"agent_jobs":2,"process_runs":1,"automation_records":2})
        api=self.post("/v1/billing/statement",{"period":self.period},ADMIN)
        self.assertEqual(api.status_code,200,api.text)
        self.assertEqual(api.json()["total_brl_cents"],10230)
        self.assertNotIn("model_cost",api.json())
        self.assertEqual(self.post("/v1/billing/statement",{"period":self.period},A).status_code,403)
        b=self.post("/v1/billing/statement",{"period":self.period},BADMIN)
        self.assertEqual(b.json()["tenant"],"demo_b")
        self.assertEqual(b.json()["total_brl_cents"],49000)
        self.assertEqual(self.post("/v1/billing/statement",{"period":self.period,"tenant":"demo_a"},BADMIN).status_code,422)

    def test_snapshot_and_close_not_reprice(self):
        self.open()
        self.data["plans"][0]["monthly_fee_brl_cents"]=50000
        self.data["plans"][0]["automation_records"]["overage_brl_cents"]=999
        self.write()
        self.open()
        self.run_auto(); self.run_auto()
        self.assertEqual(self.report()["total_brl_cents"],10005)
        with self.assertRaises(Exception):
            billing.close_period("demo_a",self.period)
        with patch.object(billing,"month",return_value=billing.next_month(self.period)):
            result=billing.close_period("demo_a",self.period)
            self.assertEqual(result["status"],"closed")
            self.assertEqual(billing.close_period("demo_a",self.period),result)
            next_period=billing.month()
            billing.open_period("demo_a",next_period)
            self.assertEqual(billing.operator_report("demo_a",next_period)["total_brl_cents"],50000)
        self.assertEqual(self.report(),result)
        self.assertEqual(self.run_auto().status_code,409)

    def test_pending_interrupted_and_unknown_not_zero(self):
        self.open()
        id_=self.submit_job()
        self.assertEqual(store.claim(100)["id"],id_)
        r=self.report()
        self.assertFalse(r["model_cost"]["complete"])
        self.assertIsNone(r["model_cost"]["revenue_less_model_cost_brl_cents"])
        with patch.object(billing,"month",return_value=billing.next_month(self.period)):
            with self.assertRaises(Exception):
                billing.close_period("demo_a",self.period)
        self.assertEqual(store.recover(),1)
        r=self.report()
        self.assertEqual(r["model_cost"]["unknown_jobs"],1)
        self.assertEqual(r["model_cost"]["known_jobs"],0)
        self.assertIsNone(r["model_cost"]["revenue_less_model_cost_brl_cents"])
        with patch.object(billing,"month",return_value=billing.next_month(self.period)):
            self.assertEqual(billing.close_period("demo_a",self.period)["status"],"closed")

    def test_worker_waits_for_rollover_and_settles_original_month(self):
        self.open()
        id_=self.submit_job()
        next_period=billing.next_month(self.period)
        next_stamp=next_period+"-01T00:00:00+00:00"
        with patch.object(store,"now",return_value=next_stamp),patch.object(billing,"month",return_value=next_period):
            self.assertIsNone(store.claim(100))
            billing.open_period("demo_a",next_period)
            self.assertEqual(store.claim(100)["id"],id_)
        store.finish(id_,None,Usage(reports=1,incomplete=0,llmops_cost_micro_usd=7),"synthetic")
        self.assertEqual(self.report()["model_cost"]["known_jobs"],0)
        self.assertEqual(billing.operator_report("demo_a",next_period)["model_cost"]["known_micro_usd"],7)

    def test_quota_and_transaction_rollback_do_not_charge(self):
        self.open()
        with store.db() as conn:
            from crewai_starter.saas import limits
            limits.init_meter(conn)
            conn.execute("INSERT INTO saas_automation_daily VALUES(?,?,1,1000)",("demo_a",limits.day()))
        self.assertEqual(self.run_auto().status_code,429)
        self.assertEqual(self.report()["automation_runs"],0)
        # Force failure after inserting the billing meter, in the same queue transaction.
        with self.assertRaises(RuntimeError):
            with store.db() as conn:
                from crewai_starter.governance.policy import read_policy
                policy,_=read_policy()
                billing.reserve(conn,"demo_a",policy.tenants[0].plan,self.period,"process_runs")
                raise RuntimeError("synthetic rollback")
        self.assertEqual(self.report()["lines"][2]["used"],0)

    def test_pricing_validation_and_preflight(self):
        self.data["plans"][0]["monthly_fee_brl_cents"]=1.5
        self.write()
        with self.assertRaises(Exception):
            self.open()
        self.data["plans"][0]["monthly_fee_brl_cents"]=10000
        self.write()
        self.assertEqual(main(["billing-open","--tenant","demo_a","--period",self.period]),0)
        with self.assertRaises(Exception):
            billing.preflight()
        self.open("demo_b")
        billing.preflight()
        self.assertEqual(main(["billing-report","--tenant","demo_a","--period",self.period]),0)
        self.assertEqual(main(["billing-close","--tenant","demo_a","--period",self.period]),2)
