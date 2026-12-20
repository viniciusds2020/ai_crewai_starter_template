"""Opt-in, metadata-only OTLP traces; no prompts, outputs, credentials or session IDs."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import json
import logging
import math
import os
import sys
from pathlib import Path
from secrets import token_hex
from time import time_ns, perf_counter
import httpx
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
_current = ContextVar("starter_trace", default=None)
_usage = ContextVar("starter_usage", default=None)


@contextmanager
def collect_usage():
    totals = {"reports": 0, "incomplete": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    token = _usage.set(totals)
    try:
        yield totals
    finally:
        _usage.reset(token)


def _attr(key, value):
    if isinstance(value, bool):
        kind = "boolValue"
    elif isinstance(value, int):
        kind, value = "intValue", str(value)
    elif isinstance(value, float):
        kind = "doubleValue"
    else:
        kind = "stringValue"
    return {"key": key, "value": {kind: value}}


@dataclass
class Trace:
    trace_id: str = field(default_factory=lambda: token_hex(16))
    root_id: str = field(default_factory=lambda: token_hex(8))
    spans: list = field(default_factory=list)

    def add(self, name, started, status, attrs, *, root=False):
        self.spans.append({
            "traceId": self.trace_id, "spanId": self.root_id if root else token_hex(8),
            **({} if root else {"parentSpanId": self.root_id}),
            "name": name, "kind": 1, "startTimeUnixNano": str(started),
            "endTimeUnixNano": str(time_ns()), "status": {"code": 1 if status == "ok" else 2},
            "attributes": [_attr(k, v) for k, v in attrs.items()] + [
                _attr("langfuse.observation.metadata." + k, str(v))
                for k, v in attrs.items() if k.startswith("starter.")
            ],
        })


def _enabled():
    from .governance.policy import enabled
    if enabled():
        return False
    load_dotenv(Path.cwd() / ".env", override=False)
    return os.getenv("STARTER_TELEMETRY", "false").lower() == "true"


def _export(trace):
    # JSON OTLP is supported by Langfuse v4. Never use the deprecated ingestion API.
    payload = {"resourceSpans": [{
        "resource": {"attributes": [_attr("service.name", "crewai-starter")]},
        "scopeSpans": [{"scope": {"name": "crewai-starter"}, "spans": trace.spans}],
    }]}
    host = os.getenv("LANGFUSE_BASE_URL", "").rstrip("/")
    public = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    secret = os.getenv("LANGFUSE_SECRET_KEY", "")
    if not (host and public and secret):
        return
    try:
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            response = client.post(host + "/api/public/otel/v1/traces", json=payload,
                                   auth=(public, secret), headers={"x-langfuse-ingestion-version": "4"})
            response.raise_for_status()
            if response.json().get("partialSuccess", {}).get("rejectedSpans", 0) not in (0, "0"):
                logger.warning("Langfuse rejected trace spans.")
    except Exception:
        logger.warning("Langfuse trace export failed.")


@contextmanager
def observe(name, **attrs):
    trace = _current.get()
    if trace is None:
        yield attrs
        return
    started, timer = time_ns(), perf_counter()
    status = "ok"
    try:
        yield attrs
    except BaseException:
        status = "error"
        raise
    finally:
        attrs["starter.latency_ms"] = round((perf_counter() - timer) * 1000, 2)
        trace.add(name, started, status, attrs)


def _traced(function, root_name):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not _enabled():
            return function(*args, **kwargs)
        trace = Trace()
        token = _current.set(trace)
        started, timer = time_ns(), perf_counter()
        status = "ok"
        attrs = {"langfuse.observation.type": "chain"}
        try:
            return function(*args, **kwargs)
        except BaseException:
            status = "error"
            raise
        finally:
            attrs["starter.latency_ms"] = round((perf_counter() - timer) * 1000, 2)
            trace.add(root_name, started, status, attrs, root=True)
            _current.reset(token)
            _export(trace)
            summary = {"event": "starter_flow", "trace_id": trace.trace_id, "status": status,
                       "latency_ms": attrs["starter.latency_ms"],
                       "attempts": sum(span["name"] == "crew-attempt" for span in trace.spans)}
            for metric in ("prompt_tokens", "completion_tokens", "total_tokens", "estimated_cost_usd"):
                key = "starter." + metric
                values = [a["value"] for span in trace.spans for a in span["attributes"] if a["key"] == key]
                if values:
                    summary[metric] = sum(float(v["doubleValue"]) if "doubleValue" in v else int(v["intValue"]) for v in values)
            print(json.dumps(summary), file=sys.stderr)
    return wrapper


def traced_flow(function):
    return _traced(function, "article-flow")


def traced_operation(name):
    return lambda function: _traced(function, name)


def record_usage(attrs, usage):
    """CrewAI aggregate counts; estimate cost only with operator-provided rates."""
    counts = {}
    for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = getattr(usage, name, None)
        if type(value) is int and value >= 0:
            counts[name] = value
            attrs["starter." + name] = value
    totals = _usage.get()
    if totals is not None:
        totals["reports"] += 1
        if not {"prompt_tokens", "completion_tokens", "total_tokens"} <= counts.keys():
            totals["incomplete"] += 1
        else:
            for name in counts:
                totals[name] += counts[name]
    if "prompt_tokens" in counts and "completion_tokens" in counts:
        try:
            rates = [float(os.environ[key]) for key in ("STARTER_INPUT_USD_PER_MTOK", "STARTER_OUTPUT_USD_PER_MTOK")]
            if all(math.isfinite(rate) and rate >= 0 for rate in rates):
                attrs["starter.estimated_cost_usd"] = round(
                    (counts["prompt_tokens"] * rates[0] + counts["completion_tokens"] * rates[1]) / 1_000_000, 9)
        except (KeyError, ValueError):
            pass
