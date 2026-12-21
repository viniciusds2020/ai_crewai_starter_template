"""Opt-in portal, no browser credentials persisted, authorization remains server-side."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import yaml
from crewai_starter.api import create_app

ROOT=Path(__file__).resolve().parents[1]
A="a"*40
B="b"*40
ADMIN="c"*40
REVIEWER="d"*40

class PortalTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        config=yaml.safe_load((ROOT/"examples/saas/policy.yaml").read_text())
        config["tenants"][0]["integrations"]=[{"alias":"gmail","kind":"gmail_draft",
            "recipient":"example@example.com","credential_env":"STARTER_INTEGRATION_GMAIL_TOKEN",
            "requesters":["service"],"reviewers":["reviewer"]}]
        config["principals"][0]["roles"]=["writer","integrator"]
        config["principals"].append({"id":"reviewer","tenant":"demo_a","key_env":"STARTER_PRINCIPAL_REVIEWER",
            "roles":["integration_reviewer"]})
        self.policy=root/"policy.yaml"
        self.policy.write_text(yaml.safe_dump(config))
        env=patch.dict(os.environ,{"STARTER_PORTAL":"on","STARTER_GOVERNANCE_MODE":"enforced",
          "STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off","STARTER_INTEGRATIONS":"on",
          "STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":A,"STARTER_PRINCIPAL_DEMO_B":B,"STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,
          "STARTER_PRINCIPAL_DEMO_B_ADMIN":"e"*40,"STARTER_PRINCIPAL_REVIEWER":REVIEWER,
          "STARTER_INTEGRATION_GMAIL_TOKEN":"synthetic-token-not-a-real-secret"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))

    def get(self,path,key=A):
        return self.client.get(path,headers={"X-API-Key":key})

    def test_assets_are_public_but_no_data_or_secrets(self):
        for name in ("","/portal.css","/portal.js"):
            r=self.client.get("/portal"+name)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            self.assertEqual(r.headers["X-Frame-Options"],"DENY")
            self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
            self.assertNotIn("unsafe-inline",r.headers["Content-Security-Policy"])
            self.assertNotIn(A,r.text)
            self.assertNotIn("synthetic-token-not-a-real-secret",r.text)
        self.assertEqual(self.client.get("/portal/__init__.py").status_code,404)
        js=self.client.get("/portal/portal.js").text
        for needle in ("localStorage","sessionStorage","innerHTML","document.cookie","eval("):
            self.assertNotIn(needle,js)

    def test_disabled_or_local_portal_fails_closed(self):
        with patch.dict(os.environ,{"STARTER_PORTAL":"off"}):
            self.assertEqual(self.client.get("/portal").status_code,404)
            self.assertEqual(self.get("/v1/portal/session").status_code,404)
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"off"}):
            self.assertEqual(self.client.get("/portal").status_code,503)
            self.assertEqual(self.get("/v1/portal/session").status_code,503)
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local"}):
            self.assertEqual(self.client.get("/portal").status_code,503)

    def test_identity_and_capabilities_are_authoritative(self):
        self.assertEqual(self.client.get("/v1/portal/session").status_code,401)
        self.assertEqual(self.get("/v1/portal/session","x"*40).status_code,401)
        a=self.get("/v1/portal/session"); self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(a.headers["Cache-Control"],"no-store")
        self.assertEqual(a.json()["identity"]["tenant"],"demo_a")
        self.assertIn("automation",a.json()["identity"]["capabilities"])
        self.assertNotIn("saas_usage",a.json()["identity"]["capabilities"])
        self.assertEqual(self.get("/v1/saas/usage").status_code,403)
        admin=self.get("/v1/portal/session",ADMIN).json()["identity"]
        self.assertIn("saas_usage",admin["capabilities"])
        self.assertEqual(self.get("/v1/portal/session",B).json()["identity"]["tenant"],"demo_b")
        self.assertEqual(self.get("/v1/workforce/catalog",ADMIN).status_code,403)
        config=yaml.safe_load(self.policy.read_text())
        config["tenants"][0]["plan"]["active"]=False
        self.policy.write_text(yaml.safe_dump(config))
        # Even if identity remains available for diagnostics, operations stay forbidden.
        self.assertNotEqual(self.get("/v1/workforce/catalog").status_code,200)

    def test_request_list_owner_reviewer_and_policy_revision(self):
        proposal={"destination":"gmail","event_id":"event-1","payload":{"kind":"gmail_draft","subject":"Synthetic","body":"Synthetic"}}
        r=self.client.post("/v1/integrations/requests",json=proposal,headers={"X-API-Key":A})
        self.assertEqual(r.status_code,202,r.text)
        id_=r.json()["request_id"]
        r=self.get("/v1/integrations/requests")
        self.assertEqual([x["request_id"] for x in r.json()["requests"]],[id_])
        self.assertEqual(self.get("/v1/integrations/requests",REVIEWER).status_code,403)
        self.assertEqual(self.get("/v1/integrations/requests",B).status_code,403)
        self.assertEqual(self.get("/v1/integrations/review/pending",REVIEWER).json()["requests"][0]["request_id"],id_)
        self.assertNotIn("Synthetic",r.text)
        config=yaml.safe_load(self.policy.read_text())
        config["tenants"][0]["integrations"][0]["recipient"]="changed@example.com"
        self.policy.write_text(yaml.safe_dump(config))
        self.assertEqual(self.get("/v1/integrations/requests").json(),{"requests":[]})
