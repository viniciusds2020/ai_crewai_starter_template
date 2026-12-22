"""Marketplace release lifecycle and scoped native workflow installation, no network."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.marketplace import service as market
from crewai_starter.marketplace.contracts import Package
from crewai_starter.platform import store as jobs
from crewai_starter.billing import service as billing
from crewai_starter.processes import worker
from crewai_starter.ops import main
from crewai_starter.governance.policy import GovernanceError

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
ADMIN="c"*40
BATCH={"batch":{"workflow":"document_intake","records":[{"record_id":"tenant-specific","category":"legal","metadata_complete":True}]}}

def sample(name="administrativo"):
    return json.loads((ROOT/"examples/marketplace"/(name+".json")).read_text())

def bindings(agent=False):
    result=[{"kind":"automation","step_id":"intake","automation":BATCH}]
    if agent:
        result.append({"kind":"agent","step_id":"agent","topic":"Prepare a sourced internal briefing"})
    return result


class MarketplaceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.policy=self.root/"policy.yaml"
        self.policy.write_bytes((ROOT/"examples/saas/policy.yaml").read_bytes())
        self.package=self.root/"package.json"
        env=patch.dict(os.environ,{"STARTER_PORTAL":"on","STARTER_MARKETPLACE":"on","STARTER_WORKFLOW_BUILDER":"on",
          "STARTER_BILLING":"off","STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off",
          "STARTER_INTEGRATIONS":"off","STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":A,"STARTER_PRINCIPAL_DEMO_B":B,"STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,"STARTER_PRINCIPAL_DEMO_B_ADMIN":"d"*40,
          "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"synthetic"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))

    def publish(self,package=None):
        self.package.write_text(json.dumps(package or sample()))
        return market.publish_file(self.package)

    def get(self,suffix="catalog",key=A):
        return self.client.get("/v1/marketplace/"+suffix,headers={"X-API-Key":key})

    def post(self,suffix,body,key=A):
        return self.client.post("/v1/marketplace/"+suffix,json=body,headers={"X-API-Key":key})

    def req(self,slug="administrativo",version=1,event="install-1",agent=False):
        return {"slug":slug,"version":version,"event_id":event,"bindings":bindings(agent)}

    def test_curated_packages_validate_no_private_payload(self):
        paths=list((ROOT/"examples/marketplace").glob("*.json"))
        self.assertEqual(len(paths),11)
        for p in paths:
            pkg=Package.model_validate_json(p.read_text())
            for step in pkg.model_dump()["steps"]:
                self.assertNotIn("automation",step)
                self.assertNotIn("job",step)
                self.assertNotIn("topic",step)
        self.assertEqual(self.get().json(),{"solutions":[]})
        asset=self.client.get("/portal/marketplace.js")
        self.assertEqual(asset.status_code,200)
        self.assertIn("script-src 'self'",asset.headers["Content-Security-Policy"])
        self.assertNotIn("innerHTML",asset.text)

    def test_operator_publish_immutable_and_retire(self):
        r=self.publish()
        self.assertEqual(r,self.publish())
        d=sample();d["summary"]="Different package"
        with self.assertRaises(GovernanceError):
            self.publish(d)
        d["version"]=3
        with self.assertRaises(GovernanceError):
            self.publish(d)
        d["version"]=2
        self.assertEqual(self.publish(d)["version"],2)
        self.assertEqual(len(self.get().json()["solutions"]),2)
        self.assertEqual(main(["marketplace-retire","--slug","administrativo","--version","1"]),0)
        self.assertEqual(self.post("detail",{"slug":"administrativo","version":1}).status_code,404)
        self.assertEqual(len(self.get().json()["solutions"]),1)
        with self.assertRaises(GovernanceError):
            self.publish()
        self.assertEqual(self.client.post("/v1/marketplace/publish",json=sample(),headers={"X-API-Key":A}).status_code,404)

    def test_invalid_blueprints_and_explicit_audience(self):
        for change in ("data","cycle","unknown_tenant","ambiguous","unknown_type"):
            d=sample()
            if change=="data":d["steps"][0]["automation"]=BATCH
            elif change=="cycle":d["steps"][1]["if_true"]="intake"
            elif change=="unknown_tenant":d["audience"]={"all_tenants":False,"tenants":["unknown"]}
            elif change=="ambiguous":d["audience"]={"all_tenants":True,"tenants":["demo_a"]}
            else:d["steps"][0]["kind"]="shell"
            with self.subTest(change=change), self.assertRaises(GovernanceError):
                self.publish(d)
        d=sample();d["audience"]={"all_tenants":False,"tenants":["demo_a"],"plans":["starter"]}
        self.publish(d)
        self.assertEqual(len(self.get().json()["solutions"]),1)
        self.assertEqual(self.get(key=B).json(),{"solutions":[]})
        self.assertEqual(self.post("detail",{"slug":"administrativo","version":1},B).status_code,404)
        self.assertEqual(self.post("install",self.req(),B).status_code,404)
        self.assertNotIn("audience",self.get().text)
        self.assertEqual(self.get(key=ADMIN).status_code,403)

    def test_agent_permissions_binding_validation_and_screening(self):
        self.publish(sample("triagem-juridica"))
        self.assertFalse(self.get(key=B).json()["solutions"][0]["installable"])
        r=self.req(slug="triagem-juridica",agent=True)
        self.assertEqual(self.post("install",r,B).status_code,403)
        wrong={**r,"bindings":[bindings()[0]]}
        self.assertEqual(self.post("install",wrong).status_code,422)
        duplicate={**r,"bindings":r["bindings"]+[r["bindings"][0]]}
        self.assertEqual(self.post("install",duplicate).status_code,422)
        r=self.req(slug="triagem-juridica",agent=True)
        r["bindings"][0]["automation"]={"batch":{"workflow":"lead_triage","records":[{"record_id":"x","consent_to_contact":False,"qualified":False}]}}
        self.assertEqual(self.post("install",r).status_code,422)
        r=self.req(slug="triagem-juridica",agent=True)
        r["bindings"][1]["topic"]="password: synthetic-secret123"
        self.assertEqual(self.post("install",r).status_code,403)
        r=self.req(slug="triagem-juridica",agent=True)
        r["bindings"][1]["topic"]="Review tenant source evidence"
        response=self.post("install",r)
        self.assertEqual(response.status_code,201,response.text)
        workflow=response.json()["workflow"]
        self.assertEqual(workflow["draft"]["steps"][2]["job"]["template"],"legal_research")
        # Canonical binding order makes retries idempotent.
        r["bindings"].reverse()
        self.assertEqual(self.post("install",r).json()["workflow"]["workflow_id"],workflow["workflow_id"])

    def test_install_is_private_and_idempotent_even_after_retire(self):
        self.publish()
        response=self.post("install",self.req())
        self.assertEqual(response.status_code,201,response.text)
        r=response.json();id_=r["workflow"]["workflow_id"]
        self.assertEqual(self.post("install",self.req()).json()["workflow"]["workflow_id"],id_)
        self.assertNotIn("tenant-specific",self.get().text)
        self.assertNotIn("tenant-specific",self.get("installations").text)
        self.assertEqual(self.get("installations",B).json(),{"installations":[]})
        self.assertEqual(self.client.post("/v1/workflows/detail",json={"workflow_id":id_},headers={"X-API-Key":B}).status_code,404)
        self.assertEqual(self.post("install",self.req(),B).status_code,201)
        self.assertNotEqual(self.get("installations",B).json()["installations"][0]["workflow_id"],id_)
        market.retire("administrativo",1)
        self.assertEqual(self.post("install",self.req()).json()["workflow"]["workflow_id"],id_)
        self.assertEqual(self.post("install",self.req(event="new")).status_code,404)
        self.assertEqual(self.post("install",{**self.req(),"version":2}).status_code,409)

    def test_install_has_no_execution_or_bill_native_run_does(self):
        price=self.root/"pricing.json"
        price.write_bytes((ROOT/"examples/billing/pricing.json").read_bytes())
        with patch.dict(os.environ,{"STARTER_BILLING":"on","STARTER_BILLING_PRICING":str(price)}):
            period=billing.month()
            billing.open_period("demo_a",period)
            self.publish()
            r=self.post("install",self.req())
            self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(billing.operator_report("demo_a",period)["lines"][2]["used"],0)
            id_=r.json()["workflow"]["workflow_id"]
            with jobs.db() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
                self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='processes'").fetchone())
            run={"workflow_id":id_,"version":1,"event_id":"execute"}
            output=self.client.post("/v1/workflows/run",json=run,headers={"X-API-Key":A})
            self.assertEqual(output.status_code,202,output.text)
            for _ in range(3):self.assertTrue(worker.run_once())
            state=self.client.post("/v1/processes/status",json={"process_id":output.json()["process_id"]},headers={"X-API-Key":A})
            self.assertEqual(state.json()["status"],"completed")
            meters={l["unit"]:l["used"] for l in billing.operator_report("demo_a",period)["lines"]}
            self.assertEqual(meters,{"agent_jobs":0,"automation_records":1,"process_runs":1})

    def test_off_capacity_and_revision(self):
        with patch.dict(os.environ,{"STARTER_MARKETPLACE":"off"}):
            self.assertEqual(self.get().status_code,404)
        with patch.dict(os.environ,{"STARTER_WORKFLOW_BUILDER":"off"}):
            self.assertEqual(self.get().status_code,503)
        self.publish()
        market.preflight()
        with patch.object(market,"MAX_INSTALLS",0):
            self.assertEqual(self.post("install",self.req()).status_code,429)
        self.assertEqual(self.get("installations").json(),{"installations":[]})
        r=self.post("install",self.req())
        self.assertEqual(r.status_code,201,r.text)
        self.policy.write_text(self.policy.read_text()+"\n# policy changed\n")
        self.assertEqual(self.get("installations").json(),{"installations":[]})
        self.assertEqual(len(self.get().json()["solutions"]),1)
