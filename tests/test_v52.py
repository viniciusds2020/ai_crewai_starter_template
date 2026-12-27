"""Agent Studio storage/admission/crew construction; no paid inference."""
import os
import unittest
from unittest.mock import patch
import test_v46 as fixture
from crewai_starter.agent_studio.contracts import AgentSpec
from crewai_starter.agent_studio.customize import apply_spec
from crewai_starter.configuration import load_definition
from crewai_starter.platform.contracts import JobRequest
from crewai_starter.platform import store
from crewai_starter.governance.policy import authorize
from crewai_starter.agent_studio import service as studio

A,B,ADMIN=fixture.A,fixture.B,fixture.ADMIN
SPEC={"title":"Arquiteto corporativo","template":"workforce_architecture","role":"Arquiteto de dados","goal":"Desenhar alternativas de arquitetura","instructions":"Liste riscos e etapas.","expected_output":"Proposta técnica com recomendações."}

class StudioTests(unittest.TestCase):
    setUp=fixture.WorkflowTests.setUp

    def post(self,suffix,body,key=A):
        return self.client.post("/v1/agent-studio"+suffix,json=body,headers={"X-API-Key":key})

    def create(self):
        r=self.post("",{"event_id":"create-1","spec":SPEC})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def test_disabled_and_authorization(self):
        with patch.dict(os.environ,{"STARTER_AGENT_STUDIO":"off"}):
            self.assertEqual(self.post("/validate",SPEC).status_code,404)
        with patch.dict(os.environ,{"STARTER_AGENT_STUDIO":"on"}):
            self.assertEqual(self.post("/validate",SPEC,B).status_code,403)
            self.assertEqual(self.post("/validate",SPEC,ADMIN).status_code,403)
            self.assertEqual(self.post("/validate",{**SPEC,"tools":["shell"]}).status_code,422)
            self.assertEqual(self.post("/validate",{**SPEC,"goal":"{topic}"}).status_code,422)
            self.assertEqual(self.post("/validate",{**SPEC,"template":"arbitrary"}).status_code,422)
            self.assertEqual(self.post("/validate",{**SPEC,"instructions":"password: synthetic12345"}).status_code,403)
            self.assertEqual(self.client.get("/portal/agent-studio.js").status_code,200)
            self.assertTrue(self.client.get("/v1/portal/session",headers={"X-API-Key":A}).json()["agent_studio"])

    def test_versions_playground_and_publish(self):
        with patch.dict(os.environ,{"STARTER_AGENT_STUDIO":"on"}):
            d=self.create();ref={"agent_id":d["agent_id"],"version":1}
            self.assertFalse(d["published"])
            self.assertEqual(self.create()["agent_id"],d["agent_id"])
            req={"template":SPEC["template"],"topic":"Synthetic architecture","agent":ref}
            headers={"X-API-Key":A}
            self.assertEqual(self.client.post("/v1/jobs",json=req,headers=headers).status_code,409)
            test=self.post("/test",{**ref,"event_id":"test-1","topic":"Synthetic architecture"})
            self.assertEqual(test.status_code,202,test.text)
            jid=test.json()["job_id"]
            self.assertEqual(self.post("/test",{**ref,"event_id":"test-1","topic":"Synthetic architecture"}).json()["job_id"],jid)
            self.assertEqual(self.post("/test",{**ref,"event_id":"test-1","topic":"Changed"}).status_code,409)
            with authorize(A,"generate"):
                with store.db() as conn:
                    row=dict(conn.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone())
                spec=studio.for_worker(JobRequest.model_validate_json(row["request"]),row)
                self.assertEqual(spec.role,SPEC["role"])
            self.assertTrue(self.post("/publish",ref).json()["published"])
            self.assertEqual(self.client.post("/v1/jobs",json=req,headers=headers).status_code,202)
            changed=self.post("/update",{"agent_id":ref["agent_id"],"expected_version":1,"spec":{**SPEC,"goal":"Novo objetivo"}})
            self.assertEqual(changed.status_code,200,changed.text)
            self.assertEqual(changed.json()["version"],2)
            self.assertFalse(changed.json()["published"])
            self.assertEqual(changed.json()["published_version"],1)
            self.assertEqual(self.post("/detail",ref).json()["spec"]["goal"],SPEC["goal"])
            self.assertEqual(self.client.post("/v1/jobs",json={**req,"agent":{**ref,"version":2}},headers=headers).status_code,409)
            self.assertEqual(self.client.post("/v1/jobs",json={**req,"template":"technical_runbook"},headers=headers).status_code,422)
            # Policy revision changes invalidate access to earlier configurations.
            self.policy.write_text(self.policy.read_text()+"\n# changed\n")
            self.assertEqual(self.post("/detail",ref).status_code,404)

    def test_workflow_requires_published_version(self):
        with patch.dict(os.environ,{"STARTER_AGENT_STUDIO":"on"}):
            d=self.create();ref={"agent_id":d["agent_id"],"version":1}
            draft={"title":"Architect service","steps":[
              {"kind":"automation","id":"a","automation":fixture.BATCH,"next":"b"},
              {"kind":"agent","id":"b","job":{"template":SPEC["template"],"topic":"Synthetic","agent":ref},"next":"e"},
              {"kind":"end","id":"e"}]}
            h={"X-API-Key":A}
            self.assertEqual(self.client.post("/v1/workflows/validate",json=draft,headers=h).status_code,409)
            self.assertEqual(self.post("/publish",ref).status_code,200)
            checked=self.client.post("/v1/workflows/validate",json=draft,headers=h)
            self.assertEqual(checked.status_code,200,checked.text)
            saved=self.client.post("/v1/workflows",json={"event_id":"studio-flow","draft":draft},headers=h)
            self.assertEqual(saved.status_code,201,saved.text)
            run=self.client.post("/v1/workflows/run",json={"workflow_id":saved.json()["workflow_id"],"version":1,"event_id":"run"},headers=h)
            self.assertEqual(run.status_code,202,run.text)

    def test_other_writer_cannot_read_or_use_agent(self):
        import yaml
        policy=yaml.safe_load(self.policy.read_text())
        policy["tenants"][1]["allow_model_processing"]=True
        policy["principals"][2]["roles"]=["writer"]
        self.policy.write_text(yaml.safe_dump(policy))
        with patch.dict(os.environ,{"STARTER_AGENT_STUDIO":"on"}):
            d=self.create();ref={"agent_id":d["agent_id"],"version":1}
            self.assertEqual(self.post("/publish",ref).status_code,200)
            self.assertEqual(self.post("/detail",ref,B).status_code,404)
            self.assertEqual(self.post("/publish",ref,B).status_code,404)
            self.assertEqual(self.client.get("/v1/agent-studio",headers={"X-API-Key":B}).json(),{"agents":[]})

    def test_custom_definition_preserves_schema_and_removes_tools(self):
        spec=AgentSpec.model_validate(SPEC)
        base=load_definition()
        modified=apply_spec(base,spec)
        self.assertIn(spec.role,modified.agents["writer"].role)
        self.assertIn(spec.goal,modified.agents["researcher"].goal)
        self.assertIn(spec.instructions,modified.tasks[-1].description)
        self.assertIn(spec.expected_output,modified.tasks[-1].expected_output)
        self.assertEqual(modified.tasks[-1].output,"article")
        self.assertTrue(all(not agent.tools and agent.max_iter<=4 for agent in modified.agents.values()))
        self.assertNotIn(spec.role,base.agents["writer"].role)
        self.assertNotIn("agent",JobRequest(topic="Legacy").model_dump_json())
