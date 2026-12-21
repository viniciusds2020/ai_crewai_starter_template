"""Exercise actual MCP client/server stdio transport with synthetic generation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from crewai_starter.schemas import Article


# The subprocess mocks the generation boundary; actual JSON-RPC and schemas remain in use.
SERVER_CODE = """
import os
from crewai_starter import mcp_server
from crewai_starter.schemas import Article
from crewai_starter.service import ServiceError
def fake(request):
    print('synthetic stdout log', flush=True)
    os.write(1, b'synthetic fd log\\n')
    if request.topic == 'fail':
        raise ServiceError('execution')
    return Article(title='Example', content=request.topic, sources=[])
mcp_server.generate_article = fake
mcp_server.main()
"""


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_session_and_structured_output(self):
        params = StdioServerParameters(
            command=sys.executable, args=["-c", SERVER_CODE], cwd=str(Path(__file__).resolve().parents[1]), env={"STARTER_DATA_CATALOG": "examples/structured/catalog.yaml", "STARTER_KNOWLEDGE_DIR": "examples/graph", "STARTER_ENTERPRISE_SNAPSHOT": "", "STARTER_MULTIMODAL_SNAPSHOT": ""}
        )
        with tempfile.TemporaryFile(mode="w+") as logs:
            with anyio.fail_after(30):
                async with stdio_client(params, errlog=logs) as (read, write):
                    async with ClientSession(read, write) as session:
                        initialized = await session.initialize()
                        self.assertEqual(initialized.serverInfo.name, "crewai-starter")
                        listed = await session.list_tools()
                        self.assertEqual([tool.name for tool in listed.tools], ["generate_article", "create_memory_session", "forget_memory_session", "get_enterprise_status", "query_knowledge_graph", "get_multimodal_status", "query_knowledge", "get_governance_identity", "get_governance_audit", "get_data_catalog", "query_structured_data", "run_automation", "submit_job", "get_job_status", "list_jobs", "get_job_result", "get_integration_catalog", "propose_integration", "get_integration_status", "get_workforce_catalog", "plan_mission", "get_mission_status", "list_missions"])
                        integrations = await session.call_tool("get_integration_catalog", {})
                        self.assertTrue(integrations.isError)
                        workforce = await session.call_tool("get_workforce_catalog", {})
                        self.assertFalse(workforce.isError)
                        self.assertEqual(len(workforce.structuredContent["specialists"]),7)
                        automation = await session.call_tool("run_automation", {
                            "batch":{"workflow":"lead_triage","records":[
                                {"record_id":"lead-1","qualified":True,"consent_to_contact":False}]}})
                        self.assertFalse(automation.isError)
                        self.assertEqual(automation.structuredContent["blocked"], 1)
                        self.assertEqual(automation.structuredContent["llm_calls"], 0)
                        snapshot = await session.call_tool("get_enterprise_status", {})
                        self.assertFalse(snapshot.isError)
                        self.assertEqual(snapshot.structuredContent["state"], "disabled")
                        graph = await session.call_tool("query_knowledge_graph", {"topic":"Checkout","profile":"enterprise","hops":2})
                        self.assertFalse(graph.isError)
                        self.assertEqual(len(graph.structuredContent["edges"]), 2)
                        invalid_graph = await session.call_tool("query_knowledge_graph", {"topic":"Checkout","hops":4})
                        self.assertTrue(invalid_graph.isError)
                        media = await session.call_tool("get_multimodal_status", {})
                        self.assertFalse(media.isError)
                        self.assertEqual(media.structuredContent["state"], "disabled")
                        catalog = await session.call_tool("get_data_catalog", {})
                        self.assertFalse(catalog.isError)
                        self.assertEqual(catalog.structuredContent["tables"][0]["name"], "sales")
                        query = await session.call_tool("query_structured_data", {"sql":"SELECT COUNT(*) AS n FROM sales"})
                        self.assertFalse(query.isError)
                        self.assertEqual(query.structuredContent["rows"], [[4]])
                        denied = await session.call_tool("query_structured_data", {"sql":"DROP TABLE sales"})
                        self.assertTrue(denied.isError)
                        tool = listed.tools[0]
                        self.assertIn("topic", tool.inputSchema["properties"])
                        self.assertIn("knowledge_profile", tool.inputSchema["properties"])
                        routed = await session.call_tool("generate_article", {
                            "topic":"manual", "use_knowledge":True, "knowledge_profile":"auto"})
                        self.assertFalse(routed.isError)
                        self.assertIn("title", tool.outputSchema["properties"])
                        result = await session.call_tool("generate_article", {"topic": "AI"})
                        self.assertFalse(result.isError)
                        self.assertEqual(Article.model_validate(result.structuredContent).content, "AI")
                        invalid = await session.call_tool("generate_article", {"topic": "AI", "max_attempts": 0})
                        self.assertTrue(invalid.isError)
                        created = await session.call_tool("create_memory_session", {})
                        self.assertFalse(created.isError)
                        token = created.structuredContent["memory_session"]
                        forgotten = await session.call_tool("forget_memory_session", {"memory_session": token})
                        self.assertFalse(forgotten.isError)
                        self.assertTrue(forgotten.structuredContent["forgotten"])
                        failed = await session.call_tool("generate_article", {"topic": "fail"})
                        self.assertTrue(failed.isError)
                        self.assertIn("execution", failed.content[0].text)
            logs.seek(0)
            output = logs.read()
            self.assertIn("synthetic stdout log", output)
            self.assertIn("synthetic fd log", output)


    async def test_governed_real_stdio_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_a="a"*40
            key_b="b"*40
            key_audit="c"*40
            params=StdioServerParameters(
                command=sys.executable,args=["-m","crewai_starter.mcp_server"],
                cwd=str(Path(__file__).resolve().parents[1]),
                env={
                    "STARTER_GOVERNANCE_MODE":"enforced",
                    "STARTER_GOVERNANCE_POLICY":"examples/governance/policy.yaml",
                    "STARTER_GOVERNANCE_AUDIT":str(Path(tmp)/"audit.sqlite3"),
                    "STARTER_GOVERNANCE_MCP_KEY":key_b,
                    "STARTER_PRINCIPAL_ALPHA":key_a,
                    "STARTER_PRINCIPAL_BETA":key_b,
                    "STARTER_PRINCIPAL_AUDITOR":key_audit,
                    "STARTER_KNOWLEDGE_DIR":"examples/governance/knowledge",
                    "STARTER_ENTERPRISE_SNAPSHOT":"","STARTER_MULTIMODAL_SNAPSHOT":"",
                })
            with tempfile.TemporaryFile(mode="w+") as logs:
                with anyio.fail_after(30):
                    async with stdio_client(params,errlog=logs) as (read,write):
                        async with ClientSession(read,write) as session:
                            await session.initialize()
                            identity=await session.call_tool("get_governance_identity",{})
                            self.assertFalse(identity.isError)
                            self.assertEqual(identity.structuredContent["tenant"],"beta")
                            result=await session.call_tool("query_knowledge",{"topic":"Queue"})
                            self.assertFalse(result.isError)
                            self.assertEqual([h["document"] for h in result.structuredContent["hits"]],["local/beta.md"])
                            agentic=await session.call_tool("query_knowledge",{"topic":"Queue and nonexistent","strategy":"agentic"})
                            self.assertFalse(agentic.isError)
                            self.assertEqual(agentic.structuredContent["agentic_report"]["status"],"partial")
                            self.assertEqual([h["document"] for h in agentic.structuredContent["hits"]],["local/beta.md"])
                            denied=await session.call_tool("get_data_catalog",{})
                            self.assertTrue(denied.isError)
                            memory=await session.call_tool("create_memory_session",{})
                            self.assertTrue(memory.isError)


if __name__ == "__main__":
    unittest.main()
