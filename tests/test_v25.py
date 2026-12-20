import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from crewai_starter.api import create_app
from crewai_starter.chunking import Chunk, build_chunks
from crewai_starter.enterprise.snapshot import sync
from crewai_starter.graph.index import GraphIndex
from crewai_starter.graph.service import GraphRequest, query_graph
from crewai_starter.knowledge import KnowledgeCitation, retrieve_knowledge, verified_citations
from crewai_starter.retrieval import prepare_context
from crewai_starter.service import ArticleRequest
from crewai_starter.settings import ConfigurationError

class GraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.docs = self.root/"knowledge"
        self.docs.mkdir()
        self.env = patch.dict(os.environ,{
            "STARTER_KNOWLEDGE_DIR":str(self.docs),"STARTER_ENTERPRISE_SNAPSHOT":"",
            "STARTER_RETRIEVAL_MODE":"bm25","STARTER_STATE_DIR":"",
            "STARTER_CHUNKING_MODE":"fixed","STARTER_PARENT_CHILD":"false",
            "STARTER_RERANK_MODE":"none","STARTER_ROUTER_MODE":"rules",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, path, text):
        path=self.docs/path
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(text,encoding="utf-8")

    def chain(self):
        self.write("enterprise/a.md","KG: service:Checkout | calls | service:Billing")
        self.write("enterprise/b.md","KG: service:Billing | depends_on | database:Ledger")
        self.write("enterprise/c.md","[[database:Ledger]]\nReconciliation uses a readonly replica.")
        self.write("enterprise/d.md","KG: database:Ledger | governed_by | policy:Retention")
        self.write("legal/hidden.md","KG: service:Checkout | governed_by | policy:Restricted")

    def test_two_hop_and_profile_isolation(self):
        self.chain()
        result=query_graph(GraphRequest(topic="Checkout",profile="enterprise",hops=2))
        by_id={n.id:n for n in result.nodes}
        self.assertEqual({n.name:n.distance for n in result.nodes},{"Checkout":0,"Billing":1,"Ledger":2})
        self.assertEqual([(by_id[e.subject].name,e.predicate,by_id[e.object].name) for e in result.edges],
                         [("Checkout","calls","Billing"),("Billing","depends_on","Ledger")])
        self.assertEqual([e.evidence.document for e in result.edges],["enterprise/a.md","enterprise/b.md"])
        self.assertTrue(any(h.document=="enterprise/c.md" for h in result.evidence))
        self.assertEqual(result.total_nodes,4)
        self.assertNotIn("Restricted",result.model_dump_json())

    def test_reverse_traversal_preserves_direction(self):
        self.chain()
        result=query_graph(GraphRequest(topic="Ledger",profile="enterprise",hops=2))
        by_id={n.id:n.name for n in result.nodes}
        self.assertTrue(any(by_id[e.subject]=="Checkout" and by_id[e.object]=="Billing" for e in result.edges))

    def test_graph_rag_improves_multihop_recall_and_keeps_citations(self):
        self.chain()
        baseline=retrieve_knowledge("Checkout",profile="enterprise")
        self.assertNotIn("enterprise/c.md",[x.document for x in baseline])
        hits=retrieve_knowledge("Checkout",profile="enterprise",strategy="graph")
        self.assertIn("enterprise/c.md",[x.document for x in hits])
        self.assertIn("enterprise/b.md",[x.document for x in hits])
        self.assertTrue(all(x.graph_reason for x in hits))
        citations=[KnowledgeCitation(document=h.document,chunk_id=h.chunk_id) for h in hits]
        self.assertEqual([r.chunk_id for r in verified_citations(citations,hits)],[h.chunk_id for h in hits])
        context=prepare_context("Checkout",use_knowledge=True,knowledge_profile="enterprise",knowledge_strategy="graph")
        self.assertEqual(context.strategy,"graph")
        self.assertTrue(context.restricted)
        self.assertIn("reconciliation",context.knowledge_json().lower())

    def test_no_anchor_fallback_and_no_match(self):
        self.write("ordinary.md","Unannotated tomato irrigation handbook.")
        self.assertEqual(retrieve_knowledge("tomato",strategy="graph"),retrieve_knowledge("tomato"))
        self.assertEqual(retrieve_knowledge("unfindable",strategy="graph"),[])
        result=query_graph(GraphRequest(topic="unfindable"))
        self.assertEqual(result.nodes,[])
        self.assertEqual(result.edges,[])

    def test_zero_hop_and_no_false_relation(self):
        self.write("doc.md","[[service:Alpha]] [[service:Beta]]\nKG: service:Alpha | invented | database:Gamma")
        result=query_graph(GraphRequest(topic="Alpha",hops=0))
        self.assertEqual([n.name for n in result.nodes],["Alpha"])
        self.assertEqual(result.edges,[])
        self.assertEqual(result.total_nodes,2)
        self.assertEqual(query_graph(GraphRequest(topic="Alpha",hops=3)).edges,[])

    def test_scoped_identifier_and_typed_identity(self):
        self.write("enterprise/a.md","Incident PAY-42. [[service:Atlas]]")
        self.write("enterprise/b.md","Incident PAY-42. [[database:Atlas]]")
        result=query_graph(GraphRequest(topic="PAY-42"))
        self.assertEqual(len(result.seeds),2)
        self.assertEqual(len(set(n.name for n in result.nodes)),2)
        result=query_graph(GraphRequest(topic="Atlas"))
        self.assertEqual({n.kind for n in result.nodes},{"service","database"})

    def test_automatic_api_and_code_entity(self):
        chunks=[Chunk("api.md","api","","line 1","## GET /accounts/{id}"),
                Chunk("code.md","code","","line 1","## classify_ticket (source line 3)")]
        graph=GraphIndex(chunks)
        self.assertEqual(len(graph.walk("GET /accounts/{id}").seeds),1)
        self.assertEqual(len(graph.walk("classify_ticket").seeds),1)
        self.assertEqual(len(graph.relations),0)

    def test_limit_cycle_and_determinism(self):
        self.write("cycle.md","\n".join([
            "KG: service:Alpha | calls | service:Beta",
            "KG: service:Beta | calls | service:Alpha",
        ]+[f"KG: service:Alpha | uses | database:Data{i}" for i in range(20)]))
        one=query_graph(GraphRequest(topic="Alpha",hops=3,limit=1))
        two=query_graph(GraphRequest(topic="Alpha",hops=3,limit=1))
        self.assertEqual(one,two)
        self.assertTrue(one.truncated)
        self.assertEqual(len(one.evidence),1)
        self.assertLessEqual(len(one.edges),40)
        self.assertLessEqual(len(one.nodes),40)
        with self.assertRaises(ValidationError):
            GraphRequest(topic="Alpha",hops=4)
        with self.assertRaises(ValidationError):
            GraphRequest(topic="Alpha",limit=21)
        with self.assertRaises(ValidationError):
            GraphRequest(topic="Alpha",path="/tmp/private")

    def test_graph_global_bound(self):
        chunks=[Chunk("a.md","generic","","line 1","[[service:Alpha]] [[service:Beta]]")]
        with patch("crewai_starter.graph.index.MAX_NODES",1):
            with self.assertRaises(ConfigurationError):
                GraphIndex(chunks)

    def test_enterprise_provenance_and_freshness(self):
        (self.root/"doc.md").write_text("KG: service:Queue | owned_by | team:Ops")
        config=self.root/"config.yaml"
        config.write_text("sources:\n- provider: local\n  resources:\n  - alias: ticket\n    id: doc.md\n")
        snapshot=self.root/"snapshot.json"
        sync(config,snapshot)
        with patch.dict(os.environ,{"STARTER_ENTERPRISE_SNAPSHOT":str(snapshot)}):
            result=query_graph(GraphRequest(topic="Queue"))
            self.assertEqual(result.edges[0].evidence.source.alias,"ticket")
            self.assertEqual(result.evidence[0].source.provider,"local")
            snapshot.unlink()
            with self.assertRaises(ConfigurationError):
                query_graph(GraphRequest(topic="Queue"))
            with self.assertRaises(ConfigurationError):
                retrieve_knowledge("Queue",strategy="graph")

    def test_http_auth_contract_and_article_strategy(self):
        self.chain()
        key="z"*32
        client=TestClient(create_app(key))
        body={"topic":"Checkout","profile":"enterprise","hops":2}
        self.assertEqual(client.post("/v1/graph/query",json=body).status_code,401)
        header={"X-API-Key":key}
        response=client.post("/v1/graph/query",json=body,headers=header)
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()["edges"]),2)
        self.assertEqual(client.post("/v1/graph/query",json={**body,"hops":100},headers=header).status_code,422)
        self.assertEqual(ArticleRequest(topic="Checkout",use_knowledge=True,knowledge_strategy="graph").knowledge_strategy,"graph")
        with self.assertRaises(ValidationError):
            ArticleRequest(topic="Checkout",knowledge_strategy="graph")
