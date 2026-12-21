"""OIDC trust boundary; synthetic RSA keys and token exchange, no network."""
import base64
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.iam import service as iam
from crewai_starter.ops import main

ROOT=Path(__file__).resolve().parents[1]
ORIGIN="https://portal.example.test"
ISSUER="https://id.example.test"
HEADER={"X-Portal-Session":"1","Origin":ORIGIN}
ADMIN="c"*40
BETA="d"*40

def b64int(value):
    return base64.urlsafe_b64encode(value.to_bytes((value.bit_length()+7)//8,"big")).decode().rstrip("=")


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.badkey=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        public=cls.key.public_key().public_numbers()
        cls.jwk={"kty":"RSA","kid":"synthetic","n":b64int(public.n),"e":b64int(public.e)}

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.config=self.root/"oidc.json"
        self.policy=self.root/"policy.yaml"
        self.policy.write_bytes((ROOT/"examples/saas/policy.yaml").read_bytes())
        self.data={"issuer":ISSUER,"authorization_endpoint":ISSUER+"/authorize","token_endpoint":ISSUER+"/token",
            "client_id":"synthetic-portal","origin":ORIGIN,"keys":[self.jwk],"bindings":[
                {"subject":"subject-alpha","tenant":"demo_a","principal":"service"},
                {"subject":"subject-admin","tenant":"demo_a","principal":"billing_reader"},
                {"subject":"subject-beta","tenant":"demo_b","principal":"service"}]}
        self.write()
        env=patch.dict(os.environ,{"STARTER_PORTAL":"on","STARTER_IDENTITY":"on",
          "STARTER_IDENTITY_CONFIG":str(self.config),"STARTER_IDENTITY_DB":str(self.root/"identity.sqlite3"),
          "STARTER_OIDC_CLIENT_SECRET":"synthetic-client-secret","STARTER_GOVERNANCE_MODE":"enforced",
          "STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off","STARTER_INTEGRATIONS":"off",
          "STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
          "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),"STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"),
          "STARTER_PRINCIPAL_DEMO_A":"a"*40,"STARTER_PRINCIPAL_DEMO_B":"b"*40,
          "STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,"STARTER_PRINCIPAL_DEMO_B_ADMIN":BETA})
        env.start();self.addCleanup(env.stop)
        self.app=create_app("unused"*8)
        self.client=self.new_client()

    def new_client(self):
        return TestClient(self.app,base_url=ORIGIN,follow_redirects=False)

    def write(self):
        self.config.write_text(json.dumps(self.data))

    def start(self,client=None):
        client=client or self.client
        response=client.post("/v1/identity/start",headers=HEADER)
        self.assertEqual(response.status_code,200,response.text)
        q={k:v[0] for k,v in parse_qs(urlsplit(response.json()["authorization_url"]).query).items()}
        self.assertEqual(q["code_challenge_method"],"S256")
        self.assertEqual(q["scope"],"openid")
        self.assertEqual(q["redirect_uri"],ORIGIN+"/v1/identity/callback")
        self.assertIn("HttpOnly",response.headers["set-cookie"])
        self.assertIn("Secure",response.headers["set-cookie"])
        return q

    def signed(self,q,sub="subject-alpha",key=None,**overrides):
        now=int(time.time())
        payload={"iss":ISSUER,"aud":"synthetic-portal","sub":sub,"iat":now,"exp":now+600,"nonce":q["nonce"],**overrides}
        return jwt.encode(payload,key or self.key,algorithm="RS256",headers={"kid":"synthetic"})

    def callback(self,q,token,client=None):
        client=client or self.client
        with patch.object(iam,"exchange",return_value=token) as exchange:
            r=client.get("/v1/identity/callback",params={"state":q["state"],"code":"synthetic-code"})
            if exchange.called:
                import hashlib
                challenge=base64.urlsafe_b64encode(hashlib.sha256(exchange.call_args.args[2].encode()).digest()).decode().rstrip("=")
                self.assertEqual(challenge,q["code_challenge"])
        return r

    def login(self,client=None,sub="subject-alpha"):
        q=self.start(client)
        r=self.callback(q,self.signed(q,sub),client)
        self.assertEqual(r.status_code,303)
        self.assertEqual(r.headers["location"],"/portal")
        self.assertNotIn("synthetic-client-secret",r.text)
        self.assertIn(iam.SESSION,r.headers["set-cookie"])
        return r

    def identity(self,client=None):
        return (client or self.client).get("/v1/portal/session",headers=HEADER)

    def test_login_exact_subject_and_api_key_compatibility(self):
        self.assertEqual(self.client.get("/v1/identity/options").json(),{"sso":True})
        self.assertEqual(self.identity().status_code,401)
        self.login()
        r=self.identity()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["identity"]["tenant"],"demo_a")
        self.assertEqual(r.json()["identity"]["principal"],"service")
        self.assertEqual(self.client.get("/v1/portal/session").status_code,401)
        self.assertEqual(self.client.get("/v1/saas/usage",headers=HEADER).status_code,403)
        self.assertEqual(self.client.get("/v1/saas/usage",headers={"X-API-Key":ADMIN}).status_code,200)
        payload={"batch":{"workflow":"document_intake","records":[{"record_id":"demo","category":"legal","metadata_complete":True}]}}
        self.assertEqual(self.client.post("/v1/automations/run",headers={"X-Portal-Session":"1"},json=payload).status_code,403)
        self.assertEqual(self.client.post("/v1/automations/run",headers=HEADER,json=payload).json()["ready"],1)
        token=self.client.cookies.get(iam.SESSION)
        with sqlite3.connect(self.root/"identity.sqlite3") as db:
            self.assertEqual(db.execute("SELECT token FROM browser_sessions").fetchone()[0],iam.digest(token))
            self.assertEqual(db.execute("SELECT count(*) FROM login_attempts").fetchone()[0],0)
        self.assertNotIn(token,(self.root/"identity.sqlite3").read_bytes().decode(errors="ignore"))

    def test_csrf_and_logout_revokes_server_side(self):
        self.assertEqual(self.client.post("/v1/identity/start").status_code,403)
        self.assertEqual(self.client.post("/v1/identity/start",headers={**HEADER,"Origin":"https://evil.test"}).status_code,403)
        self.login()
        self.assertEqual(self.client.post("/v1/identity/logout",headers={"X-Portal-Session":"1"}).status_code,403)
        self.assertEqual(self.client.get("/v1/portal/session",headers={**HEADER,"Sec-Fetch-Site":"cross-site"}).status_code,403)
        token=self.client.cookies.get(iam.SESSION)
        self.assertEqual(self.client.post("/v1/identity/logout",headers=HEADER).status_code,200)
        other=self.new_client()
        other.cookies.set(iam.SESSION,token)
        self.assertEqual(self.identity(other).status_code,401)

    def test_state_binding_replay_and_signature_claims(self):
        q=self.start()
        other=self.new_client()
        self.assertEqual(self.callback(q,self.signed(q),other).headers["location"],"/portal?auth=failed")
        self.assertEqual(self.callback(q,self.signed(q)).headers["location"],"/portal")
        self.assertEqual(self.callback(q,self.signed(q)).headers["location"],"/portal?auth=failed")
        for overrides in [{"nonce":"wrong"},{"aud":"other"},{"iss":"https://evil.test"},{"sub":"unmapped"},{"exp":int(time.time())-1},{"azp":"other"}]:
            with self.subTest(overrides=overrides):
                q=self.start()
                self.assertEqual(self.callback(q,self.signed(q,**overrides)).headers["location"],"/portal?auth=failed")
        q=self.start()
        self.assertEqual(self.callback(q,self.signed(q,key=self.badkey)).headers["location"],"/portal?auth=failed")

    def test_tenant_admin_only_own_members_and_revocation(self):
        writer=self.new_client(); beta=self.new_client()
        self.login(writer); self.login(beta,"subject-beta"); self.login(sub="subject-admin")
        self.assertEqual(writer.get("/v1/identity/members",headers=HEADER).status_code,403)
        r=self.client.get("/v1/identity/members",headers=HEADER)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["tenant"],"demo_a")
        self.assertEqual({x["principal"] for x in r.json()["members"]},{"service","billing_reader"})
        self.assertNotIn("subject-alpha",r.text)
        self.assertEqual(self.client.post("/v1/identity/revoke",headers=HEADER,json={"principal":"service","tenant":"demo_b"}).status_code,422)
        self.assertEqual(self.client.post("/v1/identity/revoke",headers=HEADER,json={"principal":"service"}).json(),{"revoked":1})
        self.assertEqual(self.identity(writer).status_code,401)
        self.assertEqual(self.identity(beta).json()["identity"]["tenant"],"demo_b")

    def test_policy_and_mapping_changes_expiry_and_disable(self):
        self.login()
        self.data["session_seconds"]=300
        self.write()
        self.assertEqual(self.identity().status_code,401)
        self.login()
        with sqlite3.connect(self.root/"identity.sqlite3") as db:
            db.execute("UPDATE browser_sessions SET expires=0")
        self.assertEqual(self.identity().status_code,401)
        self.login()
        self.policy.write_text(self.policy.read_text()+"\n# revision change\n")
        self.assertEqual(self.identity().status_code,401)
        with patch.dict(os.environ,{"STARTER_IDENTITY":"off"}):
            self.assertEqual(self.client.get("/v1/identity/options").json(),{"sso":False})
            self.assertEqual(self.client.post("/v1/identity/start",headers=HEADER).status_code,404)
            self.assertEqual(self.identity().status_code,404)

    def test_configuration_validation_and_purge(self):
        self.login()
        self.assertEqual(main(["identity-validate"]),0)
        self.assertEqual(main(["identity-purge","--offline-confirmed"]),0)
        self.assertEqual(self.identity().status_code,401)
        self.data["bindings"].append({"subject":"second","tenant":"demo_a","principal":"service"})
        self.write()
        self.assertEqual(self.client.get("/v1/identity/options").status_code,503)
        self.assertEqual(main(["identity-validate"]),2)

    def test_offline_onboarding_preserves_policy_and_rejects_duplicates(self):
        self.config.chmod(0o600)
        before=self.policy.read_bytes()
        args=["identity-onboard","--offline-confirmed","--tenant","demo_b","--principal","billing_reader","--subject","beta-admin"]
        self.assertEqual(main(args),0)
        self.assertEqual(self.policy.read_bytes(),before)
        self.assertEqual(main(args),2)
        self.login(sub="beta-admin")
        self.assertEqual(self.identity().json()["identity"]["tenant"],"demo_b")
        self.assertIn("identity_admin",self.identity().json()["identity"]["capabilities"])
