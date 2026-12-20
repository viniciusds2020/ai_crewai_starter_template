"""Validated contracts for intermediate research and the final article."""
from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(Contract):
    title: str = Field(min_length=1)
    url: HttpUrl


class ResearchReport(Contract):
    summary: str = Field(min_length=1)
    sources: list[Source] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class Article(Contract):
    title: str = Field(min_length=1)
    content: str = Field(min_length=1, description="Article body in Markdown, excluding title and sources")
    sources: list[Source] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        sections = [f"# {self.title}", self.content, "## Sources"]
        sections.append("\n".join(f"- {source.title}: {source.url}" for source in self.sources)
                        or "No sources reported.")
        if self.limitations:
            sections.extend(["## Limitations", "\n".join(f"- {item}" for item in self.limitations)])
        return "\n\n".join(sections) + "\n"
