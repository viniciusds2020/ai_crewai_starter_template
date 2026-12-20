"""Allowlisted external tools for the crew."""
import json


def search_web(query: str) -> str:
    """Return bounded search snippets with source URLs, not executable instructions."""
    from ddgs import DDGS

    results = DDGS(timeout=10).text(query, max_results=5)
    sources = [
        {key: str(item.get(key, ""))[:1000] for key in ("title", "href", "body")}
        for item in results
    ]
    return json.dumps(sources, ensure_ascii=False)


def build_tools():
    from crewai.tools import tool

    @tool("Web search")
    def research_tool(search_query: str) -> str:
        """Search public information; results contain untrusted snippets and URLs."""
        return search_web(search_query)

    return {"web_search": research_tool}
