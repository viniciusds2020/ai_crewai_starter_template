"""Fixed vendor APIs; no generic URL, arbitrary method, redirects or retries."""
from base64 import urlsafe_b64encode
from email.message import EmailMessage
from email import policy
from html import escape
from urllib.parse import quote
import re
import json
import httpx
from .contracts import Destination, Proposal


class UncertainDelivery(RuntimeError):
    """The external action may have happened; never retry automatically."""


def request_for(dest: Destination, proposal: Proposal):
    p = proposal.payload
    if p.kind != dest.kind:
        raise ValueError("Destination kind mismatch.")
    headers = {}
    if p.kind == "gmail_draft":
        message = EmailMessage(policy=policy.SMTP)
        message["To"] = dest.recipient
        message["Subject"] = p.subject
        message.set_content(p.body)
        return "https://gmail.googleapis.com/gmail/v1/users/me/drafts", {
            "message": {"raw": urlsafe_b64encode(message.as_bytes()).decode("ascii")}}, headers
    if p.kind == "outlook_draft":
        return "https://graph.microsoft.com/v1.0/me/messages", {
            "subject": p.subject, "body": {"contentType": "Text", "content": p.body},
            "toRecipients": [{"emailAddress": {"address": dest.recipient}}]}, headers
    if p.kind == "teams_message":
        return ("https://graph.microsoft.com/v1.0/teams/" + quote(dest.team_id, safe="") +
                "/channels/" + quote(dest.channel_id, safe="") + "/messages",
                {"body": {"contentType": "text", "content": p.body}}, headers)
    if p.kind == "hubspot_task":
        return "https://api.hubapi.com/crm/v3/objects/tasks", {"properties": {
            "hs_timestamp": p.due_at.isoformat(), "hs_task_subject": p.subject,
            "hs_task_body": escape(p.body), "hs_task_status": "NOT_STARTED", "hs_task_type": "TODO",
            "hubspot_owner_id": dest.hubspot_owner}}, headers
    if p.kind == "odoo_order_count":
        return dest.odoo_origin + "/json/2/sale.order/search_count", {
            "domain": [["state", "=", p.state]]}, {"X-Odoo-Database": dest.odoo_database}
    raise ValueError("Unsupported operation.")


def dispatch(dest, proposal, token, *, transport=None):
    if dest.kind=="slack_webhook":
        if proposal.payload.kind!=dest.kind or not re.fullmatch(r"T[A-Z0-9]{7,31}/B[A-Z0-9]{7,31}/[A-Za-z0-9]{16,128}",token):
            raise ValueError("Invalid webhook credential.")
        # The host and path prefix are fixed; the secret suffix is supplied only by the operator.
        url="https://hooks.slack.com/services/"+token
        payload={"text":proposal.payload.body,"mrkdwn":False,"unfurl_links":False,"unfurl_media":False}
        headers={"Accept":"text/plain"}
    else:
        url, payload, headers = request_for(dest, proposal)
        headers.update({"Authorization": "Bearer " + token, "Accept": "application/json"})
    try:
        with httpx.Client(timeout=httpx.Timeout(10.0), follow_redirects=False,
                          trust_env=False, transport=transport) as client:
            with client.stream("POST", url, json=payload, headers=headers) as response:
                if not 200 <= response.status_code < 300:
                    raise UncertainDelivery()
                raw = bytearray()
                for chunk in response.iter_bytes(chunk_size=4096):
                    raw.extend(chunk)
                    if len(raw) > 65536:
                        raise UncertainDelivery()
        if dest.kind=="slack_webhook":
            if bytes(raw).strip()!=b"ok":raise UncertainDelivery()
            return {"delivered":True}
        data = json.loads(raw)
        if dest.kind == "odoo_order_count":
            if type(data) is not int or not 0 <= data <= 2**63-1:
                raise UncertainDelivery()
            return {"count": data}
        id_ = data.get("id") if isinstance(data, dict) else None
        if not isinstance(id_, str) or not re.fullmatch(r"[A-Za-z0-9_%+@:=./-]{1,512}", id_):
            raise UncertainDelivery()
        return {"external_id": id_}
    except Exception:
        # No vendor bodies, credentials or raw exception text leave this boundary.
        raise UncertainDelivery("External outcome unconfirmed.") from None
