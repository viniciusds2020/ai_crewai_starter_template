import base64
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import httpx
import yaml
from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.enterprise.snapshot import sync, status, load_documents
from crewai_starter.enterprise.normalize import normalize_file, html_text
from crewai_starter.settings import ConfigurationError
from crewai_starter.knowledge import retrieve_knowledge, KnowledgeCitation, verified_citations
from crewai_starter.routing import rules_route

class EnterpriseTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "config.yaml"
        self.out = self.root / "state" / "snapshot.json"
        self.env = patch.dict(os.environ, {
            "STARTER_ENTERPRISE_SNAPSHOT":str(self.out),
            "STARTER_ENTERPRISE_MAX_AGE_SECONDS":"86400",
            "STARTER_RETRIEVAL_MODE":"lexical",
            "STARTER_STATE_DIR":str(self.root / "state"),
            "STARTER_PARENT_CHILD":"true",
            "STARTER_CHUNKING_MODE":"fixed",
            "STARTER_RERANK_MODE":"none",
            "CORP_TOKEN":"test-only-secret",
            "CORP_USERNAME":"synthetic@example.invalid",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, sources):
        self.config.write_text(yaml.safe_dump({"sources":sources}))

    def local(self, id="doc.md"):
        self.write([{"provider":"local","resources":[{"alias":"doc","id":id}]}])
        (self.root/"doc.md").write_text("# Incident\n" + "queue saturation escalation " * 35)

    def remote(self, provider, **resource):
        return {"provider":provider,"base_url":"https://corp.example.invalid","token_env":"CORP_TOKEN",
                "resources":[{"alias":provider,"id":"123",**resource}]}

    def test_all_remote_providers(self):
        payloads = [
            (self.remote("sharepoint", project="site"), "/v1.0/sites/site/pages/123/microsoft.graph.sitePage",
             {"title":"Policy","canvasLayout":{"sections":[{"innerHtml":"<h2>Escalation</h2><p>Graph content</p><script>bad</script>"}]}},
             "Graph content"),
            (self.remote("confluence"), "/wiki/api/v2/pages/123",
             {"title":"Wiki","body":{"storage":{"value":"<p>Wiki content</p>"}},"version":{"number":4}}, "Wiki content"),
            (self.remote("jira"), "/rest/api/3/issue/123",
             {"fields":{"summary":"Issue","description":{"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":"Ticket content"}]}]},"status":{"name":"Open"}}}, "Ticket content"),
            (self.remote("azure_devops", project="org/project"), "/org/project/_apis/wit/workitems/123",
             {"rev":7,"fields":{"System.Title":"Work","System.Description":"<p>Work content</p>"}}, "Work content"),
            (self.remote("github", project="owner/repo", id="src/a.py", ref="main", profile="code"), "/repos/owner/repo/contents/src/a.py",
             {"type":"file","encoding":"base64","content":base64.b64encode(b"def ticket():\n    return 1").decode(),"sha":"abc"}, "source line 1"),
            (self.remote("gitlab", project="group/repo", id="docs/a.md",ref="main"), "/api/v4/projects/group%2Frepo/repository/files/docs%2Fa.md",
             {"encoding":"base64","content":"R2l0TGFiIGNvbnRlbnQ=","last_commit_id":"def"}, "GitLab content"),
        ]
        self.write([p[0] for p in payloads])
        seen=[]
        def handler(request):
            i=len(seen)
            seen.append(request)
            self.assertEqual(request.method,"GET")
            self.assertEqual(request.url.host,"corp.example.invalid")
            self.assertEqual(request.url.raw_path.decode().split("?")[0], payloads[i][1])
            self.assertNotIn("test-only-secret",str(request.url))
            return httpx.Response(200,json=payloads[i][2])
        snapshot=sync(self.config,self.out,transport=httpx.MockTransport(handler))
        self.assertEqual(len(snapshot.documents),6)
        for doc,payload in zip(snapshot.documents,payloads):
            self.assertIn(payload[3],doc.text)
        self.assertNotIn("bad",snapshot.documents[0].text)
        self.assertNotIn("test-only-secret",self.out.read_text())
        self.assertEqual(seen[0].headers["authorization"],"Bearer test-only-secret")
        self.assertTrue(seen[3].headers["authorization"].startswith("Basic "))
        self.assertEqual(seen[5].headers["private-token"],"test-only-secret")
        self.assertEqual(status().documents,6)

    def test_provenance_and_persistence(self):
        self.local()
        sync(self.config,self.out)
        hits=retrieve_knowledge("queue saturation",self.root/"missing",profile="enterprise")
        self.assertTrue(hits)
        self.assertEqual(hits[0].source.alias,"doc")
        self.assertTrue(hits[0].matched_chunk_id)
        ref=KnowledgeCitation(document=hits[0].document, chunk_id=hits[0].chunk_id)
        self.assertEqual(verified_citations([ref],hits)[0].source,hits[0].source)
        import duckdb
        with duckdb.connect(str(self.root/"state"/"knowledge.duckdb")) as db:
            data=db.execute("select source_json from chunks limit 1").fetchone()[0]
        self.assertEqual(json.loads(data)["alias"],"doc")

    def test_failed_refresh_preserves_snapshot_and_no_redirect(self):
        self.local()
        sync(self.config,self.out)
        previous=self.out.read_bytes()
        self.write([self.remote("jira")])
        requests=[]
        def handler(request):
            requests.append(str(request.url))
            return httpx.Response(302,headers={"Location":"https://external.invalid/steal"})
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out,transport=httpx.MockTransport(handler))
        self.assertEqual(len(requests),1)
        self.assertEqual(previous,self.out.read_bytes())

    def test_expired_missing_and_disabled(self):
        self.assertEqual(status().state,"unavailable")
        with self.assertRaises(ConfigurationError):
            load_documents()
        self.local()
        snapshot=sync(self.config,self.out)
        snapshot.created_at=datetime.now(timezone.utc)-timedelta(days=2)
        self.out.write_text(snapshot.model_dump_json())
        self.assertEqual(status().state,"expired")
        with self.assertRaises(ConfigurationError):
            load_documents()
        with patch.dict(os.environ,{"STARTER_ENTERPRISE_SNAPSHOT":""}):
            self.assertEqual(status().state,"disabled")
            self.assertEqual(load_documents(),[])

    def test_allowlist_deletion_and_invalid_paths(self):
        self.local()
        sync(self.config,self.out)
        self.write([])
        sync(self.config,self.out)
        self.assertEqual(load_documents(),[])
        self.local("../secret.md")
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out)
        source=self.remote("jira")
        source["base_url"]="https://user:password@corp.example.invalid"
        self.write([source])
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out)

    def test_response_bounds(self):
        self.write([self.remote("jira")])
        with self.assertRaises(ConfigurationError):
            sync(self.config,self.out,transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b"x"*(2*1024*1024+1))))
        self.assertFalse(self.out.exists())

    def test_normalization_and_router(self):
        spec='{"openapi":"3.0.0","paths":{"/tickets":{"get":{"summary":"Read tickets","responses":{"200":{}},"examples":{"secret":"hidden"}}}}}'
        result=normalize_file(spec,"api.json","api")
        self.assertIn("GET /tickets",result)
        self.assertNotIn("hidden",result)
        self.assertEqual(html_text("<style>hidden</style><p>Visible</p>"),"Visible")
        self.assertEqual(rules_route("Jira").profile,"enterprise")
        self.assertEqual(rules_route("openapi").profile,"api")
        self.assertEqual(rules_route("github").profile,"code")

    def test_status_api_auth(self):
        key="a"*32
        client=TestClient(create_app(key))
        self.assertEqual(client.get("/v1/enterprise/status").status_code,401)
        self.local()
        sync(self.config,self.out)
        response=client.get("/v1/enterprise/status",headers={"X-API-Key":key})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["providers"],{"local":1})
        self.assertNotIn(str(self.root),response.text)
