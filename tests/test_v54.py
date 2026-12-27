"""Designer proposals, native drafts, and metered job state: no provider network."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_v46 as fixture
from crewai_starter.designer.intent import Intent
from crewai_starter.designer.rules import propose,constrain
from crewai_starter.platform import worker,store as jobs
from crewai_starter.observability import record_usage

class DesignerTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkflowTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_WORKFLOW_DESIGNER":"on"})
        env.start();self.addCleanup(env.stop)

    def post(self,path,body,key=fixture.A):
        return self.client.post(path,json=body,headers={"X-API-Key":key})

    def preview(self,description,key=fixture.A):
        r=self.post("/v1/designer/preview",{"description":description},key)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["llm_calls"],0)
        return r.json()["intent"]

    def test_rules_and_compilation_without_execution(self):
        description="Triagem de documentos jurídicos sem agente"
        intent=self.preview(description,fixture.B)
        self.assertEqual(intent["rule"],"document_intake")
        self.assertIsNone(intent["agent_template"])
        body={"description":description,"intent":intent,"automation":fixture.BATCH}
        r=self.post("/v1/designer/compile",body,fixture.B)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["execution"],"not_started")
        self.assertEqual(r.json()["draft"]["steps"][1]["if_false"],"review")
        self.assertEqual(self.post("/v1/designer/compile",{**body,"intent":{**intent,"title":"forged"}},fixture.B).status_code,422)
        self.assertEqual(self.post("/v1/designer/compile",{**body,"intent":{**intent,"blockers":["conflict"]}},fixture.B).status_code,422)
        self.assertEqual(self.post("/v1/designer/compile",{"intent":intent,"automation":fixture.BATCH},fixture.B).status_code,422)
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='processes'").fetchone())
        self.assertEqual(self.client.get("/portal/workflow-designer.js").status_code,200)

    def test_blockers_and_permissions(self):
        desc="Triagem de documentos e enviar email todo dia"
        intent=self.preview(desc)
        self.assertIn("external_action",intent["blockers"])
        self.assertIn("schedule",intent["blockers"])
        self.assertEqual(self.post("/v1/designer/compile",{"description":desc,"intent":intent,"automation":fixture.BATCH}).status_code,422)
        self.assertIn("permission",self.preview("Triagem de documentos e pesquisa jurídica",fixture.B)["blockers"])
        self.assertEqual(self.post("/v1/designer/plan",{"description":desc,"event_id":"event"},fixture.B).status_code,403)
        with patch.dict(os.environ,{"STARTER_WORKFLOW_DESIGNER":"off"}):
            self.assertEqual(self.post("/v1/designer/preview",{"description":desc}).status_code,404)

    def test_queued_ai_proposal_idempotent_review_and_compile(self):
        description="Triagem de documentos sem agente"
        body={"description":description,"event_id":"plan-1"}
        r=self.post("/v1/designer/plan",body)
        self.assertEqual(r.status_code,202,r.text)
        jid=r.json()["job_id"]
        self.assertEqual(self.post("/v1/designer/plan",body).json()["job_id"],jid)
        self.assertEqual(self.post("/v1/designer/plan",{**body,"description":"Conciliar fatura"}).status_code,409)
        self.assertEqual(self.post("/v1/jobs",{"template":"workflow_design","topic":description}).status_code,403)
        def synthetic(text,settings):
            record_usage({},SimpleNamespace(prompt_tokens=30,completion_tokens=20,total_tokens=50))
            return propose(text,True)
        with patch("crewai_starter.designer.planner.generate_intent",side_effect=synthetic):
            self.assertTrue(worker.run_once(25,15000))
        r=self.post("/v1/jobs/status",{"job_id":jid})
        self.assertEqual(r.json()["status"],"review",r.text)
        self.assertEqual(r.json()["usage"]["total_tokens"],50)
        result=self.post("/v1/jobs/preview",{"job_id":jid})
        self.assertEqual(result.status_code,200,result.text)
        payload={"planning_job_id":jid,"intent":result.json()["proposal"],"automation":fixture.BATCH}
        self.assertEqual(self.post("/v1/designer/compile",payload).status_code,409)
        self.assertEqual(self.post("/v1/jobs/decision",{"job_id":jid,"decision":"approve"}).status_code,200)
        self.assertEqual(self.post("/v1/jobs/result",{"job_id":jid}).status_code,200)
        r=self.post("/v1/designer/compile",payload)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["execution"],"not_started")
        self.assertEqual(self.post("/v1/designer/compile",payload,fixture.B).status_code,403)

    def test_model_cannot_override_detected_rule(self):
        intent=Intent(title="Test",rule="lead_triage",agent_template=None)
        self.assertIn("conflict",constrain(intent,"Triagem de documentos",True).blockers)

if __name__=="__main__":
    unittest.main()

