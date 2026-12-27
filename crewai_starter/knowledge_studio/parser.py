"""Parse bounded UTF-8 text and structured records using native chunk rules."""
import csv
import io
import json
import re
from pathlib import PurePosixPath
from ..chunking import Chunk,PROFILES,SOCIAL,MAX_BYTES,MAX_CHUNKS,MAX_ROWS,text_chunks
from ..settings import ConfigurationError

# Managed IDs are virtual resource identifiers, never filesystem paths.
def slot_parts(resource,tenant):
    prefix="local/studio/"+tenant+"/"
    if not resource.startswith(prefix):
        return None
    parts=resource[len(prefix):].split("/")
    if len(parts)!=2:return None
    profile,name=parts
    if profile not in PROFILES or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}",name) or ".." in name:
        return None
    suffix=PurePosixPath(name).suffix.lower()
    if suffix not in {".md",".txt",".csv",".jsonl"}:return None
    if suffix==".csv" and profile!="structured":return None
    if suffix==".jsonl" and profile not in SOCIAL|{"structured"}:return None
    return profile,suffix

def parse(resource,tenant,text):
    parts=slot_parts(resource,tenant)
    if not parts:raise ConfigurationError("Invalid managed resource.")
    if len(text.encode("utf-8"))>MAX_BYTES or "\x00" in text or not text.strip():
        raise ConfigurationError("Invalid or oversized document.")
    profile,suffix=parts
    chunks=[]
    def add(chunk):
        if re.search(r"\w",chunk.excerpt):chunks.append(chunk)
        if len(chunks)>MAX_CHUNKS:raise ConfigurationError("Document exceeds chunk limit.")
    if suffix==".csv":
        reader=csv.DictReader(io.StringIO(text,newline=""),strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or any(not x for x in reader.fieldnames):
            raise ConfigurationError("CSV headers are missing or duplicated.")
        records=((f"CSV row {i}",row) for i,row in enumerate(reader,2))
    elif suffix==".jsonl":
        records=((f"JSONL line {i}",json.loads(line)) for i,line in enumerate(text.splitlines(),1) if line.strip())
    else:
        for chunk in text_chunks(resource,profile,"text",text,{}):add(chunk)
        records=()
    for count,(locator,row) in enumerate(records,1):
        if count>MAX_ROWS or not isinstance(row,dict) or None in row or (suffix==".csv" and any(v is None for v in row.values())):
            raise ConfigurationError("Invalid or oversized structured record batch.")
        if profile in SOCIAL and not isinstance(row.get("text"),str):
            raise ConfigurationError("Social JSONL requires a text field.")
        excerpt=json.dumps(row,ensure_ascii=False)
        if len(excerpt)>4000:raise ConfigurationError("Structured record exceeds character limit.")
        add(Chunk(resource,profile,locator,locator,excerpt))
    if not chunks:raise ConfigurationError("No readable chunks.")
    return chunks
