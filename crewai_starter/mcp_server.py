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
    ]


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        isError=True, content=[types.TextContent(type="text", text=message)]
    )


@server.call_tool(validate_input=False)
async def call_tool(name: str, arguments: dict):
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
