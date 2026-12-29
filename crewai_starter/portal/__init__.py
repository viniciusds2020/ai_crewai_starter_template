"""Opt-in SaaS single-origin client portal; APIs remain the authorization boundary."""
from pathlib import Path
import os
from fastapi import HTTPException
from fastapi.responses import Response
from ..governance.policy import enabled, saas_enabled, identity

ROOT = Path(__file__).parent
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}
ASSETS = {"index.html": "text/html", "portal.css": "text/css", "portal.js": "text/javascript", "workflow.js": "text/javascript", "marketplace.js": "text/javascript", "service-studio.js": "text/javascript", "agent-studio.js": "text/javascript", "knowledge-studio.js": "text/javascript", "workflow-designer.js": "text/javascript", "conversation-studio.js": "text/javascript", "integration-studio.js": "text/javascript", "sandbox.js": "text/javascript", "supervisor.js": "text/javascript", "process-intelligence.js": "text/javascript", "enterprise-pilot.js": "text/javascript"}


def available():
    if os.getenv("STARTER_PORTAL", "off") != "on":
        raise HTTPException(404, detail="Portal disabled.")
    if not enabled() or not saas_enabled():
        raise HTTPException(503, detail="Portal requires enforced SaaS governance.")


def asset(name):
    available()
    if name not in ASSETS:
        raise HTTPException(404, detail="Asset unavailable.")
    return Response((ROOT / name).read_bytes(), media_type=ASSETS[name], headers=HEADERS)


def session():
    available()
    info = identity()
    if info["mode"] != "enforced":
        raise HTTPException(403, detail="Portal identity unavailable.")
    return {"identity": info, "mode": "saas", "command_center": os.getenv("STARTER_COMMAND_CENTER","off")=="on",
            "service_studio": os.getenv("STARTER_WORKFLOW_BUILDER","off")=="on",
            "agent_studio": os.getenv("STARTER_AGENT_STUDIO","off")=="on",
            "knowledge_studio": os.getenv("STARTER_KNOWLEDGE_STUDIO","off")=="on",
            "workflow_designer": os.getenv("STARTER_WORKFLOW_DESIGNER","off")=="on",
            "conversation_studio": os.getenv("STARTER_CONVERSATION_STUDIO","off")=="on",
            "integration_studio": os.getenv("STARTER_INTEGRATION_STUDIO","off")=="on",
            "sandbox": os.getenv("STARTER_AUTOMATION_SANDBOX","off")=="on",
            "supervisor": os.getenv("STARTER_MULTI_AGENT_SUPERVISOR","off")=="on",
            "process_intelligence": os.getenv("STARTER_PROCESS_INTELLIGENCE","off")=="on",
            "enterprise_pilot": os.getenv("STARTER_ENTERPRISE_PILOT","off")=="on"}
