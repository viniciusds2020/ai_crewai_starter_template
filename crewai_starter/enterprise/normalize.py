"""Deterministic parsing; never execute code, resolve OpenAPI refs or fetch URLs."""
import ast
import json
from html.parser import HTMLParser
import yaml

class _HTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if not self.hidden:
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                self.parts.append("\n" + "#" * int(tag[1]) + " ")
            elif tag in {"p", "br", "div", "li", "tr", "pre"}:
                self.parts.append("\n")
            elif tag in {"td", "th"}:
                self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def html_text(value):
    parser = _HTML()
    parser.feed(value)
    return "".join(parser.parts).strip()

def adf_text(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    parts = [adf_text(c) for c in value.get("content", [])]
    if value.get("type") == "text":
        return str(value.get("text", ""))
    if value.get("type") == "heading":
        return "## " + "".join(parts) + "\n"
    if value.get("type") in {"paragraph", "listItem", "hardBreak"}:
        return "".join(parts) + "\n"
    return "\n".join(parts)

def sharepoint_text(value):
    if isinstance(value, dict):
        if isinstance(value.get("innerHtml"), str):
            return html_text(value["innerHtml"])
        return "\n".join(sharepoint_text(v) for v in value.values() if isinstance(v, (dict, list)))
    if isinstance(value, list):
        return "\n".join(sharepoint_text(v) for v in value)
    return ""

def normalize_file(text, path, profile):
    if profile == "api":
        spec = json.loads(text) if path.lower().endswith(".json") else yaml.safe_load(text)
        if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict) or not (
            "openapi" in spec or "swagger" in spec):
            raise ValueError("invalid API description")
        parts = ["# " + str(spec.get("info", {}).get("title", "OpenAPI"))]
        for route, operations in spec["paths"].items():
            for method, operation in operations.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options", "trace"}:
                    continue
                if not isinstance(operation, dict):
                    raise ValueError("invalid operation")
                parts.append(f"## {method.upper()} {route}")
                for field in ("operationId", "summary", "description"):
                    if isinstance(operation.get(field), str):
                        parts.append(operation[field])
                for parameter in operations.get("parameters", []) + operation.get("parameters", []):
                    if isinstance(parameter, dict) and isinstance(parameter.get("name"), str):
                        parts.append(f"Parameter: {parameter['name']} ({parameter.get('in', '')})")
                parts.append("Responses: " + ", ".join(str(k) for k in operation.get("responses", {})))
        if len(parts) == 1:
            raise ValueError("empty API description")
        return "\n".join(parts)
    if profile == "code" and path.lower().endswith(".py"):
        tree = ast.parse(text)
        lines = text.splitlines()
        starts = {min([n.lineno] + [d.lineno for d in n.decorator_list]): n.name
                  for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        parts = ["# " + path]
        for i, line in enumerate(lines, 1):
            if i in starts:
                parts.append(f"## {starts[i]} (source line {i})")
            parts.append(f"{i}: {line}")
        return "\n".join(parts)
    return text
