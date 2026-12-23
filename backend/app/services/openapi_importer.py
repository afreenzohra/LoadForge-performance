"""Parse OpenAPI 3.x / Swagger 2.0 (JSON or YAML) into selectable endpoints for load testing."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.security import TargetNotAllowed, validate_target_url

METHODS = ("get", "post", "put", "patch", "delete")
MAX_SPEC_BYTES = 5_000_000


class SpecError(ValueError):
    pass


def fetch_spec(url: str, allow_private: bool) -> str:
    """Download a spec with SSRF validation, no redirects and a size cap."""
    try:
        validate_target_url(url, allowed_schemes=("http", "https"), allow_private=allow_private)
    except TargetNotAllowed as exc:
        raise SpecError(str(exc)) from exc
    try:
        with httpx.Client(timeout=15, follow_redirects=False) as c, c.stream("GET", url) as r:
            if r.status_code != 200:
                raise SpecError(f"Spec URL returned HTTP {r.status_code}")
            data = b""
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_SPEC_BYTES:
                    raise SpecError("Spec is larger than 5 MB")
            return data.decode("utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise SpecError(f"Could not download spec: {exc}") from exc


def _resolve(spec: dict, node: Any, depth: int = 0) -> Any:
    if isinstance(node, dict) and "$ref" in node and depth < 8:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            return {}
        cur: Any = spec
        for part in ref[2:].split("/"):
            cur = cur.get(part.replace("~1", "/").replace("~0", "~"), {}) if isinstance(cur, dict) else {}
        return _resolve(spec, cur, depth + 1)
    return node


def example_from_schema(spec: dict, schema: Any, depth: int = 0) -> Any:
    schema = _resolve(spec, schema) or {}
    if depth > 5 or not isinstance(schema, dict):
        return None
    for key in ("example", "default"):
        if key in schema:
            return schema[key]
    if schema.get("enum"):
        return schema["enum"][0]
    for comb in ("allOf",):
        if comb in schema:
            merged: dict = {}
            for sub in schema[comb]:
                v = example_from_schema(spec, sub, depth + 1)
                if isinstance(v, dict):
                    merged.update(v)
            return merged
    for comb in ("oneOf", "anyOf"):
        if schema.get(comb):
            return example_from_schema(spec, schema[comb][0], depth + 1)
    t = schema.get("type")
    if t == "object" or "properties" in schema:
        return {k: example_from_schema(spec, v, depth + 1) for k, v in (schema.get("properties") or {}).items()}
    if t == "array":
        return [example_from_schema(spec, schema.get("items", {}), depth + 1)]
    fmt = schema.get("format")
    if t == "integer":
        return schema.get("minimum", 1)
    if t == "number":
        return schema.get("minimum", 1.0)
    if t == "boolean":
        return True
    if fmt == "date-time":
        return "2025-01-01T00:00:00Z"
    if fmt == "date":
        return "2025-01-01"
    if fmt == "email":
        return "qa@example.com"
    if fmt == "uuid":
        return "123e4567-e89b-12d3-a456-426614174000"
    return "string"


def _param_value(spec: dict, p: dict) -> str:
    schema = p.get("schema") or p
    val = p.get("example", example_from_schema(spec, schema))
    return str(val if val is not None else 1)


def _base_url(spec: dict) -> str:
    if "servers" in spec and spec["servers"]:
        s = spec["servers"][0]
        url = s.get("url", "")
        for name, var in (s.get("variables") or {}).items():
            url = url.replace("{" + name + "}", str(var.get("default", "")))
        return url
    if "host" in spec:  # swagger 2
        scheme = (spec.get("schemes") or ["https"])[0]
        return f"{scheme}://{spec['host']}{spec.get('basePath', '')}".rstrip("/")
    return ""


def parse_openapi(text: str) -> dict[str, Any]:
    try:
        spec = json.loads(text)
    except json.JSONDecodeError:
        try:
            import yaml
            spec = yaml.safe_load(text)  # safe_load: no arbitrary object construction
        except Exception as exc:
            raise SpecError(f"Spec is neither valid JSON nor valid YAML: {str(exc)[:200]}") from exc
    if not isinstance(spec, dict) or not ("openapi" in spec or "swagger" in spec) or "paths" not in spec:
        raise SpecError("Not an OpenAPI/Swagger document (missing 'openapi'/'swagger' or 'paths')")
    endpoints = []
    for path, item in (spec.get("paths") or {}).items():
        item = _resolve(spec, item)
        if not isinstance(item, dict):
            continue
        shared = item.get("parameters", [])
        for m in METHODS:
            op = item.get(m)
            if not isinstance(op, dict):
                continue
            params = [_resolve(spec, p) for p in shared + op.get("parameters", [])]
            url_path = path
            query = []
            headers: dict[str, str] = {}
            for p in params:
                if not isinstance(p, dict):
                    continue
                if p.get("in") == "path":
                    url_path = url_path.replace("{" + p.get("name", "") + "}", _param_value(spec, p))
                elif p.get("in") == "query" and p.get("required"):
                    query.append(f"{p['name']}={_param_value(spec, p)}")
                elif p.get("in") == "header" and p.get("required") and p.get("name", "").lower() not in ("authorization", "content-type"):
                    headers[p["name"]] = _param_value(spec, p)
            url_path = re.sub(r"\{[^}]+\}", "1", url_path)
            if query:
                url_path += "?" + "&".join(query)
            body = None
            rb = _resolve(spec, op.get("requestBody")) if op.get("requestBody") else None
            if rb:
                js = (rb.get("content") or {}).get("application/json")
                if js:
                    ex = js.get("example")
                    if ex is None and js.get("examples"):
                        ex = next(iter(js["examples"].values())).get("value")
                    body = json.dumps(ex if ex is not None else example_from_schema(spec, js.get("schema", {})))
            else:
                for p in params:
                    if isinstance(p, dict) and p.get("in") == "body":  # swagger 2
                        body = json.dumps(example_from_schema(spec, p.get("schema", {})))
            if body is not None:
                headers["Content-Type"] = "application/json"
            ok = sorted(c for c in (op.get("responses") or {}) if str(c).startswith("2"))
            endpoints.append({
                "id": f"{m.upper()} {path}", "name": f"{m.upper()} {path}", "method": m.upper(), "path": url_path,
                "template_path": path, "summary": op.get("summary") or "", "description": (op.get("description") or "")[:500],
                "tags": op.get("tags", []), "headers": headers, "body": body, "expected_status": int(ok[0]) if ok and ok[0].isdigit() else None,
                "requires_auth": bool(op.get("security") or spec.get("security")), "deprecated": bool(op.get("deprecated")),
            })
    info = spec.get("info", {})
    return {"title": info.get("title", "API"), "version": info.get("version", ""), "description": (info.get("description") or "")[:500],
            "base_url": _base_url(spec), "spec_version": spec.get("openapi") or spec.get("swagger"), "endpoints": endpoints}
