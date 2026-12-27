"""V5.1 uses existing secured routes; no new execution surface."""
import os
import unittest
from unittest.mock import patch
import test_v46 as workflow_tests
from crewai_starter.processes import worker

A, B, ADMIN = workflow_tests.A, workflow_tests.B, workflow_tests.ADMIN

class ServiceStudioTests(unittest.TestCase):
    setUp=workflow_tests.WorkflowTests.setUp

    def get(self,path,key=A):
        return self.client.get(path,headers={"X-API-Key":key})
    def test_studio_asset_and_flag(self):
        with patch.dict(os.environ, {"STARTER_WORKFLOW_BUILDER":"on"}):
            response=self.client.get("/portal/service-studio.js")
            self.assertEqual(response.status_code,200)
            self.assertIn("no-store",response.headers["Cache-Control"])
            self.assertNotIn(A,response.text)
            self.assertIn("/portal/service-studio.js",self.client.get("/portal").text)
            self.assertTrue(self.get("/v1/portal/session").json()["service_studio"])
        with patch.dict(os.environ, {"STARTER_WORKFLOW_BUILDER":"off"}):
            self.assertFalse(self.get("/v1/portal/session").json()["service_studio"])

    def test_native_service_create_version_and_scope(self):
        draft={"title":"Conciliação teste","steps":[
            {"kind":"automation","id":"intake","next":"decision","automation":{"batch":
             {"workflow":"invoice_reconciliation","records":[{"record_id":"nf-1","expected_cents":150000,"received_cents":145000}],"tolerance_cents":0}}},
            {"kind":"branch","id":"decision","source":"intake","predicate":"all_ready","if_true":"done","if_false":"review"},
            {"kind":"approval","id":"review","next":"done"},
            {"kind":"end","id":"done"}]}
        with patch.dict(os.environ, {"STARTER_WORKFLOW_BUILDER":"on","STARTER_BILLING":"off"}):
            headers={"X-API-Key":A}
            checked=self.client.post("/v1/workflows/validate",json=draft,headers=headers)
            self.assertEqual(checked.status_code,200,checked.text)
            self.assertEqual(checked.json()["execution"],"not_started")
            payload={"event_id":"studio-test","draft":draft}
            saved=self.client.post("/v1/workflows",json=payload,headers=headers)
            self.assertEqual(saved.status_code,201,saved.text)
            data=saved.json()
            self.assertEqual(data["version"],1)
            self.assertEqual(data["runs"],[])
            replay=self.client.post("/v1/workflows",json=payload,headers=headers)
            self.assertEqual(replay.json()["workflow_id"],data["workflow_id"])
            self.assertEqual(self.get("/v1/workflows",B).json()["workflows"],[])
            self.assertEqual(self.get("/v1/workflows",ADMIN).status_code,403)
            self.assertEqual(self.get("/v1/processes").json(),[])
            draft["title"]="Conciliação revisada"
            edited=self.client.post("/v1/workflows/update",json={"workflow_id":data["workflow_id"],"expected_version":1,"draft":draft},headers=headers)
            self.assertEqual(edited.status_code,200,edited.text)
            self.assertEqual(edited.json()["version"],2)
            self.assertEqual(edited.json()["versions"],[2,1])

            run=self.client.post("/v1/workflows/run",json={"workflow_id":data["workflow_id"],"version":1,"event_id":"studio-run"},headers=headers)
            self.assertEqual(run.status_code,202,run.text)
            pid=run.json()["process_id"]
            for _ in range(3):
                self.assertTrue(worker.run_once())
            state=self.client.post("/v1/processes/status",json={"process_id":pid},headers=headers).json()
            self.assertEqual(state["status"],"waiting_approval")
            self.assertEqual(state["current_step"],"review")
            self.assertEqual(self.get("/v1/jobs").json()["jobs"],[])
