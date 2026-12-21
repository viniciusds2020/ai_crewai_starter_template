"""Local MCP stdio server using the official Python SDK (v1.x)."""
import os
import sys

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from .schemas import Article
from .memory import MemorySession, MemorySessionRequest, MemoryForgotten, MemoryCapacityError, memory_store
from .service import ArticleRequest, ServiceError, VERSION, generate_article
from .structured.contracts import DataCatalog, DataRequest, DataResult
from .structured.service import DataError, get_catalog, query_data

from .enterprise.contracts import EnterpriseStatus
from .enterprise.snapshot import status as enterprise_status

from .graph.service import GraphRequest, GraphResult, query_graph
from .settings import ConfigurationError

from .multimodal.contracts import MultimodalStatus
from .multimodal.snapshot import status as multimodal_status

from .governance.policy import enabled, authorize, GovernanceError, identity
from .governance.audit import summary as audit_summary
from .governance.knowledge_service import KnowledgeRequest,KnowledgeResult,query_knowledge
from .platform import store as jobs
from .platform.contracts import JobRequest,JobRef,JobStatus,JobList,Draft
from .automation.contracts import AutomationRequest, AutomationResult
from .automation.service import run_automation, AutomationError
from .workforce import store as workforce
from .integrations import store as integrations
from .integrations.contracts import Proposal, Ref as IntegrationRef
from .workforce.contracts import Catalog, MissionRequest, MissionRef, MissionStatus, MissionList

server = Server(
    "crewai-starter", version=VERSION,
    instructions="Generate research-based articles with CrewAI. Output requires human review.",
)
TOOL_NAME = "generate_article"


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name=TOOL_NAME,
            description="Run the CrewAI research-and-writing Flow. This may incur provider costs.",
            inputSchema=ArticleRequest.model_json_schema(),
            outputSchema=Article.model_json_schema(),
            annotations=types.ToolAnnotations(
                readOnlyHint=False, destructiveHint=False,
                idempotentHint=False, openWorldHint=True,
            ),
        ),
        types.Tool(name="create_memory_session", description="Create an opt-in session; keep the returned token private.",
                   inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
                   outputSchema=MemorySession.model_json_schema()),
        types.Tool(name="forget_memory_session", description="Delete a local memory session by its token.",
                   inputSchema=MemorySessionRequest.model_json_schema(),
                   outputSchema=MemoryForgotten.model_json_schema()),
        types.Tool(name="get_enterprise_status", description="Inspect configured snapshot freshness and provider counts; no remote requests.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False},
                   outputSchema=EnterpriseStatus.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=False)),
        types.Tool(name="query_knowledge_graph", description="Inspect bounded local entity relationships and original corpus evidence; no LLM or remote requests.",
                   inputSchema=GraphRequest.model_json_schema(), outputSchema=GraphResult.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=False)),
        types.Tool(name="get_multimodal_status", description="Inspect approved multimodal snapshot freshness and modality counts; no ingestion or remote requests.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False},
                   outputSchema=MultimodalStatus.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=False)),
        types.Tool(name="query_knowledge",description="Search authorized knowledge with original citations; agentic mode returns bounded plan and evidence coverage. Local deployments may enable external models.",
                   inputSchema=KnowledgeRequest.model_json_schema(),outputSchema=KnowledgeResult.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=True)),
        types.Tool(name="get_governance_identity",description="Inspect authenticated principal and role capabilities.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False}),
        types.Tool(name="get_governance_audit",description="Inspect authorization decision counts for the authenticated tenant.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False}),
        types.Tool(name="get_data_catalog", description="List approved structured tables and column metadata; no data rows.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False},
                   outputSchema=DataCatalog.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=True)),
        types.Tool(name="query_structured_data", description="Run a bounded analytical SELECT against approved snapshots, or plan SQL from a question using Groq.",
                   inputSchema=DataRequest.model_json_schema(),outputSchema=DataResult.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,openWorldHint=True)),
        types.Tool(name="run_automation", description="Evaluate a bounded document intake, invoice reconciliation, or lead triage batch; no model or external writes.",
                   inputSchema=AutomationRequest.model_json_schema(),outputSchema=AutomationResult.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)),
        types.Tool(name="submit_job", description="Queue an approved-template knowledge workflow; requires human review before release.",
                   inputSchema=JobRequest.model_json_schema(),outputSchema=JobStatus.model_json_schema()),
        types.Tool(name="get_job_status", description="Inspect an owned job.",
                   inputSchema=JobRef.model_json_schema(),outputSchema=JobStatus.model_json_schema()),
        types.Tool(name="list_jobs", description="List owned jobs.",inputSchema={"type":"object","properties":{},"additionalProperties":False},
                   outputSchema=JobList.model_json_schema()),
        types.Tool(name="get_job_result", description="Read only a human-approved result; approve in the administrative API/UI.",
                   inputSchema=JobRef.model_json_schema(),outputSchema=Draft.model_json_schema()),
        types.Tool(name="get_integration_catalog", description="List exact granted destinations; no external calls.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False}),
        types.Tool(name="propose_integration", description="Persist an external action proposal; separate human REST approval required.",
                   inputSchema=Proposal.model_json_schema()),
        types.Tool(name="get_integration_status", description="Read owned integration status; no external calls.",
                   inputSchema=IntegrationRef.model_json_schema()),
        types.Tool(name="get_workforce_catalog", description="List Jarvis specialist roles and capabilities; no model calls.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False},outputSchema=Catalog.model_json_schema()),
        types.Tool(name="plan_mission", description="Create an idempotent pending Jarvis mission; approval via REST is required to dispatch.",
                   inputSchema=MissionRequest.model_json_schema(),outputSchema=MissionStatus.model_json_schema()),
        types.Tool(name="get_mission_status", description="Inspect an owned mission and its delegated task statuses.",
                   inputSchema=MissionRef.model_json_schema(),outputSchema=MissionStatus.model_json_schema()),
        types.Tool(name="list_missions", description="List owned Jarvis missions.",
                   inputSchema={"type":"object","properties":{},"additionalProperties":False},outputSchema=MissionList.model_json_schema()),
    ]


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        isError=True, content=[types.TextContent(type="text", text=message)]
    )


