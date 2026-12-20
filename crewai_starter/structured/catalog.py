"""Load an operator-owned catalog; never accept source paths from API/MCP callers."""
from pathlib import Path
import os
import json
import yaml
from dotenv import load_dotenv
from .contracts import CatalogSpec, ColumnInfo, TableInfo
from ..settings import ConfigurationError

MAX_CONFIG = 64 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_MANIFEST = 8 * 1024 * 1024


def safe_path(root: Path, value: str, max_bytes=MAX_FILE):
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ConfigurationError("Catalog file paths must remain inside the catalog directory.")
    target = root / path
    for component in [target, *target.parents]:
        if component == root:
            break
        if component.is_symlink():
            raise ConfigurationError("Symlinked data sources are not allowed.")
    if not target.is_file() or target.stat().st_size > max_bytes or not target.resolve().is_relative_to(root):
        raise ConfigurationError("Catalog source missing or exceeds size limit.")
    return target


def read_catalog(path: Path | None = None):
    load_dotenv(Path.cwd() / ".env", override=False)
    path = path or Path(os.getenv("STARTER_DATA_CATALOG", "data/catalog.yaml"))
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_CONFIG:
            raise ConfigurationError("Structured catalog is missing or invalid.")
        return path.resolve().parent, CatalogSpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Structured catalog is missing or invalid.") from None


def selected_tables(spec, names):
    lookup = {t.name.casefold():t for t in spec.tables}
    if names is None:
        return spec.tables
    if any(n.casefold() not in lookup for n in names):
        raise ConfigurationError("Requested table is not available in the catalog.")
    return [lookup[n.casefold()] for n in names]


def dbt_metadata(root, spec):
    """Descriptions and lineage only; never compile, run or expose dbt SQL."""
    if not spec.dbt_manifest:
        return {}
    try:
        path = safe_path(root,spec.dbt_manifest,MAX_MANIFEST)
        nodes = json.loads(path.read_text(encoding="utf-8"))["nodes"]
        if not isinstance(nodes,dict):
            raise ValueError()
        return {t.dbt_model:nodes[t.dbt_model] for t in spec.tables
                if t.dbt_model and t.dbt_model in nodes and t.dbt_model.startswith("model.")
                and isinstance(nodes[t.dbt_model],dict)}
    except Exception:
        raise ConfigurationError("Invalid dbt manifest.") from None


def table_info(spec, rows, metadata, approved_models):
    node = metadata.get(spec.dbt_model,{})
    columns = node.get("columns",{})
    if not isinstance(columns,dict):
        columns = {}
    def description(name):
        entry = columns.get(name,{})
        return str(entry.get("description",""))[:500] if isinstance(entry,dict) else ""
    deps = node.get("depends_on",{})
    deps = deps.get("nodes",[]) if isinstance(deps,dict) else []
    if not isinstance(deps,list):
        deps = []
    return TableInfo(name=spec.name,kind=spec.kind,description=spec.description or str(node.get("description",""))[:500],
        columns=[ColumnInfo(name=k,type=v,description=description(k)) for k,v in spec.columns.items()],
        rows=rows,dbt_model=spec.dbt_model,depends_on=[d for d in deps if isinstance(d,str) and d in approved_models][:8])
