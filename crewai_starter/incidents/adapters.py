"""Explicit operator-configured notifications; no redirects or automatic replay."""
import os
import ssl
import smtplib
from email.message import EmailMessage
from urllib.parse import urlsplit
import httpx


def credential(route):
    value=os.getenv(route.secret_env,"")
    if not value or len(value)>4096 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError("Invalid notification credential.")
    if route.channel=="email":
        return value
    u=urlsplit(value)
    if (u.scheme!="https" or u.username is not None or u.password is not None or
        u.port not in (None,443) or u.fragment or not u.path or not u.hostname):
        raise ValueError("Invalid notification endpoint.")
    host=u.hostname
    if route.channel=="slack":
        if host!="hooks.slack.com" or not u.path.startswith("/services/") or u.query:
            raise ValueError("Invalid Slack endpoint.")
    elif not (host.endswith(".logic.azure.com") or host.endswith(".environment.api.powerplatform.com")):
        raise ValueError("Invalid Teams workflow endpoint.")
    return value


def send(route, text, *, transport=None):
    secret=credential(route)
    if route.channel=="email":
        message=EmailMessage()
        message["From"]=route.sender
        message["To"]=route.recipient
        message["Subject"]="Data-Flow operational incident"
        message.set_content(text)
        ctx=ssl.create_default_context()
        if route.smtp_port==465:
            with smtplib.SMTP_SSL(route.smtp_host,route.smtp_port,timeout=10,context=ctx) as smtp:
                smtp.login(route.smtp_user,secret)
                if smtp.send_message(message):
                    raise RuntimeError("SMTP delivery not confirmed.")
        else:
            with smtplib.SMTP(route.smtp_host,route.smtp_port,timeout=10) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ctx)
                smtp.ehlo()
                smtp.login(route.smtp_user,secret)
                if smtp.send_message(message):
                    raise RuntimeError("SMTP delivery not confirmed.")
        return
    with httpx.Client(timeout=httpx.Timeout(10),follow_redirects=False,trust_env=False,transport=transport) as client:
        with client.stream("POST",secret,json={"text":text}) as response:
            if not 200<=response.status_code<300:
                raise RuntimeError("Webhook delivery not confirmed.")
