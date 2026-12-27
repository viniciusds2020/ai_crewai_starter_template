"""Operator-classified corpus loaders and bounded, provenance-preserving chunks."""
from dataclasses import dataclass
from hashlib import sha256
from contextlib import closing
import csv
import os
import json
from pathlib import Path
import re
import sqlite3
from typing import Literal, get_args
from zipfile import ZipFile

from .settings import ConfigurationError
from .governance.policy import document_allowed, assert_action
from .enterprise.contracts import SourceRef
from .enterprise.snapshot import load_documents
from .multimodal.contracts import MediaRef
from .multimodal.snapshot import load_documents as load_media_documents

Profile = Literal["generic", "legal", "technical", "structured", "long_document", "petition",
                  "linkedin", "instagram", "facebook", "x", "enterprise", "code", "api", "multimodal", "image", "table", "diagram"]
PROFILES = get_args(Profile)
Strategy = Literal["search", "overview", "summary", "graph", "agentic"]
MAX_FILES = 32
MAX_BYTES = 512 * 1024
MAX_BINARY_BYTES = 10 * 1024 * 1024
MAX_CHUNKS = 2048
MAX_ROWS = 500
MAX_PAGES = 150
SOCIAL = {"linkedin", "instagram", "facebook", "x"}
TEXT = {".md", ".txt", ".pdf", ".docx"}
FORMATS = TEXT | {".csv", ".jsonl", ".sqlite", ".db"}


@dataclass(frozen=True)
class Chunk:
    document: str
    profile: Profile
    section: str
    locator: str
    excerpt: str
    source: SourceRef | None = None
    media: MediaRef | None = None

    @property
    def chunk_id(self):
        identity = (self.document, self.profile, self.section, self.locator, self.excerpt)
        if self.source is not None:
            identity += (self.source,)
        if self.media is not None:
            identity += (self.media,)
        return sha256(repr(identity).encode()).hexdigest()[:32]


def _files(root):
    if not root.is_dir():
        raise ConfigurationError("Knowledge directory does not exist.")
    count = 0
    for folder, profile in [(root, "generic")] + [(root / p, p) for p in PROFILES]:
        if folder.is_symlink() or not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or path.is_symlink() or not path.is_file() or path.suffix.lower() not in FORMATS:
                continue
            if path.suffix.lower() in {".csv", ".sqlite", ".db"} and profile != "structured":
                continue
            if path.suffix.lower() == ".jsonl" and profile not in SOCIAL | {"structured"}:
                continue
            if not document_allowed("local/"+path.relative_to(root).as_posix()):
                continue
            count += 1
            if count > MAX_FILES:
                raise ConfigurationError("Knowledge directory exceeds the file limit.")
            yield path, profile


def _text_units(path):
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ConfigurationError("A knowledge document exceeds the size limit.")
        yield "text", raw.decode("utf-8")
    elif suffix == ".pdf":
        from pypdf import PdfReader
        if path.stat().st_size > MAX_BINARY_BYTES:
            raise ConfigurationError("PDF exceeds the binary size limit.")
        reader = PdfReader(path)
        if reader.is_encrypted or len(reader.pages) > MAX_PAGES:
            raise ConfigurationError("Encrypted PDF or page limit exceeded.")
        total = 0
        for i, page in enumerate(reader.pages, 1):
            # Bound decompressed page streams before extracting text.
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > 2 * MAX_BYTES:
                raise ConfigurationError("PDF page content exceeds the limit.")
            content = page.extract_text() or ""
            total += len(content.encode())
            if total > MAX_BYTES:
                raise ConfigurationError("PDF extracted text exceeds the limit.")
            if content.strip():
                yield f"page {i}", content
        if not total:
            raise ConfigurationError("PDF has no extractable text; OCR externally first.")
    else:
        from docx import Document
        if path.stat().st_size > MAX_BINARY_BYTES:
            raise ConfigurationError("DOCX exceeds the binary size limit.")
        with ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > 20 * MAX_BINARY_BYTES:
                raise ConfigurationError("DOCX uncompressed content exceeds the limit.")
        document = Document(path)
        parts = []
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        for item in document.iter_inner_content():
            if isinstance(item, Paragraph):
                style = item.style.name if item.style else ""
                level = re.match(r"Heading ([1-6])$", style)
                parts.append(("#" * int(level[1]) + " " if level else "") + item.text)
            elif isinstance(item, Table):
                parts.extend(" | ".join(cell.text for cell in row.cells) for row in item.rows)
        content = "\n".join(parts)
        if len(content.encode()) > MAX_BYTES:
            raise ConfigurationError("DOCX extracted text exceeds the limit.")
        yield "document", content


