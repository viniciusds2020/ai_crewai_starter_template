"""Conversational workflow drafts use real API/store, synthetic model and no external side effects."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_v46 as fixture
from crewai_starter.platform import worker,store as jobs
from crewai_starter.designer.rules import propose
from crewai_starter.observability import record_usage

class ConversationTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkflowTests.setUp(self)
        env=patch.dict(os.environ,{"STARTER_WORKFLOW_DESIGNER":"on","STARTER_CONVERSATION_STUDIO":"on"})
        env.start();self.addCleanup(env.stop)

    def post(self,suffix,body,key=fixture.A):
        return self.client.post("/v1/conversations"+suffix,json=body,headers={"X-API-Key":key})

    def create(self,description="Triagem de documentos",event="create-1",key=fixture.A):
        response=self.post("",{"description":description,"event_id":event},key)
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def ref(self,c):
        return {"conversation_id":c["conversation_id"],"expected_revision":c["revision"]}

    def send(self,c,action,event,**fields):
        return self.post("/turn",{**self.ref(c),"action":action,"event_id":event,**fields})

    def advance(self,c,action,event,**fields):
        r=self.send(c,action,event,**fields)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def confirm_all(self,c):
        for checkpoint in ("inputs","outputs","exceptions","constraints"):
            self.assertEqual(c["questions"][0]["checkpoint"],checkpoint)
            c=self.advance(c,"confirm","confirm-"+str(c["revision"]),checkpoint=checkpoint)
        return c

    def test_multi_turn_clarification_diffs_and_native_compile(self):
        c=self.create("Quero automatizar o processo")
        self.assertIn("unknown_rule",c["state"]["intent"]["blockers"])
        self.assertEqual(c["questions"][0]["checkpoint"],None)
        old=c
        c=self.advance(c,"append","clarify",message="Triagem de documentos sem agente")
        self.assertEqual(c["revision"],2)
        self.assertEqual(c["state"]["intent"]["rule"],"document_intake")
        self.assertIn("intent",[d["field"] for d in c["diff"]])
        self.assertEqual(self.send(old,"append","clarify",message="Triagem de documentos sem agente").json()["revision"],2)
        self.assertEqual(self.send(old,"append","other",message="Conciliar faturas").status_code,409)
        self.assertEqual(self.send(old,"append","clarify",message="Different").status_code,409)
        self.assertEqual(self.post("/compile",{**self.ref(c),"automation":fixture.BATCH}).status_code,422)
        self.assertEqual(self.send(c,"confirm","bad",checkpoint="outputs").status_code,422)
        c=self.confirm_all(c)
        self.assertEqual(c["status"],"ready")
        self.assertEqual(len(c["history"]),6)
        result=self.post("/compile",{**self.ref(c),"automation":fixture.BATCH})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["execution"],"not_started")
        self.assertEqual(result.json()["draft"]["steps"][1]["if_false"],"review")
        with jobs.db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='processes'").fetchone())
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='workflow_versions'").fetchone())
        c=self.advance(c,"replace","replace",message="Conciliar faturas sem agente")
        self.assertEqual(c["state"]["confirmed"],[])
        self.assertEqual(c["state"]["intent"]["rule"],"invoice_reconciliation")

    def test_isolation_feature_flag_and_sensitive_screening(self):
        c=self.create()
        self.assertEqual(self.create()["conversation_id"],c["conversation_id"])
        self.assertEqual(self.post("",{"description":"Different","event_id":"create-1"}).status_code,409)
        self.assertEqual(self.post("/detail",{"conversation_id":c["conversation_id"]},fixture.B).status_code,404)
        r=self.client.get("/v1/conversations",headers={"X-API-Key":fixture.B})
        self.assertEqual(r.json()["conversations"],[])
        self.assertEqual(self.post("",{"description":"senha: synthetic-secret-123","event_id":"sensitive"},fixture.B).status_code,403)
        self.assertEqual(self.post("",{"description":"Triagem de documentos","event_id":"free"},fixture.B).status_code,201)
        self.assertEqual(self.post("/plan",self.ref(c),fixture.B).status_code,403)
        self.assertEqual(self.client.get("/portal/conversation-studio.js").status_code,200)
        with patch.dict(os.environ,{"STARTER_CONVERSATION_STUDIO":"off"}):
            self.assertEqual(self.post("/detail",{"conversation_id":c["conversation_id"]}).status_code,404)

    def test_ai_planning_is_revision_bound_approved_and_idempotent(self):
        c=self.create("Triagem de documentos sem agente")
        admitted=self.post("/plan",self.ref(c))
        self.assertEqual(admitted.status_code,202,admitted.text)
        jid=admitted.json()["job_id"]
        self.assertEqual(self.post("/plan",self.ref(c)).json()["job_id"],jid)
        self.assertEqual(self.send(c,"adopt","early").status_code,409)
        self.assertEqual(self.client.post("/v1/designer/plan",json={"description":"Triagem de documentos","event_id":"conversation-"+c["conversation_id"]+"-1"},headers={"X-API-Key":fixture.A}).status_code,422)
        def synthetic(text,settings):
            record_usage({},SimpleNamespace(prompt_tokens=30,completion_tokens=20,total_tokens=50))
            return propose(text,True)
        with patch("crewai_starter.designer.planner.generate_intent",side_effect=synthetic):
            self.assertTrue(worker.run_once(25,15000))
        self.assertEqual(self.send(c,"adopt","unapproved").status_code,409)
        r=self.client.post("/v1/jobs/decision",json={"job_id":jid,"decision":"approve"},headers={"X-API-Key":fixture.A})
        self.assertEqual(r.status_code,200,r.text)
        c=self.advance(c,"adopt","adopt")
        self.assertEqual(c["state"]["source_job"],jid)
        self.assertEqual(c["state"]["confirmed"],[])
        c=self.confirm_all(c)
        r=self.post("/compile",{**self.ref(c),"automation":fixture.BATCH})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["execution"],"not_started")
        c=self.advance(c,"replace","new-description",message="Triagem de documentos e enviar email")
        self.assertIsNone(c["state"]["source_job"])
        self.assertIn("external_action",c["state"]["intent"]["blockers"])
        self.assertEqual(self.send(c,"adopt","stale-plan").status_code,409)

    def test_stale_policy_and_revision_capacity(self):
        c=self.create()
        with patch("crewai_starter.conversation.service.MAX_REVISIONS",2):
            c=self.advance(c,"append","capacity-2",message="sem agente")
            self.assertEqual(self.send(c,"confirm","capacity-3",checkpoint="inputs").status_code,429)
        # The operator policy revision is an access boundary, not a client parameter.
        self.policy.write_text(self.policy.read_text()+"\n# revision change\n")
        self.assertEqual(self.post("/detail",{"conversation_id":c["conversation_id"]}).status_code,404)

if __name__=="__main__":
    unittest.main()
