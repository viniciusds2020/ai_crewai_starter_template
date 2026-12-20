"""Bounded snapshot and provenance contracts independent of the RAG loader."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

MediaProfile = Literal["multimodal", "image", "table", "diagram", "generic", "legal",
                       "technical", "enterprise", "long_document", "petition", "code", "api"]
MediaKind = Literal["native_text", "ocr", "table", "operator_caption", "vision_caption"]
MAX_FILES = 32
MAX_UNITS = 1024
MAX_SNAPSHOT = 8 * 1024 * 1024
MAX_TEXT = 512 * 1024
MAX_BINARY = 10 * 1024 * 1024
MAX_PAGES = 40
MAX_PIXELS = 16_000_000
MAX_ROWS = 500
MAX_COLS = 64

class MediaRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    alias: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    file: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: MediaKind
    method: str = Field(min_length=1, max_length=128)
    page: int | None = Field(default=None, ge=1, le=MAX_PAGES)
    sheet: str | None = Field(default=None, max_length=128)
    row: int | None = Field(default=None, ge=1)
    table: int | None = Field(default=None, ge=1)
    bbox: tuple[int, int, int, int] | None = None
    image_size: tuple[int, int] | None = None
    pdf_bbox: tuple[float, float, float, float] | None = None
    pdf_page_size: tuple[float, float] | None = None
    confidence: float | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.image_size:
            w, h = self.image_size
            if min(w,h) < 1 or w*h > MAX_PIXELS:
                raise ValueError("invalid image dimensions")
        if self.bbox:
            x0,y0,x1,y1 = self.bbox
            if not self.image_size or not (0 <= x0 < x1 <= self.image_size[0] and 0 <= y0 < y1 <= self.image_size[1]):
                raise ValueError("invalid bounding box")
        if self.pdf_bbox:
            x0,top,x1,bottom = self.pdf_bbox
            if not self.pdf_page_size or not (0 <= x0 < x1 <= self.pdf_page_size[0] and 0 <= top < bottom <= self.pdf_page_size[1]):
                raise ValueError("invalid PDF table bounding box")
        return self

class MediaUnit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media: MediaRef
    locator: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=MAX_TEXT)

    @model_validator(mode="after")
    def text_limit(self):
        if len(self.text.encode()) > MAX_TEXT or not self.text.strip():
            raise ValueError("invalid text")
        return self

class MediaDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    profile: MediaProfile = "multimodal"
    units: list[MediaUnit] = Field(min_length=1, max_length=MAX_UNITS)

    @model_validator(mode="after")
    def consistency(self):
        if any(u.media.alias != self.alias for u in self.units) or len({(u.media.file,u.media.sha256) for u in self.units}) != 1:
            raise ValueError("inconsistent document provenance")
        if sum(len(u.text.encode()) for u in self.units) > MAX_TEXT:
            raise ValueError("document text limit")
        return self

class MediaSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    created_at: datetime
    documents: list[MediaDocument] = Field(max_length=MAX_FILES)

    @model_validator(mode="after")
    def consistency(self):
        if self.created_at.tzinfo is None or len({d.alias for d in self.documents}) != len(self.documents):
            raise ValueError("invalid snapshot")
        if sum(len(d.units) for d in self.documents) > MAX_UNITS:
            raise ValueError("snapshot unit limit")
        return self

class MultimodalStatus(BaseModel):
    state: Literal["disabled", "ready", "unavailable", "expired"]
    created_at: datetime | None = None
    documents: int = 0
    units: int = 0
    modalities: dict[str,int] = Field(default_factory=dict)
