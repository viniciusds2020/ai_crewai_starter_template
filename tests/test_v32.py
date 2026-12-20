"""Real local worker, durable triggers, deduplication and policy fail-closed tests."""
import os
import subprocess
import sys
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
import yaml
from crewai_starter.api import create_app
from crewai_starter.triggers import store, worker
from crewai_starter.automation.contracts import AutomationRequest

KEY = "trigger-service-key-" * 3
A = "alpha-key-" * 5
B = "beta-key-" * 5
BASE = "/v1/triggers/"
BATCH = {"batch":{"workflow":"invoice_reconciliation","records":[
    {"record_id":"invoice-1","expected_cents":100,"received_cents":100}]}}
CSV = {"event_id":"csv-1","workflow":"invoice_reconciliation",
       "csv":"record_id,expected_cents,received_cents\ninvoice-1,100,99\n","tolerance_cents":1}


class TriggerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"STARTER_GOVERNANCE_MODE":"local",
            "STARTER_TRIGGERS_DB":str(self.root/"triggers.sqlite3"), "STARTER_TELEMETRY":"false"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app(KEY))
        self.headers = {"X-API-Key":KEY}

    def post(self, route, body, headers=None):
        return self.client.post(BASE+route,json=body,headers=self.headers if headers is None else headers)

    def schedule(self, **kwargs):
        return {"automation":BATCH,"first_run_at":store.now().isoformat(),**kwargs}

    def test_auth_opt_in_and_validation(self):
        self.assertEqual(self.post("webhook", {"event_id":"e1","automation":BATCH}, {}).status_code,401)
        self.assertEqual(self.post("webhook", {"event_id":"../bad","automation":BATCH}).status_code,422)
        for values in ({"first_run_at":"2026-12-20T01:00:00"}, {"first_run_at":1234567890}, {"first_run_at":"0001-01-01T00:00:00+14:00"},
                       {"max_runs":2}, {"interval_seconds":59}, {"max_runs":101},
                       {"first_run_at":(store.now()+timedelta(days=366)).isoformat()}):
            self.assertEqual(self.post("schedules",self.schedule(**values)).status_code,422)
        with patch.dict(os.environ,{"STARTER_TRIGGERS_DB":""}):
            self.assertEqual(self.post("webhook",{"event_id":"e1","automation":BATCH}).status_code,503)

    def test_webhook_idempotency_real_worker_and_model_boundary(self):
        body = {"event_id":"event-1","automation":BATCH}
        first = self.post("webhook",body)
        self.assertEqual(first.status_code,202)
        id = first.json()["run_id"]
        self.assertEqual(self.post("webhook",body).json()["run_id"],id)
        different = json.loads(json.dumps(body))
        different["automation"]["batch"]["records"][0]["received_cents"] = 99
        self.assertEqual(self.post("webhook",different).status_code,409)
        with patch("crewai_starter.settings.Settings.from_env",side_effect=AssertionError("LLM")):
            self.assertTrue(worker.run_once())
        result = self.post("runs/status",{"run_id":id}).json()
        self.assertEqual((result["status"],result["result"]["ready"],result["result"]["llm_calls"]),("completed",1,0))
        self.assertEqual(self.post("webhook",body).json(),result)
        self.assertFalse(worker.run_once())
        self.assertEqual(len(self.client.get(BASE+"runs",headers=self.headers).json()),1)

    def test_concurrent_dedup(self):
        request = AutomationRequest.model_validate(BATCH)
        with ThreadPoolExecutor(max_workers=5) as pool:
            ids = list(pool.map(lambda _:store.enqueue("webhook","parallel",request).run_id,range(12)))
        self.assertEqual(len(set(ids)),1)
        self.assertEqual(len(store.list_runs()),1)

    def test_csv_connector_validation(self):
        response = self.post("csv",CSV)
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.json()["source"],"csv")
        self.assertTrue(worker.run_once())
        result = store.run_status(response.json()["run_id"]).result
        self.assertEqual(result.ready,1)
        for csv in ("record_id,expected_cents,received_cents\n=cmd,1,1",
                    "record_id,expected_cents,received_cents\na,-1,1",
                    "record_id,expected_cents,received_cents\na,1,1\na,1,1",
                    "wrong,expected_cents,received_cents\na,1,1",
                    "record_id,expected_cents,received_cents\na,1,1,extra"):
            response = self.post("csv",{**CSV,"csv":csv})
            self.assertEqual(response.status_code,422)
            self.assertNotIn(csv,response.text)
        self.assertEqual(self.post("csv",{**CSV,"workflow":"lead_triage",
            "csv":"record_id,consent_to_contact,qualified\na,true,false"}).status_code,422)
        self.assertEqual(self.post("csv",{**CSV,"event_id":"lead-csv","workflow":"lead_triage","tolerance_cents":0,
            "csv":"record_id,consent_to_contact,qualified\na,true,false"}).status_code,202)

    def test_schedules_persistent_coalesced_cancelled(self):
        response = self.post("schedules",self.schedule(interval_seconds=60,max_runs=3))
        self.assertEqual(response.status_code,201,response.text)
        id = response.json()["schedule_id"]
        future = self.post("schedules",self.schedule(first_run_at=(store.now()+timedelta(hours=1)).isoformat()))
        self.assertEqual(future.status_code,201)
        self.assertTrue(worker.run_once())
        self.assertFalse(worker.run_once())
        status = store.schedule_status(id)
        self.assertEqual(status.dispatched,1)
        later = store.now()+timedelta(minutes=30)
        self.assertTrue(store.dispatch_due(later))
        self.assertFalse(store.dispatch_due(later))
        self.assertEqual(store.schedule_status(id).dispatched,2)
        self.assertTrue(worker.run_once())
        self.assertTrue(store.dispatch_due(later+timedelta(minutes=2)))
        self.assertEqual(store.schedule_status(id).status,"completed")
        self.assertTrue(worker.run_once())
        self.assertEqual(len(store.list_runs()),3)
        other = future.json()["schedule_id"]
        self.assertEqual(self.post("schedules/cancel",{"schedule_id":other}).json()["status"],"cancelled")
        self.assertFalse(store.dispatch_due(later+timedelta(hours=2)))
        self.assertEqual(len(self.client.get(BASE+"schedules",headers=self.headers).json()),2)

    def test_recovery_and_capacity(self):
        request = AutomationRequest.model_validate(BATCH)
        r = store.enqueue("webhook","crash",request)
        store.claim()
        store.recover()
        self.assertEqual(store.run_status(r.run_id).error_code,"interrupted")
        self.assertFalse(worker.run_once())
        with patch.object(store,"MAX_RUNS",1):
            self.assertEqual(self.post("webhook",{"event_id":"new","automation":BATCH}).status_code,429)
            self.assertEqual(store.enqueue("webhook","crash",request).run_id,r.run_id)
        self.assertEqual(store.path().stat().st_mode & 0o777,0o600)

    def test_separate_worker_process_and_lock(self):
        from filelock import FileLock
        request = AutomationRequest.model_validate(BATCH)
        run = store.enqueue("webhook","subprocess",request)
        command = [sys.executable,"-m","crewai_starter.triggers.worker","--once"]
        with FileLock(str(store.path())+".worker.lock",timeout=0):
            blocked = subprocess.run(command,capture_output=True,text=True,timeout=30)
            self.assertEqual(blocked.returncode,2,blocked.stderr)
            self.assertEqual(store.run_status(run.run_id).status,"queued")
        executed = subprocess.run(command,capture_output=True,text=True,timeout=30)
        self.assertEqual(executed.returncode,0,executed.stderr)
        self.assertEqual(store.run_status(run.run_id).result.llm_calls,0)

    def test_governance_isolation_revocation_and_mode(self):
        policy = self.root/"policy.yaml"
        data = {"tenants":[{"id":"tenant1"},{"id":"tenant2"}],
                "principals":[{"id":"a","tenant":"tenant1","roles":["analyst"],"key_env":"STARTER_PRINCIPAL_A"},
                              {"id":"b","tenant":"tenant2","roles":["reader"],"key_env":"STARTER_PRINCIPAL_B"}]}
        policy.write_text(yaml.safe_dump(data))
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_MODE":"enforced",
            "STARTER_GOVERNANCE_POLICY":str(policy),"STARTER_GOVERNANCE_AUDIT":str(self.root/"audit.sqlite3"),
            "STARTER_PRINCIPAL_A":A,"STARTER_PRINCIPAL_B":B}):
            ha={"X-API-Key":A}; hb={"X-API-Key":B}
            self.assertEqual(self.post("webhook",{"event_id":"new","automation":BATCH},hb).status_code,403)
            # Give B automation capability before creating owner-scoped history.
            data["principals"][1]["roles"]=["operator"]
            policy.write_text(yaml.safe_dump(data))
            response = self.post("schedules",self.schedule(interval_seconds=60,max_runs=2),ha)
            self.assertEqual(response.status_code,201,response.text)
            id = response.json()["schedule_id"]
            self.assertEqual(self.post("schedules/status",{"schedule_id":id},hb).status_code,404)
            self.assertEqual(self.client.get(BASE+"schedules",headers=hb).json(),[])
            self.assertTrue(store.dispatch_due())
            # Policy change after queueing blocks execution; no model or business rule call.
            data["principals"][0]["roles"]=["reader"]
            policy.write_text(yaml.safe_dump(data))
            with patch("crewai_starter.triggers.worker.run_automation") as run:
                self.assertTrue(worker.run_once())
                run.assert_not_called()
            with store.db() as conn:
                self.assertEqual(conn.execute("SELECT error FROM runs").fetchone()[0],"authorization_changed")
                self.assertEqual(conn.execute("SELECT status FROM schedules").fetchone()[0],"cancelled")
        self.assertEqual(self.client.get(BASE+"runs",headers=self.headers).status_code,503)


if __name__ == "__main__":
    unittest.main()
