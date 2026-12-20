"""Actual CrewAI Flow integration, authentication and deferred agent handoff."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from contextlib import redirect_stdout, redirect_stderr
import unittest
from unittest.mock import patch

import anyio
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from crewai_starter.api import create_app
from crewai_starter.automation.__main__ import main
from crewai_starter.automation.contracts import AutomationRequest, HybridRequest
from crewai_starter.automation.service import run_automation, run_hybrid, AutomationError, _slots
from crewai_starter.mcp_server import call_tool, list_tools
from crewai_starter.platform import store
from crewai_starter.governance.policy import GovernanceError, authorize

KEY = "automation-service-key-" * 3
FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "automation"


def payload(name):
    return json.loads((FIXTURES / (name + ".json")).read_text())


def request(name):
    return AutomationRequest.model_validate(payload(name))


def hybrid(name):
    return {"automation": payload(name),
            "review_job": {"template": "technical_runbook", "topic": "Review the approved operating procedures."}}


class AutomationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"STARTER_GOVERNANCE_MODE": "local",
                                     "STARTER_JOBS_DB": str(self.root / "jobs.sqlite3"),
                                     "STARTER_LLM_PROVIDER": "groq",
                                     "GROQ_API_KEY": "synthetic",
                                     "GROQ_MODEL": "test-model", "STARTER_TELEMETRY": "false"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app(KEY))
        self.headers = {"X-API-Key": KEY}

    def test_native_flows_and_zero_model_boundary(self):
        with patch("crewai_starter.settings.Settings.from_env", side_effect=AssertionError("Model configured")), \
             patch("crewai_starter.platform.store.submit", side_effect=AssertionError("Queue written")):
            for name, expected in [("document_intake", (1, 2, 0)),
                                   ("invoice_reconciliation", (1, 1, 0)), ("lead_triage", (1, 1, 1))]:
                result = run_automation(request(name))
                self.assertEqual((result.ready, result.review, result.blocked), expected)
                self.assertEqual(result.status, "review_required")
                self.assertEqual(result.total, sum(expected))
                self.assertEqual(result.llm_calls, 0)
        self.assertFalse((self.root / "jobs.sqlite3").exists())

    def test_all_ready_and_blocked_only(self):
        for index, status in [(0, "completed"), (1, "review_required")]:
            body = payload("lead_triage")
            body["batch"]["records"] = [body["batch"]["records"][index]]
            result = run_automation(AutomationRequest.model_validate(body))
            self.assertEqual(result.status, status)
            self.assertEqual(result.review, 0)
            h = HybridRequest.model_validate({"automation": body, "review_job": hybrid("lead_triage")["review_job"]})
            with patch("crewai_starter.platform.store.submit") as submit:
                self.assertIsNone(run_hybrid(h).job)
                submit.assert_not_called()

    def test_strict_contracts(self):
        body = payload("invoice_reconciliation")
        for values in [{"received_cents": True}, {"received_cents": -1}, {"received_cents": 1.2},
                       {"received_cents": "1"}, {"record_id": "../secret"}, {"path": "/etc/passwd"}]:
            with self.subTest(values=values):
                original = payload("invoice_reconciliation")
                original["batch"]["records"][0].update(values)
                with self.assertRaises(ValidationError):
                    AutomationRequest.model_validate(original)
        body["batch"]["records"].append(body["batch"]["records"][0])
        with self.assertRaises(ValidationError):
            AutomationRequest.model_validate(body)
        body["batch"]["records"] = []
        with self.assertRaises(ValidationError):
            AutomationRequest.model_validate(body)
        body = payload("lead_triage")
        body["batch"]["records"] = [dict(body["batch"]["records"][0], record_id=f"id-{i}") for i in range(101)]
        with self.assertRaises(ValidationError):
            AutomationRequest.model_validate(body)

    def test_hybrid_only_submits_explicit_job_and_no_records(self):
        response = self.client.post("/v1/automations/hybrid", json=hybrid("document_intake"), headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["automation"]["llm_calls"], 0)
        self.assertEqual(result["job"]["status"], "queued")
        row = store.claim(25)
        self.assertEqual(json.loads(row["request"]), hybrid("document_intake")["review_job"])
        self.assertNotIn("doc-001", row["request"])
        self.assertIsNone(store.claim(25))

    def test_rest_auth_validation_and_sanitization(self):
        path = "/v1/automations/run"
        self.assertEqual(self.client.post(path, json=payload("lead_triage")).status_code, 401)
        good = self.client.post(path, json=payload("lead_triage"), headers=self.headers)
        self.assertEqual(good.status_code, 200, good.text)
        bad = payload("lead_triage")
        bad["batch"]["records"][0]["secret"] = "must-not-echo"
        invalid = self.client.post(path, json=bad, headers=self.headers)
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("must-not-echo", invalid.text)
        with patch("crewai_starter.automation.engine.AutomationFlow.kickoff", side_effect=RuntimeError("secret-error")):
            failed = self.client.post(path, json=payload("lead_triage"), headers=self.headers)
        self.assertEqual(failed.status_code, 502)
        self.assertNotIn("secret-error", failed.text)

    def test_busy_and_recovery(self):
        self.assertTrue(_slots.acquire(blocking=False))
        try:
            with self.assertRaises(AutomationError) as exc:
                run_automation(request("lead_triage"))
            self.assertEqual(exc.exception.code, "busy")
        finally:
            _slots.release()
        self.assertEqual(run_automation(request("lead_triage")).total, 3)

    def test_cli_and_mcp(self):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["--input", str(FIXTURES / "document_intake.json")]), 0)
        self.assertEqual(json.loads(output.getvalue())["review"], 2)
        with redirect_stderr(StringIO()):
            self.assertEqual(main(["--input", str(self.root / "missing.json")]), 2)
        async def call():
            listed = await list_tools()
            self.assertIn("run_automation", [t.name for t in listed])
            return await call_tool("run_automation", payload("lead_triage"))
        result = anyio.run(call)
        self.assertEqual(result["blocked"], 1)

    def test_governance_roles_and_model_policy(self):
        policy = {"tenants": [{"id": "t", "allow_model_processing": False}],
                  "principals": [{"id": name, "tenant": "t", "key_env": "STARTER_PRINCIPAL_"+name.upper(),
                                  "roles": [name]} for name in ("reader", "analyst", "writer", "operator")]}
        p = self.root / "policy.yaml"
        p.write_text(yaml.safe_dump(policy))
        keys = {name: (name+"-")*16 for name in ("reader", "analyst", "writer", "operator")}
        with patch.dict(os.environ, {"STARTER_GOVERNANCE_MODE":"enforced", "STARTER_GOVERNANCE_POLICY":str(p),
                                    "STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
                                    **{"STARTER_PRINCIPAL_"+name.upper():key for name,key in keys.items()}}):
            for name in keys:
                h = {"X-API-Key": keys[name]}
                res = self.client.post("/v1/automations/run", json=payload("lead_triage"), headers=h)
                self.assertEqual(res.status_code, 403 if name == "reader" else 200, res.text)
                res = self.client.post("/v1/automations/hybrid", json=hybrid("document_intake"), headers=h)
                self.assertEqual(res.status_code, 403)
            with self.assertRaises(GovernanceError):
                run_automation(request("lead_triage"))
            with authorize(keys["analyst"], "automation"):
                with self.assertRaises(GovernanceError):
                    run_hybrid(HybridRequest.model_validate(hybrid("document_intake")))
        self.assertFalse((self.root / "jobs.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
