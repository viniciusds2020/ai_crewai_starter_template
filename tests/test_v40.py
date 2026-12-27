"""Production foundation: no paid requests, synthetic state only."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from crewai_starter.api import create_app
from crewai_starter.service import VERSION
from crewai_starter import ops
from crewai_starter.settings import Settings, ConfigurationError, build_llm
from crewai_starter.platform import store, worker
from crewai_starter.platform.contracts import JobRequest

KEY = "local-test-key-" * 4


class ProductionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.opsdir = self.root / "ops"
        self.opsdir.mkdir(mode=0o700)
        self.env = patch.dict(os.environ, {
            "STARTER_API_KEY": KEY, "STARTER_GOVERNANCE_MODE": "local",
            "STARTER_SAAS_MODE": "off", "STARTER_PRODUCTION_MODE": "off",
            "STARTER_LLM_PROVIDER": "groq", "GROQ_API_KEY": "synthetic",
            "GROQ_MODEL": "test-model", "STARTER_OPS_DIR": str(self.opsdir),
            "STARTER_REQUIRED_WORKERS": "",
            **{env: str(self.root / name) for name, env in ops.DB_ENV.items()},
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(create_app(KEY))

    def test_readiness_requires_initialized_private_state(self):
        self.assertEqual(self.client.get("/health").json()["version"], VERSION)
        self.assertEqual(self.client.get("/ready").status_code, 503)
        self.assertEqual(self.client.get("/ready").json(), {"status": "not_ready"})
        ops.initialize()
        self.assertTrue(ops.preflight(integrity=True)["ready"])
        self.assertEqual(self.client.get("/ready").status_code, 200)
        self.assertEqual(self.client.get("/ready").headers["cache-control"], "no-store")
        (self.root / "audit.sqlite3").chmod(0o644)
        self.assertEqual(self.client.get("/ready").status_code, 503)

    def test_production_mode_fails_closed(self):
        ops.initialize()
        with patch.dict(os.environ, {"STARTER_PRODUCTION_MODE": "on"}):
            self.assertFalse(ops.preflight()["ready"])
            self.assertEqual(self.client.post("/v1/jobs", json={"topic": "x"},
                             headers={"X-API-Key": KEY}).status_code, 503)
            with self.assertRaises(Exception):
                ops.initialize()

    def test_production_saas_ready_with_all_workers_and_ollama(self):
        from contextlib import ExitStack
        from crewai_starter.governance.policy import GovernanceError
        from crewai_starter.saas.limits import worker_model_scope
        import yaml
        plan = {"code":"trial","jobs_per_day":2,"max_active_jobs":2,
                "max_active_processes":1,"max_active_schedules":1,
                "trigger_runs_per_day":1,"automation_records_per_day":2,
                "observed_tokens_per_job":40}
        policy = self.root / "policy.yaml"
        policy.write_text(yaml.safe_dump({
            "tenants":[{"id":"alpha","allow_model_processing":True,"plan":plan}],
            "principals":[{"id":"writer","tenant":"alpha","roles":["writer"],
                           "key_env":"STARTER_PRINCIPAL_TEST"}]}))
        with patch.dict(os.environ, {
            "STARTER_PRODUCTION_MODE":"on", "STARTER_SAAS_MODE":"on",
            "STARTER_GOVERNANCE_MODE":"enforced", "STARTER_GOVERNANCE_POLICY":str(policy),
            "STARTER_PRINCIPAL_TEST":"a"*40, "STARTER_REQUIRED_WORKERS":",".join(ops.WORKERS),
            "STARTER_LLM_PROVIDER":"ollama", "OLLAMA_MODEL":"qwen2.5:7b",
            "STARTER_OLLAMA_URL":"http://127.0.0.1:11434",
        }):
            ops.initialize()
            self.assertFalse(ops.preflight()["ready"])
            with ExitStack() as stack:
                for name in ops.WORKERS:
                    stack.enter_context(ops.Heartbeat(name))
                self.assertTrue(ops.preflight(integrity=True)["ready"])
                self.assertEqual(self.client.get("/ready").status_code, 200)
                settings = Settings.from_env()
                with self.assertRaises(GovernanceError):
                    build_llm(settings, temperature=0, timeout=5)
                with worker_model_scope(), patch("crewai.LLM") as llm:
                    build_llm(settings, temperature=0, timeout=5)
                    llm.assert_called_once()
                job = self.client.post("/v1/jobs", json={"topic":"synthetic"},
                                       headers={"X-API-Key":"a"*40})
                self.assertEqual(job.status_code, 202, job.text)
                with patch.dict(os.environ, {"STARTER_PRINCIPAL_TEST":"short"}):
                    self.assertFalse(ops.preflight()["checks"]["governance"])

    def test_heartbeat_and_staleness(self):
        ops.initialize()
        with patch.dict(os.environ, {"STARTER_REQUIRED_WORKERS": "jobs"}):
            self.assertFalse(ops.preflight()["ready"])
            with ops.Heartbeat("jobs"):
                self.assertTrue(ops.preflight()["ready"])
                path = self.opsdir / "jobs.json"
                path.write_text(json.dumps({"running": True, "timestamp": time.time() - 31}))
                self.assertFalse(ops.preflight()["ready"])
            self.assertFalse(ops.preflight()["ready"])
        with patch.dict(os.environ, {"STARTER_REQUIRED_WORKERS": "typo"}):
            self.assertFalse(ops.preflight()["ready"])

    def test_backup_integrity_and_no_overwrite(self):
        ops.initialize()
        job = store.submit(JobRequest(topic="synthetic"))
        target = self.root / "backup"
        ops.backup(target)
        ops.verify(target)
        with sqlite3.connect(target / "jobs.sqlite3") as conn:
            self.assertEqual(conn.execute("SELECT id FROM jobs").fetchone()[0], job.job_id)
        with self.assertRaises(ValueError):
            ops.backup(target)
        with (target / "jobs.sqlite3").open("ab") as f:
            f.write(b"tamper")
        with self.assertRaises(ValueError):
            ops.verify(target)

    def test_backup_excludes_active_worker_and_rejects_alias(self):
        from filelock import FileLock, Timeout
        ops.initialize()
        with FileLock(str(self.root / "jobs.sqlite3") + ".worker.lock", timeout=0):
            with self.assertRaises(Timeout):
                ops.backup(self.root / "backup")
        with patch.dict(os.environ, {"STARTER_TRIGGERS_DB": str(self.root / "jobs.sqlite3")}):
            self.assertFalse(ops.preflight()["ready"])

    def test_private_ollama_gateway_and_route_pin(self):
        with patch.dict(os.environ, {"STARTER_LLM_PROVIDER": "ollama", "OLLAMA_MODEL": "qwen2.5:7b",
                                     "STARTER_OLLAMA_URL": "http://127.0.0.1:11434", "GROQ_API_KEY": ""}):
            settings = Settings.from_env()
            self.assertEqual(settings.route, "ollama_chat/qwen2.5:7b")
            self.assertNotIn("127.0.0.1", settings.admission_route)
            with patch("crewai.LLM") as llm:
                build_llm(settings, temperature=0, timeout=5)
                self.assertEqual(llm.call_args.kwargs["base_url"], "http://127.0.0.1:11434")
                self.assertEqual(llm.call_args.kwargs["model"], settings.route)
            job = store.submit(JobRequest(topic="synthetic"))
            with patch.dict(os.environ, {"STARTER_OLLAMA_URL": "http://192.168.1.2:11434"}), patch(
                    "crewai_starter.platform.worker.generate_article") as gen:
                self.assertTrue(worker.run_once(25, 0))
                gen.assert_not_called()
            self.assertEqual(store.status(job.job_id).error_code, "configuration")
            for url in ("https://example.com:443", "http://127.0.0.1:11434/path",
                        "http://user:secret@127.0.0.1:11434", "http://169.254.169.254:80",
                        "http://127.0.0.1:11434?token=secret"):
                with patch.dict(os.environ, {"STARTER_OLLAMA_URL": url}):
                    with self.assertRaises(ConfigurationError):
                        Settings.from_env()
            with patch.dict(os.environ, {"OLLAMA_MODEL": "example:cloud"}):
                with self.assertRaises(ConfigurationError):
                    Settings.from_env()

    def test_mode_mismatch_and_symlink(self):
        ops.initialize()
        with sqlite3.connect(self.root / "jobs.sqlite3") as db:
            db.execute("UPDATE platform_meta SET mode='saas'")
        self.assertFalse(ops.preflight()["checks"]["jobs_db"])
        alias = self.root / "alias.db"
        alias.symlink_to(self.root / "audit.sqlite3")
        with patch.dict(os.environ, {"STARTER_GOVERNANCE_AUDIT": str(alias)}):
            self.assertFalse(ops.preflight()["checks"]["state_paths"])

    def test_cli_exit_codes(self):
        self.assertEqual(ops.main(["preflight"]), 2)
        self.assertEqual(ops.main(["init"]), 0)
        self.assertEqual(ops.main(["preflight"]), 0)
        self.assertEqual(ops.main(["verify", "--directory", str(self.root / "absent")]), 2)


if __name__ == "__main__":
    unittest.main()
