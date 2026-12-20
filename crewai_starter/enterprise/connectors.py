"""Read-only, explicit resource connectors. Configuration is not a caller input."""
import base64

import os
from pathlib import Path
from hashlib import sha256
from urllib.parse import quote, urlsplit
import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from .contracts import Document, SourceRef, Provider, EnterpriseProfile, MAX_DOCUMENTS, MAX_TEXT
from .normalize import html_text, adf_text, sharepoint_text, normalize_file
from ..settings import ConfigurationError

MAX_RESPONSE = 2 * 1024 * 1024
class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alias: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    profile: EnterpriseProfile = "enterprise"
    id: str = Field(min_length=1, max_length=1024)
    project: str | None = Field(default=None, max_length=256)
    ref: str | None = Field(default=None, max_length=256)

class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Provider
    base_url: str | None = Field(default=None, max_length=1024)
    token_env: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")
    username_env: str | None = Field(default=None, pattern=r"^[A-Z_][A-Z0-9_]*$")
    auth: Literal["bearer", "basic", "private_token"] | None = None
    resources: list[Resource] = Field(min_length=1, max_length=MAX_DOCUMENTS)

class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[Source] = Field(max_length=MAX_DOCUMENTS)

def read_config(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("config limit")
        config = Config.model_validate(yaml.safe_load(raw))
        aliases = [r.alias for s in config.sources for r in s.resources]
        if len(aliases) > MAX_DOCUMENTS or len(aliases) != len(set(aliases)):
            raise ValueError("resource list")
        for source in config.sources:
            if source.provider == "local":
                if any((source.base_url, source.token_env, source.username_env, source.auth)):
                    raise ValueError("local config")
            else:
                parsed = urlsplit(source.base_url or "")
                if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                    or parsed.password is not None or parsed.query or parsed.fragment
                    or any(c in (source.base_url or "") for c in ("\\", "\n", "\r", " ", "%"))
                    or any(p in {".", ".."} for p in parsed.path.split("/")) or not source.token_env):
                    raise ValueError("source base")
        return config
    except Exception:
        raise ConfigurationError("Enterprise config is invalid; check source allowlist and limits.") from None

def _segment(value):
    if not value or value in {".", ".."} or any(ord(c) < 32 for c in value):
        raise ValueError("invalid resource")
    return quote(value, safe="")

def _path(value):
    return "/".join(_segment(p) for p in value.split("/"))

def _headers(source):
    token = os.getenv(source.token_env or "", "")
    if not token:
        raise ValueError("missing token")
    mode = source.auth or {"gitlab":"private_token","azure_devops":"basic"}.get(source.provider, "bearer")
    if mode == "private_token":
        return {"PRIVATE-TOKEN": token}
    if mode == "basic":
        user = os.getenv(source.username_env or "", "")
        if source.provider != "azure_devops" and not user:
            raise ValueError("missing username")
        return {"Authorization": "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()}
    return {"Authorization": "Bearer " + token}

def _get(client, url, params, headers):
    with client.stream("GET", url, params=params, headers={**headers, "Accept":"application/json"}) as response:
        response.raise_for_status()
        raw = bytearray()
        for block in response.iter_bytes(chunk_size=65536):
            raw.extend(block)
            if len(raw) > MAX_RESPONSE:
                raise ValueError("response limit")
        import json
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("object required")
        return result

def _decode(data):
    if data.get("encoding") != "base64":
        raise ValueError("invalid encoding")
    raw = base64.b64decode("".join(data["content"].split()), validate=True)
    if len(raw) > MAX_TEXT:
        raise ValueError("file limit")
    return raw.decode("utf-8")

def fetch(source, resource, root, client):
    p, r = source.provider, resource
    title, revision, modified, url = r.id, None, None, None
    if p == "local":
        relative = Path(r.id)
        if relative.is_absolute() or any(x in {".",".."} for x in relative.parts):
            raise ValueError("local path")
        root = root.resolve()
        path = root / relative
        if any((root.joinpath(*relative.parts[:i])).is_symlink() for i in range(1,len(relative.parts)+1)):
            raise ValueError("local symlink")
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise ValueError("local file")
        with path.open("rb") as stream:
            raw = stream.read(MAX_TEXT+1)
        if len(raw) > MAX_TEXT:
            raise ValueError("file limit")
        revision = sha256(raw).hexdigest()
        text = normalize_file(raw.decode("utf-8"), r.id, r.profile)
    else:
        base = source.base_url.rstrip("/")
        headers = _headers(source)
        params = {}
        if p == "sharepoint":
            endpoint = f"/v1.0/sites/{_segment(r.project)}/pages/{_segment(r.id)}/microsoft.graph.sitePage"
            params = {"$expand":"canvasLayout"}
        elif p == "confluence":
            endpoint = f"/wiki/api/v2/pages/{_segment(r.id)}"
            params = {"body-format":"storage"}
        elif p == "jira":
            endpoint = f"/rest/api/3/issue/{_segment(r.id)}"
            params = {"fields":"summary,description,updated,status"}
        elif p == "azure_devops":
            org, project = r.project.split("/", 1)
            endpoint = f"/{_segment(org)}/{_segment(project)}/_apis/wit/workitems/{_segment(r.id)}"
            params = {"api-version":"7.1","fields":"System.Title,System.Description,System.ChangedDate,System.State"}
        elif p == "github":
            owner, repo = r.project.split("/", 1)
            endpoint = f"/repos/{_segment(owner)}/{_segment(repo)}/contents/{_path(r.id)}"
            if not r.ref:
                raise ValueError("explicit ref required")
            params = {"ref":r.ref}
        else:
            endpoint = f"/api/v4/projects/{_segment(r.project)}/repository/files/{_segment(r.id)}"
            if not r.ref:
                raise ValueError("explicit ref required")
            params = {"ref":r.ref}
        url = base + endpoint
        data = _get(client, url, params, headers)
        if p == "sharepoint":
            title = data["title"]
            text = sharepoint_text(data["canvasLayout"])
            revision, modified = data.get("eTag"), data.get("lastModifiedDateTime")
        elif p == "confluence":
            title = data["title"]
            text = html_text(data["body"]["storage"]["value"])
            version = data.get("version", {})
            revision, modified = version.get("number"), version.get("createdAt")
        elif p == "jira":
            fields = data["fields"]
            title = fields["summary"]
            text = adf_text(fields.get("description"))
            text += "\nStatus: " + fields.get("status", {}).get("name", "")
            modified = fields.get("updated")
        elif p == "azure_devops":
            fields = data["fields"]
            title = fields["System.Title"]
            text = html_text(fields.get("System.Description", "")) + "\nState: " + fields.get("System.State", "")
            revision, modified = data.get("rev"), fields.get("System.ChangedDate")
        else:
            if p == "github" and data.get("type") != "file":
                raise ValueError("not file")
            text = normalize_file(_decode(data), r.id, r.profile)
            revision = data.get("sha" if p == "github" else "last_commit_id") or r.ref
    identity = "/".join(filter(None, [r.project, r.id]))
    if not text.strip():
        raise ValueError("empty document")
    return Document(source=SourceRef(provider=p, alias=r.alias, resource=identity, url=url,
                                     revision=str(revision) if revision is not None else None,
                                     modified=modified, requested_ref=r.ref),
                    title=title[:256], profile=r.profile, text="# " + title[:256] + "\n" + text)
