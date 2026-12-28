"""Studio uses real policy/SQLite/API and a mocked existing integration worker."""
import os
import unittest
from unittest.mock import patch
import httpx
import yaml
import test_v41 as fixture
from crewai_starter.integrations import store,adapters
from crewai_starter.integrations.contracts import Destination,Proposal
from crewai_starter.platform import store as jobs

class IntegrationStudioTests(unittest.TestCase):
    def setUp(self):
        fixture.IntegrationTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_INTEGRATION_STUDIO":"on"})
        env.start();self.addCleanup(env.stop)
        # A second tenant requester has no grant for the original tenant's mapping.
        self.data["principals"][-1]["roles"]=["integrator"]
        self.policy.write_text(yaml.safe_dump(self.data))

    def post(self,suffix,body,key=fixture.REQUESTER):
        return self.client.post("/v1/integration-studio/"+suffix,json=body,headers={"X-API-Key":key})

    def create(self):
        r=self.post("mappings",{"event_id":"map-1","mapping":{"title":"Draft email","destination":"gmail","kind":"gmail_draft","fields":{"subject":"titulo","body":"mensagem"}}})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def dry(self,m,inputs=None,event="test-1"):
        body={"mapping_id":m["mapping_id"],"version":m["version"],"event_id":event,"inputs":inputs or {"titulo":"Hi","mensagem":"Review this"}}
        return self.post("dry-run",body)

    def test_native_review_lifecycle_and_exact_dry_run(self):
        m=self.create()
        self.assertEqual(self.create()["mapping_id"],m["mapping_id"])
        with patch("crewai_starter.integrations.store.dispatch",return_value={"external_id":"draft-1"}) as dispatch:
            res=self.dry(m);self.assertEqual(res.status_code,200,res.text)
            d=res.json();self.assertEqual(d["external_calls"],0)
            self.assertEqual(d["payload"]["subject"],"Hi")
            self.assertEqual(self.dry(m).json()["dry_run_id"],d["dry_run_id"])
            self.assertFalse(store.run_once())
            self.assertEqual(self.post("submit",{"dry_run_id":d["dry_run_id"],"inputs":{"titulo":"changed","mensagem":"Review this"}}).status_code,409)
            packet={"dry_run_id":d["dry_run_id"],"inputs":{"titulo":"Hi","mensagem":"Review this"}}
            r=self.post("submit",packet)
            self.assertEqual(r.status_code,202,r.text)
            req=r.json()["request_id"]
            self.assertEqual(r.json()["status"],"pending_review")
            self.assertEqual(self.post("submit",packet).json()["request_id"],req)
            self.assertFalse(store.run_once());dispatch.assert_not_called()
            preview=self.client.post("/v1/integrations/review/preview",json={"request_id":req},headers={"X-API-Key":fixture.REVIEWER})
            self.assertEqual(preview.status_code,200,preview.text)
            self.assertEqual(preview.json()["proposal"]["payload"],d["payload"])
            self.assertNotIn("synthetic-token",preview.text)
            dec=self.client.post("/v1/integrations/review/decision",json={"request_id":req,"review_digest":preview.json()["review_digest"],"decision":"approve"},headers={"X-API-Key":fixture.REVIEWER})
            self.assertEqual(dec.status_code,200,dec.text)
            self.assertTrue(store.run_once());self.assertFalse(store.run_once());dispatch.assert_called_once()
            status=self.client.post("/v1/integrations/requests/status",json={"request_id":req},headers={"X-API-Key":fixture.REQUESTER})
            self.assertEqual(status.json()["result"],{"external_id":"draft-1"})

    def test_versions_scope_and_validation(self):
        m=self.create()
        self.assertEqual(self.post("detail",{"mapping_id":m["mapping_id"]},fixture.OTHER).status_code,404)
        self.assertEqual(self.post("detail",{"mapping_id":m["mapping_id"]},fixture.REVIEWER).status_code,403)
        payload={"mapping_id":m["mapping_id"],"expected_version":1,"event_id":"update-1","mapping":{**m["mapping"],"title":"New title"}}
        r=self.post("update",payload);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()["version"],2)
        self.assertEqual(self.post("update",payload).json()["version"],2)
        self.assertEqual(self.post("update",{**payload,"event_id":"update-2"}).status_code,409)
        self.assertEqual(self.dry(m,{"titulo":"Hi","mensagem":"x","url":"https://evil.example"}).status_code,422)
        self.assertEqual(self.dry(m,{"titulo":"Hi","mensagem":"senha: synthetic-secret-123"}).status_code,403)
        r=self.dry(m);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.post("submit",{"dry_run_id":r.json()["dry_run_id"],"inputs":{"titulo":"Hi","mensagem":"Review this"}},fixture.OTHER).status_code,404)
        self.assertEqual(self.client.post("/v1/integrations/requests",json={"event_id":"studio-pretend","destination":"gmail","payload":{"kind":"gmail_draft","subject":"Hi","body":"Hi"}},headers={"X-API-Key":fixture.REQUESTER}).status_code,422)
        with patch.dict(os.environ,{"STARTER_INTEGRATION_STUDIO":"off"}):
            self.assertEqual(self.post("detail",{"mapping_id":m["mapping_id"]}).status_code,404)

    def test_credential_change_and_expired_dry_run(self):
        m=self.create();d=self.dry(m).json();packet={"dry_run_id":d["dry_run_id"],"inputs":{"titulo":"Hi","mensagem":"Review this"}}
        with patch.dict(os.environ,{"STARTER_INTEGRATION_GMAIL_TOKEN":"rotated-token-1234567890"}):
            self.assertEqual(self.post("submit",packet).status_code,409)
        original=store.config_token
        calls=0
        def during_submit(dest,policy):
            nonlocal calls
            calls+=1
            return original(dest,policy) if calls==1 else "rotated-token-1234567890"
        with patch.object(store,"config_token",side_effect=during_submit):
            self.assertEqual(self.post("submit",packet).status_code,409)
        with jobs.db() as conn:
            conn.execute("UPDATE integration_dry_runs SET expires=0 WHERE id=?",(d["dry_run_id"],))
        self.assertEqual(self.post("submit",packet).status_code,409)
        self.assertFalse(store.run_once())

    def test_slack_webhook_fixed_host_and_no_redirect(self):
        token="T12345678/B12345678/"+"x"*24
        dest=Destination(alias="slack",kind="slack_webhook",credential_env="STARTER_INTEGRATION_SLACK_TOKEN",requesters=("jarvis",),reviewers=("reviewer",),slack_channel_label="Sales")
        proposal=Proposal.model_validate({"event_id":"slack-1","destination":"slack","payload":{"kind":"slack_webhook","body":"Test message"}})
        hits=[]
        def handler(request):
            hits.append(str(request.url))
            self.assertEqual(request.url.host,"hooks.slack.com")
            self.assertNotIn("Authorization",request.headers)
            self.assertIn(b"Test message",request.content)
            return httpx.Response(200,text="ok")
        self.assertEqual(adapters.dispatch(dest,proposal,token,transport=httpx.MockTransport(handler)),{"delivered":True})
        self.assertEqual(len(hits),1)
        with self.assertRaises(ValueError):
            adapters.dispatch(dest,proposal,"https://evil.example",transport=httpx.MockTransport(handler))
        with self.assertRaises(adapters.UncertainDelivery):
            adapters.dispatch(dest,proposal,token,transport=httpx.MockTransport(lambda r:httpx.Response(307,headers={"Location":"https://evil.example"})))
        self.assertNotIn("credential_env",dest.preview())

if __name__=="__main__":
    unittest.main()
