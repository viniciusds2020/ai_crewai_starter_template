import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import anyio
import yaml
from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.governance.policy import authorize, GovernanceError, current, read_policy, screen_model
from crewai_starter.knowledge import retrieve_knowledge
from crewai_starter.graph.service import query_graph, GraphRequest
from crewai_starter.structured.service import get_catalog, query_data
from crewai_starter.structured.contracts import DataRequest
from crewai_starter.mcp_server import call_tool
from crewai_starter.schemas import Article
from crewai_starter.memory import memory_store

KEYS={name:(name+"-")*20 for name in ["alice","bob","writer","analyst","auditor","operator"]}

class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.docs=self.root/"knowledge"
        self.docs.mkdir()
        self.policy=self.root/"policy.yaml"
        self.audit=self.root/"audit.sqlite3"
        self.catalog=self.root/"catalog.yaml"
        env={
            "STARTER_GOVERNANCE_MODE":"enforced",
            "STARTER_GOVERNANCE_POLICY":str(self.policy),
            "STARTER_GOVERNANCE_AUDIT":str(self.audit),
            "STARTER_KNOWLEDGE_DIR":str(self.docs),
            "STARTER_ENTERPRISE_SNAPSHOT":"",
            "STARTER_MULTIMODAL_SNAPSHOT":"",
            "STARTER_DATA_CATALOG":str(self.catalog),
            "STARTER_STATE_DIR":str(self.root/"state"),
            "STARTER_RETRIEVAL_MODE":"hybrid",
            "STARTER_ROUTER_MODE":"crewai",
            "STARTER_RERANK_MODE":"tei",
            "STARTER_CHUNKING_MODE":"semantic",
        }
        env.update({"STARTER_PRINCIPAL_"+name.upper():key for name,key in KEYS.items()})
        self.env=patch.dict(os.environ,env)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.policy_data={
            "tenants":[
                {"id":"alpha","allow_model_processing":True,
                 "documents":[
                     {"resource":"local/a.md","roles":["reader","writer"],"model_allowed":True},
                     {"resource":"local/private.md","roles":["reader","writer"],"classification":"confidential"},
                     {"resource":"enterprise/local/a-snapshot.md","roles":["reader"]},
                     {"resource":"multimodal/a-media.md","roles":["reader"]},
                 ],
                 "tables":[{"resource":"sales_a","roles":["analyst"],"model_allowed":True}]},
                {"id":"beta","documents":[{"resource":"local/b.md","roles":["reader"]},
                     {"resource":"enterprise/local/b-snapshot.md","roles":["reader"]},
                     {"resource":"multimodal/b-media.md","roles":["reader"]}],
                 "tables":[{"resource":"sales_b","roles":["analyst"]}]},
            ],
            "principals":[
                {"id":"alice","tenant":"alpha","key_env":"STARTER_PRINCIPAL_ALICE","roles":["reader"]},
                {"id":"bob","tenant":"beta","key_env":"STARTER_PRINCIPAL_BOB","roles":["reader","analyst"]},
                {"id":"writer","tenant":"alpha","key_env":"STARTER_PRINCIPAL_WRITER","roles":["writer"]},
                {"id":"analyst","tenant":"alpha","key_env":"STARTER_PRINCIPAL_ANALYST","roles":["analyst"]},
                {"id":"auditor","tenant":"alpha","key_env":"STARTER_PRINCIPAL_AUDITOR","roles":["auditor"]},
                {"id":"operator","tenant":"alpha","key_env":"STARTER_PRINCIPAL_OPERATOR","roles":["operator"]},
            ]
        }
        self.write_policy()
        (self.docs/"a.md").write_text("common queue ALPHAONLY\nKG: service:Queue | owned_by | team:Alpha")
        (self.docs/"b.md").write_text("common queue BETAONLY\nKG: service:Queue | owned_by | team:Beta")
        (self.docs/"private.md").write_text("common queue CONFIDENTIALONLY")
        (self.docs/"ungranted.pdf").write_bytes(b"not even a PDF")
        for suffix in ["a","b"]:
            (self.root/f"{suffix}.csv").write_text(f"region,amount\n{suffix},10\n")
        self.catalog.write_text(yaml.safe_dump({"tables":[
            {"name":"sales_a","kind":"csv","path":"a.csv","columns":{"region":"VARCHAR","amount":"BIGINT"}},
            {"name":"sales_b","kind":"csv","path":"b.csv","columns":{"region":"VARCHAR","amount":"BIGINT"}},
        ]}))
        self.client=TestClient(create_app("legacy-service-key-"*3))

    def write_policy(self):
        self.policy.write_text(yaml.safe_dump(self.policy_data))

    def headers(self,name):
        return {"X-API-Key":KEYS[name]}

    def query(self,name,**body):
        return self.client.post("/v1/knowledge/query",json={"topic":"common queue",**body},headers=self.headers(name))

    def test_rag_modes_isolated_before_parsing_and_model_calls(self):
        with patch("crewai_starter.embeddings.OllamaEmbeddings.encode",side_effect=AssertionError("external embedding")), patch("crewai_starter.knowledge.tei_scores",side_effect=AssertionError("rerank")):
            for strategy in ["search","overview","summary","graph"]:
                a=self.query("alice",strategy=strategy)
                b=self.query("bob",strategy=strategy)
                self.assertEqual(a.status_code,200,a.text)
                self.assertEqual(b.status_code,200,b.text)
                self.assertIn("local/a.md",a.text)
                self.assertNotIn("local/b.md",a.text)
                self.assertIn("local/b.md",b.text)
                self.assertNotIn("local/a.md",b.text)
                self.assertNotIn("BETAONLY",a.text)
                self.assertNotIn("ALPHAONLY",b.text)
                self.assertNotIn("CONFIDENTIALONLY",b.text)
        self.assertFalse((self.root/"state").exists())
        self.assertIsNone(__import__("crewai_starter.governance.policy",fromlist=["_context"])._context.get())

    def test_agentic_rules_only_and_no_cross_tenant_evidence(self):
        with patch.dict(os.environ,{"STARTER_AGENTIC_PLANNER":"crewai"}), patch(
                "crewai_starter.agentic.retriever.build_planner_crew",side_effect=AssertionError("external planner")) as planner, patch(
                "crewai_starter.embeddings.OllamaEmbeddings.encode",side_effect=AssertionError("external embedding")), patch(
                "crewai_starter.knowledge.tei_scores",side_effect=AssertionError("external rerank")):
            a=self.query("alice",topic="ALPHAONLY and BETAONLY",strategy="agentic")
            b=self.query("bob",topic="ALPHAONLY and BETAONLY",strategy="agentic")
            for result, own, other in [(a,"ALPHAONLY","BETAONLY"),(b,"BETAONLY","ALPHAONLY")]:
                self.assertEqual(result.status_code,200,result.text)
                body=result.json()
                self.assertEqual(body["agentic_report"]["planner"],"rules")
                self.assertEqual(body["agentic_report"]["status"],"partial")
                self.assertIn(own,str(body["hits"]))
                self.assertNotIn(other,str(body["hits"]))
            planner.assert_not_called()
        self.assertFalse((self.root/"state").exists())

    def test_graph_and_scope_counts(self):
        for name,label,other in [("alice","Alpha","Beta"),("bob","Beta","Alpha")]:
            r=self.client.post("/v1/graph/query",json={"topic":"Queue"},headers=self.headers(name))
            self.assertEqual(r.status_code,200,r.text)
            self.assertIn(label,r.text)
            self.assertNotIn(other,r.text)
            self.assertEqual(r.json()["total_nodes"],2)
            self.assertEqual(r.json()["total_relationships"],1)

    def test_auth_roles_legacy_key_and_spoofing(self):
        self.assertEqual(self.client.get("/health").status_code,200)
        self.assertEqual(self.client.post("/v1/knowledge/query",json={"topic":"queue"}).status_code,401)
        self.assertEqual(self.client.post("/v1/knowledge/query",json={"topic":"queue"},headers={"X-API-Key":"legacy-service-key-"*3}).status_code,401)
        self.assertEqual(self.query("analyst").status_code,403)
        self.assertEqual(self.query("operator").status_code,403)
        self.assertEqual(self.query("alice",tenant="beta").status_code,422)
        id_result=self.client.get("/v1/governance/identity",headers={**self.headers("alice"),"X-Tenant":"beta","X-Role":"operator"})
        self.assertEqual(id_result.json()["tenant"],"alpha")
        self.assertEqual(id_result.json()["principal"],"alice")
        self.assertEqual(self.client.get("/v1/enterprise/status",headers=self.headers("alice")).status_code,403)
        self.assertEqual(self.client.get("/v1/enterprise/status",headers=self.headers("operator")).status_code,200)

    def test_direct_unauthenticated_calls_fail_closed(self):
        with self.assertRaises(GovernanceError):
            retrieve_knowledge("queue")
        with self.assertRaises(GovernanceError):
            query_graph(GraphRequest(topic="queue"))
        with self.assertRaises(GovernanceError):
            get_catalog()
        with self.assertRaises(GovernanceError):
            memory_store.create()

    def test_memory_blocked_and_no_public_generation(self):
        for name in ["alice","writer","operator"]:
            self.assertEqual(self.client.post("/v1/memory/sessions",headers=self.headers(name)).status_code,403)
            self.assertEqual(self.client.post("/v1/memory/sessions/forget",json={"memory_session":"a"*43},headers=self.headers(name)).status_code,403)
        self.assertEqual(self.client.post("/v1/articles",json={"topic":"queue","use_knowledge":True},headers=self.headers("alice")).status_code,403)
        self.assertEqual(self.client.post("/v1/articles",json={"topic":"queue"},headers=self.headers("writer")).status_code,403)
        self.assertEqual(self.client.post("/v1/articles",json={"topic":"queue","use_knowledge":True,"memory_session":"a"*43},headers=self.headers("writer")).status_code,403)

    def test_model_context_allowlist_and_sensitive_screen(self):
        from crewai_starter.flow import run_article_flow
        with authorize(KEYS["writer"],"generate"):
            hits=retrieve_knowledge("common queue",profile="auto")
            self.assertIn("ALPHAONLY",str(hits))
            self.assertNotIn("CONFIDENTIALONLY",str(hits))
            self.assertNotIn("BETAONLY",str(hits))
            with self.assertRaises(GovernanceError):
                screen_model("senha=syntheticsecret123")
            with self.assertRaises(GovernanceError):
                run_article_flow("password=syntheticsecret123",use_knowledge=True)
        (self.docs/"a.md").write_text("common queue password=syntheticsecret123")
        with patch("crewai_starter.flow.run_article") as run:
            r=self.client.post("/v1/articles",json={"topic":"queue","use_knowledge":True},headers=self.headers("writer"))
            self.assertEqual(r.status_code,403,r.text)
            run.assert_not_called()

    def test_governed_flow_positive_path(self):
        def fake(topic,**kwargs):
            context=kwargs["retrieval"]
            self.assertTrue(context.restricted)
            self.assertIn("ALPHAONLY",context.knowledge_json())
            self.assertNotIn("CONFIDENTIALONLY",context.knowledge_json())
            self.assertNotIn("BETAONLY",context.knowledge_json())
            hit=context.knowledge[0]
            return Article(title="Approved",content="Approved output",
                           knowledge_sources=[{"document":hit.document,"chunk_id":hit.chunk_id}])
        with patch("crewai_starter.flow.run_article",side_effect=fake) as run:
            r=self.client.post("/v1/articles",json={"topic":"common queue","use_knowledge":True,
                               "require_sources":True},headers=self.headers("writer"))
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["knowledge_sources"][0]["document"],"local/a.md")
            run.assert_called_once()

    def test_parallel_request_context_isolation(self):
        from concurrent.futures import ThreadPoolExecutor
        def request(name):
            result=self.query(name)
            self.assertEqual(result.status_code,200,result.text)
            return name,result.text
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies=list(pool.map(request,["alice","bob"]*4))
        for name,body in replies:
            self.assertIn("local/a.md" if name=="alice" else "local/b.md",body)
            self.assertNotIn("local/b.md" if name=="alice" else "local/a.md",body)

    def test_optional_principal_restriction(self):
        grant=self.policy_data["tenants"][0]["documents"][0]
        grant["principals"]=["writer"]
        self.write_policy()
        self.assertNotIn("local/a.md",self.query("alice").text)
        self.assertIn("local/a.md",self.query("writer").text)

    def test_structured_table_filter_before_loading_and_planning(self):
        a=self.client.get("/v1/data/catalog",headers=self.headers("analyst"))
        b=self.client.get("/v1/data/catalog",headers=self.headers("bob"))
        self.assertEqual([t["name"] for t in a.json()["tables"]],["sales_a"])
        self.assertEqual([t["name"] for t in b.json()["tables"]],["sales_b"])
        good=self.client.post("/v1/data/query",json={"sql":"SELECT SUM(amount) AS total FROM sales_a"},headers=self.headers("analyst"))
        self.assertEqual(good.status_code,200,good.text)
        self.assertEqual(good.json()["rows"], [["10"]] if isinstance(good.json()["rows"][0][0],str) else [[10]])
        with patch("crewai_starter.structured.service.load_rows") as loader:
            denied=self.client.post("/v1/data/query",json={"sql":"SELECT * FROM sales_b"},headers=self.headers("analyst"))
            self.assertNotEqual(denied.status_code,200)
            loader.assert_not_called()
        with patch("crewai_starter.structured.service.plan_sql",return_value="SELECT COUNT(*) AS n FROM sales_a") as plan:
            r=self.client.post("/v1/data/query",json={"question":"Count approved sales"},headers=self.headers("analyst"))
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual([t.name for t in plan.call_args.args[1].tables],["sales_a"])
            plan.reset_mock()
            r=self.client.post("/v1/data/query",json={"question":"Count approved sales"},headers=self.headers("bob"))
            self.assertEqual(r.status_code,403,r.text)
            plan.assert_not_called()

    def test_snapshot_acl_and_namespace_collision(self):
        from crewai_starter.enterprise.snapshot import sync as enterprise_sync
        from crewai_starter.multimodal.snapshot import sync as media_sync
        for suffix,label in [("a","ALPHAREMOTE"),("b","BETAREMOTE")]:
            (self.root/f"{suffix}.md").write_text(f"common queue {label}")
        ent=self.root/"enterprise.yaml"
        ent.write_text(yaml.safe_dump({"sources":[{"provider":"local","resources":[{"alias":f"{s}-snapshot","id":f"{s}.md"} for s in ["a","b"]]}]}))
        media=self.root/"media.yaml"
        media.write_text(yaml.safe_dump({"documents":[{"alias":f"{s}-media","file":f"{s}.csv","profile":"table"} for s in ["a","b"]]}))
        with authorize(KEYS["operator"],"ingest"):
            enterprise_sync(ent,self.root/"enterprise.json")
            media_sync(media,self.root/"media.json")
        (self.docs/"multimodal").mkdir()
        (self.docs/"multimodal"/"a-media.md").write_text("common queue SPOOFLOCAL")
        with patch.dict(os.environ,{"STARTER_ENTERPRISE_SNAPSHOT":str(self.root/"enterprise.json"),"STARTER_MULTIMODAL_SNAPSHOT":str(self.root/"media.json")}):
            a=self.query("alice",topic="ALPHAREMOTE")
            b=self.query("bob",topic="ALPHAREMOTE")
            self.assertIn("ALPHAREMOTE",a.text)
            self.assertNotIn("ALPHAREMOTE",b.text)
            a=self.query("alice",topic="amount",profile="table")
            b=self.query("bob",topic="amount",profile="table")
            self.assertIn("a-media",a.text)
            self.assertNotIn("b-media",a.text)
            self.assertIn("b-media",b.text)
            self.assertNotIn("a-media",b.text)
            self.assertNotIn("SPOOFLOCAL",self.query("alice",topic="SPOOFLOCAL").text)

    def test_policy_revocation_next_request_and_duplicate_credentials(self):
        self.assertIn("ALPHAONLY",self.query("alice").text)
        self.policy_data["tenants"][0]["documents"]=[]
        self.write_policy()
        self.assertEqual(self.query("alice").json()["hits"],[])
        with patch.dict(os.environ,{"STARTER_PRINCIPAL_BOB":KEYS["alice"]}):
            self.assertEqual(self.query("alice").status_code,503)
        self.policy.write_text("invalid: true")
        self.assertEqual(self.query("alice").status_code,503)

    def test_audit_tenant_and_fail_closed(self):
        self.query("alice")
        self.query("bob")
        self.query("analyst")
        self.client.post("/v1/knowledge/query",json={"topic":"sensitive-test-question"},headers={"X-API-Key":"badkey"})
        r=self.client.get("/v1/governance/audit",headers=self.headers("auditor"))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["tenant"],"alpha")
        self.assertNotIn("beta",r.text)
        self.assertEqual(self.client.get("/v1/governance/audit",headers=self.headers("alice")).status_code,403)
        with sqlite3.connect(self.audit) as db:
            rows=db.execute("select tenant,principal,action,decision,revision from decisions").fetchall()
        self.assertTrue(any(r[3]=="denied" for r in rows))
        self.assertNotIn("sensitive-test-question",str(rows))
        self.assertNotIn(KEYS["alice"],str(rows))
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_AUDIT":str(self.root)}):
            self.assertEqual(self.query("alice").status_code,503)

    def test_mcp_process_identity_and_denied_calls(self):
        async def run():
            with patch.dict(os.environ,{"STARTER_GOVERNANCE_MCP_KEY":KEYS["bob"]}):
                response=await call_tool("query_knowledge",{"topic":"common queue"})
                self.assertIn("BETAONLY",json.dumps(response))
                self.assertNotIn("ALPHAONLY",json.dumps(response))
                denied=await call_tool("create_memory_session",{})
                self.assertTrue(denied.isError)
                spoof=await call_tool("query_knowledge",{"topic":"queue","tenant":"alpha"})
                self.assertTrue(spoof.isError)
            with patch.dict(os.environ,{"STARTER_GOVERNANCE_MCP_KEY":""}):
                denied=await call_tool("query_knowledge",{"topic":"queue"})
                self.assertTrue(denied.isError)
        anyio.run(run)

    def test_restricted_model_grant_rejected(self):
        self.policy_data["tenants"][0]["documents"][0]["classification"]="restricted"
        self.write_policy()
        with self.assertRaises(GovernanceError):
            read_policy()