def _heading(line, profile):
    match = re.match(r"^(#{1,6})\s+(.+)", line)
    if match:
        return len(match[1]), match[2].strip()
    if profile == "legal":
        rules = [(1, r"^(?:LIVRO|T[IÍ]TULO)\s+"), (2, r"^CAP[IÍ]TULO\s+"),
                 (3, r"^SE[ÇC][ÃA]O\s+"), (4, r"^(?:Art(?:igo)?\.?\s*\d+[º°o]?)"),
                 (5, r"^(?:§\s*\d+|Parágrafo único)"), (6, r"^[IVXLCDM]+\s*[-–]"), (7, r"^[a-z]\)\s+")]
        for level, pattern in rules:
            if re.match(pattern, line, re.IGNORECASE if level < 6 else 0):
                # Article title is the identifier; the body stays in the excerpt.
                ref = re.match(r"^(?:Art(?:igo)?\.?\s*\d+[º°o]?(?:-[A-Z])?|§\s*\d+[º°o]?|Parágrafo único)", line, re.I)
                return level, ref[0] if ref else line[:180]
    if profile in {"technical", "petition", "long_document", "enterprise", "code", "api"}:
        if re.match(r"^\d+(?:\.\d+)*[.)]?\s+\D", line):
            prefix = line.split()[0].rstrip(".)")
            return min(6, prefix.count(".") + 1), line[:180]
        if profile == "petition" and re.match(r"^(?:DOS FATOS|DO DIREITO|DOS PEDIDOS|DA TUTELA|DA COMPETÊNCIA|QUALIFICAÇÃO|PRELIMINARES|EXCELENTÍSSIMO)", line, re.I):
            return 1, line[:180]
    return None


def _sections(content, profile, hierarchy):
    buffer = []
    start = 1
    for number, line in enumerate(content.splitlines(), 1):
        heading = _heading(line.strip(), profile)
        if heading:
            if buffer and "\n".join(buffer).strip():
                yield " > ".join(hierarchy.values()), start, "\n".join(buffer)
            level, title = heading
            for key in list(hierarchy):
                if key >= level:
                    del hierarchy[key]
            hierarchy[level] = title[:180]
            buffer, start = [], number
        buffer.append(line)
    if buffer and "\n".join(buffer).strip():
        yield " > ".join(hierarchy.values()), start, "\n".join(buffer)