_ACTIONS={
    **{name:"integration_request" for name in ("get_integration_catalog","propose_integration","get_integration_status")},
    **{name:"automation" for name in ("get_workforce_catalog","plan_mission","get_mission_status","list_missions")},
    "run_automation":"automation", "generate_article":"generate","create_memory_session":"memory","forget_memory_session":"memory",
    "get_enterprise_status":"status_global","get_multimodal_status":"status_global",
    "query_knowledge_graph":"graph","query_knowledge":"knowledge","get_data_catalog":"catalog",
    **{name:"generate" for name in ("submit_job","get_job_status","list_jobs","get_job_result")},
    "query_structured_data":"data_query","get_governance_identity":"identity","get_governance_audit":"audit",
}

@server.call_tool(validate_input=False)
async def call_tool(name: str, arguments: dict):
    try:
        enabled()  # load .env before resolving the process identity
        with authorize(os.getenv("STARTER_GOVERNANCE_MCP_KEY"),_ACTIONS.get(name,"unknown")):
            return await _dispatch_tool(name,arguments)
    except GovernanceError as exc:
        return _error(str(exc))

async def _dispatch_tool(name: str, arguments: dict):
    if name in {"get_integration_catalog", "propose_integration", "get_integration_status"}:
        try:
            if name == "propose_integration":
                return await anyio.to_thread.run_sync(integrations.submit, Proposal.model_validate(arguments))
            if name == "get_integration_status":
                return await anyio.to_thread.run_sync(integrations.status, IntegrationRef.model_validate(arguments).request_id)
            if arguments:
                return _error("Invalid integration request.")
            return await anyio.to_thread.run_sync(integrations.catalog)
        except ValidationError:
            return _error("Invalid integration request.")
        except (integrations.IntegrationError, jobs.JobError) as exc:
            return _error(str(exc))

    if name in {"get_workforce_catalog","plan_mission","get_mission_status","list_missions"}:
        try:
            if name=="plan_mission":
                result=await anyio.to_thread.run_sync(workforce.submit,MissionRequest.model_validate(arguments))
            elif name=="get_mission_status":
                result=await anyio.to_thread.run_sync(workforce.status,MissionRef.model_validate(arguments).mission_id)
            else:
                if arguments:
                    return _error("Invalid workforce request.")
                result=await anyio.to_thread.run_sync(workforce.catalog if name=="get_workforce_catalog" else workforce.list_missions)
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid workforce request.")
        except (workforce.MissionError,jobs.JobError) as exc:
            return _error(str(exc))
    if name == "run_automation":
        try:
            request = AutomationRequest.model_validate(arguments)
            result = await anyio.to_thread.run_sync(run_automation, request)
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid automation request.")
        except (AutomationError,jobs.JobError) as exc:
            return _error(str(exc))
    if name in {"submit_job","get_job_status","list_jobs","get_job_result"}:
        try:
            if name=="submit_job":
                result=await anyio.to_thread.run_sync(jobs.submit,JobRequest.model_validate(arguments))
            elif name=="list_jobs":
                if arguments:
                    return _error("Invalid job request.")
                result=await anyio.to_thread.run_sync(jobs.list_jobs)
            else:
                ref=JobRef.model_validate(arguments)
                if name=="get_job_status":
                    result=await anyio.to_thread.run_sync(jobs.status,ref.job_id)
                else:
                    result=await anyio.to_thread.run_sync(lambda: jobs.draft(ref.job_id,approved=True))
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid job request.")
        except jobs.JobError as exc:
            return _error(str(exc))
        except GovernanceError:
            raise
        except ConfigurationError:
            return _error("Job gateway not configured.")

    if name in {"get_governance_identity","get_governance_audit"}:
        if arguments:
            return _error("Invalid governance request.")
        result=await anyio.to_thread.run_sync(identity if name=="get_governance_identity" else audit_summary)
        return result
    if name=="query_knowledge":
        try:
            request=KnowledgeRequest.model_validate(arguments)
            result=await anyio.to_thread.run_sync(query_knowledge,request)
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid knowledge request.")
        except GovernanceError:
            raise
        except ConfigurationError:
            return _error("Knowledge corpus unavailable.")

    if name == "get_multimodal_status":
        if arguments:
            return _error("Invalid multimodal status request.")
        result = await anyio.to_thread.run_sync(multimodal_status)
        return result.model_dump(mode="json")
    if name == "query_knowledge_graph":
        try:
            request = GraphRequest.model_validate(arguments)
            result = await anyio.to_thread.run_sync(query_graph, request)
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid graph request.")
        except ConfigurationError:
            return _error("Knowledge graph unavailable; check corpus and limits.")
        except Exception:
            return _error("Graph query failed.")
    if name == "get_enterprise_status":
        if arguments:
            return _error("Invalid enterprise status request.")
        result = await anyio.to_thread.run_sync(enterprise_status)
        return result.model_dump(mode="json")
    if name == "create_memory_session":
        if arguments:
            return _error("Invalid session request.")
        try:
            return memory_store.create().model_dump(mode="json")
        except MemoryCapacityError:
            return _error("Memory session capacity reached.")
    if name == "forget_memory_session":
        try:
            request = MemorySessionRequest.model_validate(arguments)
        except ValidationError:
            return _error("Invalid session request.")
        return MemoryForgotten(forgotten=memory_store.forget(request.memory_session)).model_dump(mode="json")
    if name in {"get_data_catalog","query_structured_data"}:
        try:
            if name == "get_data_catalog":
                if arguments:
                    return _error("Invalid catalog request.")
                result = await anyio.to_thread.run_sync(get_catalog)
            else:
                request = DataRequest.model_validate(arguments)
                result = await anyio.to_thread.run_sync(query_data,request)
            return result.model_dump(mode="json")
        except ValidationError:
            return _error("Invalid structured request.")
        except DataError as exc:
            return _error(f"{exc.code}: {exc}")
        except Exception:
            return _error("Structured data request failed.")
    if name != TOOL_NAME:
        return _error("Unknown tool.")
    try:
        request = ArticleRequest.model_validate(arguments)
    except ValidationError:
        return _error("Invalid article request.")
    try:
        result = await anyio.to_thread.run_sync(generate_article, request)
        return result.model_dump(mode="json")
    except ServiceError as exc:
        return _error(f"{exc.code}: {exc}")
    except Exception:
        return _error("Article generation failed.")


async def _serve(protocol_output) -> None:
    async with stdio_server(stdout=anyio.wrap_file(protocol_output)) as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    """Keep JSON-RPC stdout separate from all application/library output.

    Only the dedicated stdio process redirects its stdout FD to stderr. The MCP
    transport writes through a duplicate of the original stdout descriptor.
    """
    sys.stdout.flush()
    original = os.dup(sys.stdout.fileno())
    try:
        with os.fdopen(os.dup(original), "w", encoding="utf-8", buffering=1) as protocol_output:
            os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
            anyio.run(_serve, protocol_output)
    finally:
        sys.stdout.flush()
        os.dup2(original, sys.stdout.fileno())
        os.close(original)


if __name__ == "__main__":
    main()
