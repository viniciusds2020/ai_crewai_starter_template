"""Native knowledge ingestion, ACL isolation and retrieval; no model inference."""
import os
import unittest
from unittest.mock import patch
import yaml
import test_v46 as fixture
from crewai_starter.chunking import build_chunks
from crewai_starter.governance.policy import authorize,Policy
from crewai_starter.knowledge_studio.parser import parse,slot_parts

A,B,ADMIN=fixture.A,fixture.B,fixture.ADMIN
RESOURCE="local/studio/demo_a/technical/manual.md"
RECORDS="local/studio/demo_a/structured/inventory.csv"
CONTENT="# Procedimento Atlas\nO diagnóstico E104 exige validação do certificado e monitoramento da latência."

class StudioTests(unittest.TestCase):
    def setUp(self):
        fixture.WorkflowTests.setUp(self)
        config=yaml.safe_load(self.policy.read_text())
        config["principals"][0]["roles"]=["writer","knowledge_manager"]
        config["tenants"][0]["documents"]=[
            {"resource":RESOURCE,"roles":["writer","knowledge_manager"],"classification":"internal","model_allowed":True},
            {"resource":RECORDS,"roles":["writer","knowledge_manager"],"classification":"internal","model_allowed":False}
        ]
        # B is a reader in another tenant, not a manager.
        config["principals"][2]["roles"]=["reader"]
        self.policy.write_text(yaml.safe_dump(config))
        self.knowledge=self.root/"knowledge";self.knowledge.mkdir()
        env=patch.dict(os.environ,{"STARTER_KNOWLEDGE_STUDIO":"on","STARTER_KNOWLEDGE_DIR":str(self.knowledge),
                                   "STARTER_ENTERPRISE_SNAPSHOT":"","STARTER_MULTIMODAL_SNAPSHOT":""})
        env.start();self.addCleanup(env.stop)

    def get(self,suffix,key=A):
        return self.client.get("/v1/knowledge-studio/"+suffix,headers={"X-API-Key":key})

    def post(self,suffix,data,key=A):
        return self.client.post("/v1/knowledge-studio/"+suffix,json=data,headers={"X-API-Key":key})

    def stage(self,text=CONTENT,resource=RESOURCE,expected=0):
        r=self.post("stage",{"resource":resource,"expected_version":expected,"text":text})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def test_native_parser_and_profile(self):
        chunks=parse(RESOURCE,"demo_a",CONTENT)
        self.assertEqual(chunks[0].profile,"technical")
        self.assertIn("Procedimento Atlas",chunks[0].section)
        self.assertIn("E104",chunks[0].excerpt)
        legal=parse("local/studio/demo_a/legal/lei.md","demo_a","CAPÍTULO I\nArt. 1º Regras iniciais.\nArt. 2º Aplicação.")
        self.assertTrue(any("Art. 2" in c.section for c in legal))
        records=parse(RECORDS,"demo_a","sku,quantity\nA,3\nB,8")
        self.assertEqual(len(records),2)
        self.assertIn('"sku": "A"',records[0].excerpt)
        self.assertIsNone(slot_parts("local/studio/demo_b/technical/manual.md","demo_a"))
        self.assertIsNone(slot_parts("local/studio/demo_a/technical/../secret.txt","demo_a"))

    def test_draft_visibility_publish_and_versioning(self):
        first=self.stage()
        self.assertEqual(first["latest_version"],1)
        self.assertIsNone(first["published_version"])
        self.assertEqual(self.stage()["latest_version"],1)
        self.assertEqual(self.get("catalog").json()["documents"],[])
        prev=self.post("version",{"resource":RESOURCE,"version":1,"view":"children"})
        self.assertEqual(prev.status_code,200,prev.text)
        self.assertGreater(prev.json()["total"],0)
        self.assertEqual(self.post("inspect",{"resource":RESOURCE}).status_code,404)
        pub=self.post("publish",{"resource":RESOURCE,"version":1,"expected_published":None})
        self.assertEqual(pub.status_code,200,pub.text)
        self.assertEqual(pub.json()["published_version"],1)
        self.assertEqual(self.get("catalog").json()["documents"][0]["resource"],RESOURCE)
        evaluation=self.post("evaluate",{"topic":"E104 certificado","profile":"technical","strategy":"search","limit":4,"expected_documents":[RESOURCE]})
        self.assertEqual(evaluation.status_code,200,evaluation.text)
        self.assertEqual(evaluation.json()["llm_calls"],0)
        self.assertEqual(evaluation.json()["metrics"]["recall"],1)
        self.assertEqual(evaluation.json()["metrics"]["precision_at_k"],.25)
        second=self.stage("# Atlas\nNovo procedimento de diagnóstico.",expected=1)
        self.assertEqual(second["latest_version"],2)
        self.assertEqual(second["published_version"],1)
        with authorize(A,"generate"):
            self.assertTrue(any("E104" in c.excerpt for c in build_chunks(self.knowledge)))
        conflict=self.post("publish",{"resource":RESOURCE,"version":2,"expected_published":None})
        self.assertEqual(conflict.status_code,409)
        self.assertEqual(self.post("publish",{"resource":RESOURCE,"version":2,"expected_published":1}).status_code,200)
        with authorize(A,"generate"):
            self.assertFalse(any("E104" in c.excerpt for c in build_chunks(self.knowledge)))
        self.assertEqual(self.post("withdraw",{"resource":RESOURCE,"expected_published":2}).status_code,200)
        self.assertEqual(self.get("catalog").json()["documents"],[])
        self.assertEqual(self.post("version",{"resource":RESOURCE,"version":1}).status_code,200)

    def test_access_and_model_acl_are_enforced(self):
        self.stage("sku,quantity\nA,3",RECORDS)
        self.assertEqual(self.post("publish",{"resource":RECORDS,"version":1,"expected_published":None}).status_code,200)
        with authorize(A,"knowledge"):
            self.assertEqual([c.document for c in build_chunks(self.knowledge)],[RECORDS])
        with authorize(A,"generate"):
            self.assertEqual(build_chunks(self.knowledge),[])
        self.assertEqual(self.get("catalog",B).json()["documents"],[])
        self.assertEqual(self.get("slots",B).status_code,403)
        self.assertEqual(self.get("catalog",ADMIN).status_code,403)
        self.assertEqual(self.post("stage",{"resource":"local/studio/demo_b/technical/manual.md","expected_version":0,"text":"Test"}).status_code,404)
        self.assertEqual(self.post("evaluate",{"topic":"test","expected_documents":["local/studio/demo_b/technical/manual.md"]}).status_code,404)
        self.assertEqual(self.post("stage",{"resource":RESOURCE,"expected_version":0,"text":"password: synthetic12345"}).status_code,403)
        config=yaml.safe_load(self.policy.read_text())
        config["tenants"][1]["documents"]=[{"resource":RESOURCE,"roles":["reader"]}]
        with self.assertRaises(ValueError):Policy.model_validate(config)

    def test_invalid_payloads_and_feature_off(self):
        self.assertEqual(self.post("stage",{"resource":RECORDS,"expected_version":0,"text":'a,b\n"bad'}).status_code,422)
        self.assertEqual(self.post("stage",{"resource":RESOURCE,"expected_version":0,"text":"é"*300000}).status_code,422)
        self.assertEqual(self.post("stage",{"resource":RESOURCE,"expected_version":0,"text":"valid","path":"file"}).status_code,422)
        self.assertEqual(self.client.get("/portal/knowledge-studio.js").status_code,200)
        with patch.dict(os.environ,{"STARTER_KNOWLEDGE_STUDIO":"off"}):
            self.assertEqual(self.get("catalog").status_code,404)
