"""Explicit local allowlist, atomic publication and freshness-checked loading."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field
from .contracts import (MediaRef, MediaUnit, MediaDocument, MediaSnapshot, MultimodalStatus,
                        MediaProfile, MAX_BINARY, MAX_FILES, MAX_UNITS, MAX_SNAPSHOT, MAX_TEXT)
from .extract import normalize_image, render_page, ocr, vision_caption, pdf_pages, table_rows, pdf_table_rows
from ..settings import ConfigurationError

class Entry(BaseModel):
    model_config=ConfigDict(extra="forbid")
    alias: str=Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    file: str=Field(min_length=1,max_length=512)
    profile: MediaProfile="multimodal"
    ocr_mode: Literal["auto","always","never"]="auto"
    language: str=Field(default="eng",pattern=r"^[a-z]{3}(\+[a-z]{3}){0,2}$")
    vision: bool=Field(default=False,strict=True)
    pdf_tables: bool=Field(default=False,strict=True)
    caption: str | None=Field(default=None,min_length=1,max_length=4000)

class Config(BaseModel):
    model_config=ConfigDict(extra="forbid")
    documents: list[Entry]=Field(max_length=MAX_FILES)

def read_config(path):
    try:
        with path.open("rb") as stream:
            raw=stream.read(65537)
        if len(raw)>65536:
            raise ValueError
        config=Config.model_validate(yaml.safe_load(raw))
        if len({d.alias for d in config.documents})!=len(config.documents):
            raise ValueError
        return config
    except Exception:
        raise ConfigurationError("Multimodal config invalid; check approved files and limits.") from None

def source_path(root, filename):
    relative=Path(filename)
    if relative.is_absolute() or not relative.parts or any(p in {".",".."} for p in relative.parts):
        raise ValueError("source path")
    root=root.resolve()
    path=root/relative
    if any(root.joinpath(*relative.parts[:i]).is_symlink() for i in range(1,len(relative.parts)+1)):
        raise ValueError("source symlink")
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError("source path")
    return path

def ingest(entry, root, *, transport=None):
    path=source_path(root,entry.file)
    suffix=path.suffix.lower()
    if entry.pdf_tables and suffix!=".pdf":
        raise ValueError("PDF table extraction only for PDF")
    with path.open("rb") as stream:
        raw=stream.read(MAX_BINARY+1)
    if not raw or len(raw)>MAX_BINARY:
        raise ValueError("binary limit")
    identity={"alias":entry.alias,"file":entry.file,"sha256":sha256(raw).hexdigest()}
    units=[]
    total=0
    def add(kind,method,locator,text,**metadata):
        nonlocal total
        total+=len(text.encode())
        if total>MAX_TEXT or len(units)>=MAX_UNITS:
            raise ValueError("extraction limit")
        units.append(MediaUnit(media=MediaRef(**identity,kind=kind,method=method,**metadata),
                               locator=locator,text=text))
    with tempfile.TemporaryDirectory(prefix="starter-media-") as directory:
        temp=Path(directory)
        source=temp/("source"+suffix)
        source.write_bytes(raw)
        def visual(image, prefix, *, page=None, do_ocr=True):
            normalized=temp/"normalized.png"
            size=normalize_image(image,normalized)
            initial=len(units)
            if do_ocr:
                for block,text,bbox,confidence in ocr(normalized,size,entry.language,temp):
                    add("ocr","tesseract:"+entry.language,prefix+" "+block,text,
                        page=page,bbox=bbox,image_size=size,confidence=confidence)
            if entry.vision:
                text,model=vision_caption(normalized,transport=transport)
                add("vision_caption","ollama:"+model,prefix+" visual description",
                    "[Generated visual description; verify against original]\n"+text,page=page,image_size=size)
            return len(units)>initial
        if suffix in {".png",".jpg",".jpeg",".tif",".tiff"}:
            visual(source,"image",do_ocr=entry.ocr_mode!="never")
        elif suffix==".pdf":
            for number,text in pdf_pages(source):
                use_ocr=entry.ocr_mode=="always" or (entry.ocr_mode=="auto" and sum(c.isalnum() for c in text)<30)
                initial=len(units)
                if not use_ocr and text.strip():
                    add("native_text","pypdf",f"page {number}",text,page=number)
                if use_ocr or entry.vision:
                    image=temp/"page.png"
                    image.unlink(missing_ok=True)
                    render_page(source,number,image)
                    visual(image,f"page {number}",page=number,do_ocr=use_ocr)
                # A blank page is not silently dropped. Explicitly review or
                # remove it from the approved copy before ingestion.
                if len(units)==initial:
                    raise ValueError("page without readable evidence")
            if entry.pdf_tables:
                for page,table,row,text,bbox,size in pdf_table_rows(source):
                    add("table","pdfplumber",f"page {page} table {table} row {row}",text,
                        page=page,table=table,row=row,pdf_bbox=bbox,pdf_page_size=size)
        elif suffix in {".xlsx",".csv",".docx"}:
            if entry.vision or entry.ocr_mode!="auto":
                raise ValueError("visual options not applicable to tables")
            for sheet,table,row,text in table_rows(source):
                locator=f"sheet {sheet} row {row}" if sheet is not None else f"table {table} row {row}"
                add("table",{"xlsx":"openpyxl","csv":"csv","docx":"python-docx"}[suffix[1:]],
                    locator,text,sheet=sheet,table=table,row=row)
        else:
            raise ValueError("unsupported format")
        if entry.caption and entry.caption.strip():
            add("operator_caption","curated","operator caption",entry.caption.strip())
    return MediaDocument(alias=entry.alias,profile=entry.profile,units=units)

def _path():
    value=os.getenv("STARTER_MULTIMODAL_SNAPSHOT","").strip()
    return Path(value) if value else None

def _age_limit():
    try:
        value=int(os.getenv("STARTER_MULTIMODAL_MAX_AGE_SECONDS","86400"))
        if not 60<=value<=2592000:
            raise ValueError
        return value
    except ValueError:
        raise ConfigurationError("Invalid multimodal snapshot freshness limit.") from None

def _read(path):
    try:
        with path.open("rb") as stream:
            raw=stream.read(MAX_SNAPSHOT+1)
        if len(raw)>MAX_SNAPSHOT:
            raise ValueError
        snapshot=MediaSnapshot.model_validate_json(raw)
        if (datetime.now(timezone.utc)-snapshot.created_at).total_seconds() < -60:
            raise ValueError
        return snapshot
    except Exception:
        raise ConfigurationError("Multimodal snapshot unavailable or invalid; run operator sync.") from None

def _expired(snapshot):
    return (datetime.now(timezone.utc)-snapshot.created_at).total_seconds()>_age_limit()

def load_documents():
    path=_path()
    if path is None:
        return []
    snapshot=_read(path)
    if _expired(snapshot):
        raise ConfigurationError("Multimodal snapshot expired; run operator sync.")
    return snapshot.documents

def status():
    from ..governance.policy import assert_action
    assert_action("status_global","ingest")
    load_dotenv(Path.cwd()/".env",override=False)
    path=_path()
    if path is None:
        return MultimodalStatus(state="disabled")
    try:
        snapshot=_read(path)
        modalities=Counter(unit.media.kind for doc in snapshot.documents for unit in doc.units)
        return MultimodalStatus(state="expired" if _expired(snapshot) else "ready",created_at=snapshot.created_at,
                                documents=len(snapshot.documents),units=sum(modalities.values()),modalities=dict(modalities))
    except ConfigurationError:
        return MultimodalStatus(state="unavailable")

def sync(config_path: Path, output_path: Path, *, transport=None):
    from ..governance.policy import assert_action
    access=assert_action("ingest")
    config=read_config(config_path)
    if access and any(entry.vision for entry in config.documents):
        raise ConfigurationError("Vision model ingestion is disabled in governed mode.")
    documents=[]
    for entry in config.documents:
        try:
            if output_path.resolve() in {config_path.resolve(),source_path(config_path.parent,entry.file).resolve()}:
                raise ValueError("output overlaps input")
            documents.append(ingest(entry,config_path.parent,transport=transport))
            if sum(len(d.units) for d in documents)>MAX_UNITS:
                raise ValueError("unit limit")
        except Exception:
            raise ConfigurationError(f"Multimodal ingestion failed for approved alias {entry.alias}; snapshot unchanged. Check format, limits and optional OCR/vision dependencies.") from None
    if output_path.resolve()==config_path.resolve():
        raise ConfigurationError("Multimodal output must not overwrite the config.")
    snapshot=MediaSnapshot(created_at=datetime.now(timezone.utc),documents=documents)
    data=snapshot.model_dump_json().encode()
    if len(data)>MAX_SNAPSHOT:
        raise ConfigurationError("Multimodal snapshot exceeds size limit; snapshot unchanged.")
    temp=None
    try:
        output_path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with tempfile.NamedTemporaryFile(dir=output_path.parent,delete=False) as stream:
            temp=Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,output_path)
    except OSError:
        raise ConfigurationError("Multimodal snapshot could not be published.") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return snapshot
