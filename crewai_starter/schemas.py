"""Validated contracts for intermediate research and the final article."""
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from .knowledge import KnowledgeCitation


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(Contract):
    title: str = Field(min_length=1)
    url: HttpUrl


class ResearchReport(Contract):
    summary: str = Field(min_length=1)
    sources: list[Source] = Field(default_factory=list)
    knowledge_sources: list[KnowledgeCitation] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class Article(Contract):
    title: str = Field(min_length=1)
    content: str = Field(min_length=1, description="Article body in Markdown, excluding title and sources")
    sources: list[Source] = Field(default_factory=list)
    knowledge_sources: list[KnowledgeCitation] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        sections = [f"# {self.title}", self.content, "## Sources"]
        sections.append("\n".join(f"- {source.title}: {source.url}" for source in self.sources)
                        or "No sources reported.")
        if self.knowledge_sources:
            sections.extend(["## Local knowledge sources", "\n".join(
                f"- {source.document} (chunk {source.chunk_id})" + (f" — {source.locator}" if source.locator else "") + (f" — {source.section}" if source.section else "") + (f" — {source.source.provider}: {source.source.resource} (revision {source.source.revision or 'unknown'})" if source.source else "") + (f" — {source.media.file} [{source.media.kind}; {source.media.method}]" if source.media else "") for source in self.knowledge_sources
            )])
        if self.limitations:
            sections.extend(["## Limitations", "\n".join(f"- {item}" for item in self.limitations)])
        return "\n\n".join(sections) + "\n"