def _split(content, size, overlap):
    """Prefer newline/sentence/word boundaries; hard-split only long tokens."""
    pos = 0
    while pos < len(content):
        end = min(len(content), pos + size)
        if end < len(content):
            cut = max(content.rfind("\n", pos + size//2, end),
                      content.rfind(". ", pos + size//2, end),
                      content.rfind(" ", pos + size//2, end))
            if cut > pos:
                end = cut + 1
        excerpt = content[pos:end].strip()
        if excerpt:
            yield pos, excerpt
        if end == len(content):
            break
        pos = max(pos + 1, end - overlap)


def _records(path, profile):
    if path.suffix.lower() in {".sqlite", ".db"}:
        if path.stat().st_size > MAX_BINARY_BYTES:
            raise ConfigurationError("SQLite snapshot exceeds the size limit.")
        if Path(str(path) + "-wal").exists() or Path(str(path) + "-journal").exists():
            raise ConfigurationError("Use a checkpointed, standalone SQLite snapshot.")
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            tables = db.execute("SELECT name FROM pragma_table_list WHERE schema='main' AND type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
            for (table,) in tables:
                quoted = '"' + table.replace('"', '""') + '"'
                cursor = db.execute(f"SELECT * FROM {quoted} LIMIT {MAX_ROWS + 1}")
                columns = [col[0] for col in cursor.description]
                for i, row in enumerate(cursor, 1):
                    yield f"table {table} row {i}", dict(zip(columns, row))
        return
    if path.stat().st_size > MAX_BYTES:
        raise ConfigurationError("Structured document exceeds the size limit.")
    with path.open(encoding="utf-8", newline="") as stream:
        if path.suffix.lower() == ".csv":
            reader = csv.DictReader(stream)
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ConfigurationError("CSV headers are missing or duplicated.")
            for i, row in enumerate(reader, 2):
                if None in row or any(v is None for v in row.values()):
                    raise ConfigurationError("CSV row does not match its header.")
                yield f"CSV row {i}", row
        else:
            for i, line in enumerate(stream, 1):
                if line.strip():
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ConfigurationError("JSONL requires one object per line.")
                    if profile in SOCIAL and not isinstance(row.get("text"), str):
                        raise ConfigurationError("Social JSONL requires a text field.")
                    yield f"JSONL line {i}", row


def text_chunks(name,profile,unit,content,hierarchy):
    """Shared native, profile-aware chunking for local and managed text."""
    if profile in SOCIAL:
        for i,post in enumerate(re.split(r"\n\s*---\s*\n",content),1):
            if len(post)>4000:
                raise ConfigurationError("Social post exceeds the character limit; use one exported post per record.")
            yield Chunk(name,profile,"post",f"{unit} post {i}",post.strip())
        return
    size,overlap={"legal":(1200,100),"technical":(1200,140),"petition":(1400,120),
                  "long_document":(1600,160)}.get(profile,(800,100))
    for section,line,body in _sections(content,profile,hierarchy):
        for offset,excerpt in _split(body,size,overlap):
            yield Chunk(name,profile,section,f"{unit} line {line} char {offset}",excerpt)


def build_chunks(root: Path) -> list[Chunk]:
    access = assert_action("knowledge","graph","generate")
    result = []
    def add(chunk):
        if not re.search(r"\w", chunk.excerpt):
            return
        result.append(chunk)
        if len(result) > MAX_CHUNKS:
            raise ConfigurationError("Knowledge directory exceeds the chunk limit.")
    try:
        remote = load_documents()
        remote_available = bool(remote)
        remote = [doc for doc in remote if document_allowed(f"enterprise/{doc.source.provider}/{doc.source.alias}.md")]
        multimodal = load_media_documents()
        media_available = bool(multimodal)
        multimodal = [doc for doc in multimodal if document_allowed(f"multimodal/{doc.alias}.md")]
        managed=[]
        if access and os.getenv('STARTER_KNOWLEDGE_STUDIO','off')!='off':
            from .knowledge_studio.service import load_published
            managed=load_published(access)
        local = list(_files(root)) if root.exists() or not (remote_available or media_available or managed) else []
        if len(local) + len(remote) + len(multimodal) + len({c.document for c in managed}) > MAX_FILES:
            raise ConfigurationError("Combined knowledge exceeds the file limit.")
        for path, profile in local:
            name = path.relative_to(root).as_posix()
            if access:
                name = "local/" + name
            if path.suffix.lower() in {".csv", ".jsonl", ".sqlite", ".db"}:
                for count, (locator, row) in enumerate(_records(path, profile), 1):
                    if count > MAX_ROWS:
                        raise ConfigurationError("Structured file exceeds the record limit.")
                    # Keep one row/post intact; reject oversized records instead of silent truncation.
                    text = json.dumps(row, ensure_ascii=False, default=str)
                    if len(text) > 4000:
                        raise ConfigurationError("A structured record exceeds the character limit.")
                    add(Chunk(name, profile, locator, locator, text))
                continue
            hierarchy = {}
            for unit, content in _text_units(path):
                for chunk in text_chunks(name,profile,unit,content,hierarchy):
                    add(chunk)
        for chunk in managed:
            add(chunk)
        for doc in remote:
            name = f"enterprise/{doc.source.provider}/{doc.source.alias}.md"
            for section, line, body in _sections(doc.text, doc.profile, {}):
                for offset, excerpt in _split(body, 1200, 120):
                    add(Chunk(name, doc.profile, section, f"normalized text line {line} char {offset}", excerpt, doc.source))
        for doc in multimodal:
            name = f"multimodal/{doc.alias}.md"
            for unit in doc.units:
                if unit.media.kind == "table":
                    add(Chunk(name, doc.profile, unit.locator, unit.locator, unit.text, media=unit.media))
                    continue
                for section, line, body in _sections(unit.text, doc.profile, {}):
                    for offset, excerpt in _split(body, 1200, 120):
                        add(Chunk(name, doc.profile, section, f"{unit.locator} line {line} char {offset}", excerpt, media=unit.media))
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Knowledge file could not be parsed; check its format and limits.") from None
    return result
