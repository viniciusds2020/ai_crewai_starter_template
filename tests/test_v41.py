"""Enterprise integration boundaries; no live vendor requests."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import anyio
import httpx
import yaml
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.integrations import store, adapters
from crewai_starter.integrations.contracts import Proposal, Destination
from crewai_starter.governance.policy import read_policy
from crewai_starter.mcp_server import call_tool, list_tools

ROOT = Path(__file__).resolve().parents[1] / "examples" / "integrations"
REQUESTER = "a" * 40
REVIEWER = "b" * 40
OTHER = "c" * 40


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.policy = self.root / "policy.yaml"
        self.data = yaml.safe_load((ROOT / "policy.yaml").read_text())
        self.data["tenants"].append({"id":"other","allow_model_processing":False})
        self.data["principals"].append({"id":"other","tenant":"other","key_env":"STARTER_PRINCIPAL_OTHER","roles":["integration_reviewer"]})
        self.policy.write_text(yaml.safe_dump(self.data))
        env = {"STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"off",
               "STARTER_PRODUCTION_MODE":"off","STARTER_INTEGRATIONS":"on",
               "STARTER_GOVERNANCE_POLICY":str(self.policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
               "STARTER_JOBS_DB":str(self.root/"jobs.sqlite3"),
               "STARTER_PRINCIPAL_JARVIS":REQUESTER,"STARTER_PRINCIPAL_REVIEWER":REVIEWER,
               "STARTER_PRINCIPAL_OTHER":OTHER,"STARTER_GOVERNANCE_MCP_KEY":REQUESTER}
        for i, d in enumerate(self.data["tenants"][0]["integrations"]):
            env[d["credential_env"]] = "synthetic-token-" + str(i) * 30
        self.env=patch.dict(os.environ,env); self.env.start(); self.addCleanup(self.env.stop)
        self.client=TestClient(create_app("unused"*8))
        self.example=json.loads((ROOT/"proposal.json").read_text())

    def post(self, suffix, body, key=REQUESTER):
        return self.client.post("/v1/integrations/"+suffix, json=body, headers={"X-API-Key":key})

    def propose(self, body=None):
        r=self.post("requests",body or self.example)
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["request_id"]

    def preview(self,id_,key=REVIEWER):
        return self.post("review/preview",{"request_id":id_},key)

    def decision(self,id_,decision="approve"):
        r=self.preview(id_); self.assertEqual(r.status_code,200,r.text)
        return self.post("review/decision",{"request_id":id_,"review_digest":r.json()["review_digest"],"decision":decision}, REVIEWER)

    def status(self,id_):
        return self.post("requests/status",{"request_id":id_}).json()

    def test_pending_approval_separate_roles_exact_once(self):
        with patch("crewai_starter.integrations.store.dispatch",return_value={"external_id":"draft-1"}) as send:
            id_=self.propose()
            self.assertEqual(self.propose(),id_)
            self.assertFalse(store.run_once())
            send.assert_not_called()
            self.assertEqual(self.preview(id_,REQUESTER).status_code,403)
            self.assertEqual(self.preview(id_,OTHER).status_code,404)
            pending=self.client.get("/v1/integrations/review/pending",headers={"X-API-Key":REVIEWER})
            self.assertEqual(pending.json()["requests"][0]["request_id"],id_)
            self.assertEqual(self.client.get("/v1/integrations/review/pending",headers={"X-API-Key":OTHER}).json(),{"requests":[]})
            self.assertEqual(self.preview(id_).json()["target"]["recipient"],"customer@example.com")
            self.assertNotIn("credential_env",self.preview(id_).text)
            self.assertNotIn("synthetic-token",self.preview(id_).text)
            self.assertEqual(self.decision(id_).json()["status"],"approved")
            self.assertEqual(self.decision(id_).status_code,409)
            send.assert_not_called()
            self.assertTrue(store.run_once())
            self.assertFalse(store.run_once())
            send.assert_called_once()
            self.assertEqual(self.status(id_)["status"],"completed")
            self.assertEqual(self.status(id_)["result"],{"external_id":"draft-1"})

    def test_rejected_stale_and_unknown_never_retried(self):
        with patch("crewai_starter.integrations.store.dispatch",side_effect=RuntimeError("SECRET")) as send:
            first=self.propose()
            self.assertEqual(self.decision(first,"reject").json()["status"],"rejected")
            self.assertFalse(store.run_once())
            other=self.propose({**self.example,"event_id":"event-2"})
            self.decision(other)
            self.assertTrue(store.run_once())
            self.assertEqual(self.status(other)["status"],"unknown")
            self.assertNotIn("SECRET",str(self.status(other)))
            self.assertFalse(store.run_once())
            send.assert_called_once()
            third=self.propose({**self.example,"event_id":"event-3"})
            self.decision(third)
            self.assertEqual(store.claim(),third)
            store.recover()
            self.assertEqual(self.status(third)["error_code"],"interrupted")
            self.assertFalse(store.run_once())
            send.assert_called_once()

    def test_policy_rotation_token_rotation_and_strict_payload(self):
        id_=self.propose()
        changed=self.example | {"payload":self.example["payload"] | {"body":"changed"}}
        self.assertEqual(self.post("requests",changed).status_code,409)
        self.assertEqual(self.post("requests",self.example | {"url":"https://evil.example"}).status_code,422)
        self.assertEqual(self.post("requests",self.example | {"payload":self.example["payload"] | {"recipient":"evil@example.com"}}).status_code,422)
        self.assertEqual(self.decision(id_).status_code,200)
        with patch.dict(os.environ,{"STARTER_INTEGRATION_GMAIL_TOKEN":"rotated-token-1234567890"}), patch("crewai_starter.integrations.store.dispatch") as send:
            self.assertTrue(store.run_once())
            send.assert_not_called()
            self.assertEqual(self.status(id_)["status"],"failed")
        id2=self.propose(self.example | {"event_id":"new"})
        self.decision(id2)
        self.policy.write_text(self.policy.read_text()+"\n# changed\n")
        with patch("crewai_starter.integrations.store.dispatch") as send:
            self.assertTrue(store.run_once())
            send.assert_not_called()
        self.assertEqual(self.post("requests/status",{"request_id":id2}).status_code,404)

    def test_mcp_proposals_only(self):
        async def run():
            names={t.name for t in await list_tools()}
            self.assertIn("propose_integration",names)
            self.assertFalse(any("integration" in n and ("approve" in n or "decision" in n) for n in names))
            result=await call_tool("propose_integration",self.example)
            self.assertEqual(result["status"],"pending_review")
        anyio.run(run)

    def test_disabled_local_and_duplicate_credentials(self):
        with patch.dict(os.environ,{"STARTER_INTEGRATIONS":"off"}):
            self.assertEqual(self.post("requests",self.example).status_code,503)
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"local"}):
            client=TestClient(create_app(REQUESTER))
            self.assertEqual(client.post("/v1/integrations/requests",json=self.example,headers={"X-API-Key":REQUESTER}).status_code,503)
        with patch.dict(os.environ,{"STARTER_INTEGRATION_OUTLOOK_TOKEN":os.getenv("STARTER_INTEGRATION_GMAIL_TOKEN")}):
            self.assertEqual(self.post("requests",self.example).status_code,503)

    def test_vendor_contracts_no_redirect_and_bounded_result(self):
        d=read_policy()[0].tenants[0].integrations
        cases=[
            ("gmail",{"kind":"gmail_draft","subject":"Hi","body":"Text"},"https://gmail.googleapis.com/gmail/v1/users/me/drafts"),
            ("outlook",{"kind":"outlook_draft","subject":"Hi","body":"Text"},"https://graph.microsoft.com/v1.0/me/messages"),
            ("teams",{"kind":"teams_message","body":"Text"},"https://graph.microsoft.com/v1.0/teams/"),
            ("crm",{"kind":"hubspot_task","subject":"Hi","body":"Text","due_at":"2027-01-01T12:00:00Z"},"https://api.hubapi.com/crm/v3/objects/tasks"),
            ("erp",{"kind":"odoo_order_count","state":"sale"},"https://example-company.odoo.com/json/2/sale.order/search_count"),
        ]
        for alias,payload,url in cases:
            dest=next(x for x in d if x.alias==alias)
            proposal=Proposal.model_validate({"event_id":"test","destination":alias,"payload":payload})
            def handler(request):
                self.assertEqual(request.method,"POST")
                self.assertTrue(str(request.url).startswith(url),str(request.url))
                self.assertEqual(request.headers["Authorization"],"Bearer synthetic-token")
                data=json.loads(request.content)
                if alias=="gmail":
                    raw=base64.urlsafe_b64decode(data["message"]["raw"]).decode()
                    self.assertIn("To: customer@example.com",raw)
                elif alias=="outlook":
                    self.assertEqual(data["toRecipients"][0]["emailAddress"]["address"],"customer@example.com")
                elif alias=="crm":
                    self.assertEqual(data["properties"]["hubspot_owner_id"],"123456")
                elif alias=="erp":
                    self.assertEqual(data["domain"],[["state","=","sale"]])
                    self.assertEqual(request.headers["X-Odoo-Database"],"example-company")
                return httpx.Response(200,json=12 if alias=="erp" else {"id":"safe-id","body":"discard"})
            self.assertEqual(adapters.dispatch(dest,proposal,"synthetic-token",transport=httpx.MockTransport(handler)),
                             {"count":12} if alias=="erp" else {"external_id":"safe-id"})
        dest=d[0]; proposal=Proposal.model_validate(self.example)
        hits=[]
        def redirect(request):
            hits.append(request.url)
            return httpx.Response(307,headers={"Location":"https://evil.example"})
        with self.assertRaises(adapters.UncertainDelivery):
            adapters.dispatch(dest,proposal,"synthetic-token",transport=httpx.MockTransport(redirect))
        self.assertEqual(len(hits),1)
        with self.assertRaises(adapters.UncertainDelivery):
            adapters.dispatch(dest,proposal,"synthetic-token",transport=httpx.MockTransport(lambda _:httpx.Response(200,content=b"x"*70000)))

    def test_restored_state_quarantine(self):
        from crewai_starter import ops
        one=self.propose()
        two=self.propose(self.example | {"event_id":"second"})
        self.decision(two)
        self.assertEqual(ops.main(["integration-quarantine","--offline-confirmed"]),0)
        self.assertEqual(self.status(one)["error_code"],"restored_state")
        self.assertEqual(self.status(two)["error_code"],"restored_state")
        with patch("crewai_starter.integrations.store.dispatch") as send:
            self.assertFalse(store.run_once())
            send.assert_not_called()

    def test_real_process_worker_and_saas_plan(self):
        from crewai_starter.processes import worker
        plan={"code":"trial","jobs_per_day":2,"max_active_jobs":2,
              "max_active_processes":1,"max_active_schedules":1,
              "trigger_runs_per_day":1,"automation_records_per_day":2,
              "observed_tokens_per_job":40}
        for t in self.data["tenants"]:
            t["plan"]=dict(plan)
        self.policy.write_text(yaml.safe_dump(self.data))
        with patch.dict(os.environ,{"STARTER_SAAS_MODE":"on"}):
            id_=self.propose()
            self.decision(id_)
            with patch("crewai_starter.integrations.store.dispatch",return_value={"external_id":"draft-id"}) as send:
                self.assertEqual(worker.main(["--once"]),0)
                send.assert_called_once()
            self.assertEqual(self.status(id_)["status"],"completed")
            self.data["tenants"][0]["plan"]["active"]=False
            self.policy.write_text(yaml.safe_dump(self.data))
            self.assertEqual(self.post("requests",self.example | {"event_id":"blocked"}).status_code,403)

    def test_daily_limit_and_review_digest(self):
        id_=self.propose()
        r=self.post("review/decision",{"request_id":id_,"review_digest":"0"*64,"decision":"approve"},REVIEWER)
        self.assertEqual(r.status_code,409)
        with patch.object(store,"DAILY_LIMIT",1):
            self.assertEqual(self.propose(),id_)
            self.assertEqual(self.post("requests",self.example | {"event_id":"another"}).status_code,429)

    def test_invalid_grants(self):
        raw=self.data["tenants"][0]["integrations"][0]
        with self.assertRaises(ValueError):
            Destination.model_validate(raw | {"reviewers":["jarvis"]})
        with self.assertRaises(ValueError):
            Destination.model_validate(self.data["tenants"][0]["integrations"][4] | {"odoo_origin":"https://evil.example"})


if __name__=="__main__":
    unittest.main()
