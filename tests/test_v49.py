"""V4.9 regression: synthetic SLO data and no real outbound notifications."""
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
import httpx
import yaml
from fastapi.testclient import TestClient

from crewai_starter.api import create_app
from crewai_starter.incidents import service as inc, adapters
from crewai_starter.incidents.contracts import Route
from crewai_starter.operations import service as ops
from crewai_starter.platform import store as jobs

ROOT=Path(__file__).resolve().parents[1]
NOW=datetime(2026,12,22,12,0,tzinfo=timezone.utc)
A="a"*40
ADMIN="c"*40
OTHER="d"*40


class IncidentTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.profile=root/"incidents.json"
        self.profile.write_text(json.dumps({"failure_slots":2,"recovery_slots":2,"report_days":1,"routes":[
            {"alias":"demo_a_slack","scope":"demo_a","channel":"slack","secret_env":"STARTER_ALERT_A"},
            {"alias":"ops","scope":"@deployment","channel":"slack","secret_env":"STARTER_ALERT_OPS"}]}))
        env=patch.dict(os.environ,{"STARTER_INCIDENTS":"on","STARTER_INCIDENT_PROFILE":str(self.profile),
            "STARTER_OPERATIONAL_OBSERVABILITY":"on","STARTER_OPERATIONAL_PROFILE":str(ROOT/"examples/operations/profile.json"),
            "STARTER_GOVERNANCE_MODE":"enforced","STARTER_SAAS_MODE":"on","STARTER_PRODUCTION_MODE":"off",
            "STARTER_GOVERNANCE_POLICY":str(ROOT/"examples/saas/policy.yaml"),
            "STARTER_GOVERNANCE_AUDIT":str(root/"audit.sqlite3"),"STARTER_JOBS_DB":str(root/"jobs.sqlite3"),
            "STARTER_TRIGGERS_DB":str(root/"triggers.sqlite3"),"STARTER_PRINCIPAL_DEMO_A":A,
            "STARTER_PRINCIPAL_DEMO_B":"b"*40,"STARTER_PRINCIPAL_DEMO_A_ADMIN":ADMIN,
            "STARTER_PRINCIPAL_DEMO_B_ADMIN":OTHER,"STARTER_ALERT_A":"https://hooks.slack.com/services/a/b/c",
            "STARTER_ALERT_OPS":"https://hooks.slack.com/services/d/e/f"})
        env.start();self.addCleanup(env.stop)
        self.client=TestClient(create_app("unused"*8))

    def scan(self,offset,outcome="fail",ready=None):
        stamp=NOW+timedelta(minutes=offset*5)
        with patch.object(ops,"clock",return_value=stamp):
            if ready is not None:
                with jobs.db() as conn:
                    ops.init(conn)
                    conn.execute("INSERT OR REPLACE INTO operational_readiness VALUES(?,?)",(int(stamp.timestamp())//300,int(ready)))
            def report(tenant,days):
                return {"objectives":{signal:{"status":outcome if tenant=="demo_a" and signal=="api_success_bps" else "no_data"} for signal in inc.SIGNALS if signal!="readiness"}}
            with patch.object(ops,"operator_report",side_effect=report):
                return inc.scan()

    def get(self,key=ADMIN):
        return self.client.get("/v1/incidents",headers={"X-API-Key":key})

    def ack(self,id_,key=ADMIN):
        return self.client.post("/v1/incidents/acknowledge",headers={"X-API-Key":key},json={"incident_id":id_})

    def test_lifecycle_isolation_gap_and_recovery(self):
        self.assertEqual(self.scan(0)["opened"],0)
        self.assertEqual(self.scan(0)["opened"],0)
        self.assertEqual(self.scan(1)["opened"],1)
        item=self.get().json()["incidents"][0]
        id_=item["incident_id"]
        self.assertEqual(item["state"],"open")
        self.assertEqual(self.get(OTHER).json(),{"incidents":[]})
        self.assertEqual(self.get(A).status_code,403)
        self.assertEqual(self.ack(id_,OTHER).status_code,404)
        self.assertEqual(self.ack(id_,A).status_code,403)
        self.assertEqual(self.ack(id_).json()["state"],"acknowledged")
        self.assertEqual(self.ack(id_).json()["state"],"acknowledged")
        self.scan(2,"pass")
        self.scan(3,"no_data")
        self.assertEqual(self.scan(4,"pass")["resolved"],0)
        self.assertEqual(self.scan(6,"pass")["resolved"],0)
        self.assertEqual(self.scan(7,"pass")["resolved"],1)
        self.assertEqual(self.ack(id_).status_code,409)
        self.assertEqual(inc.outbox_status()["pending"],2)
        self.scan(8);self.assertEqual(self.scan(9)["opened"],1)
        self.assertEqual(len(self.get().json()["incidents"]),2)

    def test_deployment_visibility(self):
        self.scan(0,"no_data",False)
        self.assertEqual(self.scan(1,"no_data",False)["opened"],1)
        self.assertEqual(self.get().json(),{"incidents":[]})
        self.assertEqual(inc.operator_list(inc.GLOBAL)["incidents"][0]["severity"],"critical")
        self.scan(2,"no_data",True);self.assertEqual(self.scan(3,"no_data",True)["resolved"],1)

    def test_outbox_no_replay_and_route_change(self):
        self.scan(0);self.scan(1)
        with patch.object(adapters,"send",side_effect=RuntimeError("private-secret")) as send:
            self.assertEqual(inc.deliver()["uncertain"],1)
            self.assertEqual(inc.deliver()["uncertain"],0)
            self.assertEqual(send.call_count,1)
        self.assertEqual(inc.outbox_status()["uncertain"],1)
        self.scan(2,"pass");self.scan(3,"pass")
        with patch.dict(os.environ,{"STARTER_ALERT_A":"https://hooks.slack.com/services/new/b/c"}):
            with patch.object(adapters,"send") as send:
                self.assertEqual(inc.deliver()["blocked"],1)
                send.assert_not_called()

    def test_delivery_fixed_message_and_restore_quarantine(self):
        self.scan(0);self.scan(1)
        with patch.object(adapters,"send") as send:
            self.assertEqual(inc.deliver()["delivered"],1)
            message=send.call_args.args[1]
            self.assertIn("api_success_bps",message)
            self.assertNotIn("hooks.slack.com",message)
            self.assertNotIn("demo_b",message)
        self.scan(2,"pass");self.scan(3,"pass")
        self.assertEqual(inc.quarantine()["quarantined"],1)
        with patch.object(adapters,"send") as send:
            inc.deliver();send.assert_not_called()

    def test_disabled_config_and_webhook_validation(self):
        with patch.dict(os.environ,{"STARTER_INCIDENTS":"off"}):
            self.assertEqual(self.get().status_code,404)
        with patch.dict(os.environ,{"STARTER_ALERT_A":"https://hooks.slack.com.evil.example/services/a"}):
            self.assertEqual(self.get().status_code,503)
        route=Route(alias="a",scope="demo_a",channel="slack",secret_env="STARTER_ALERT_A")
        seen=[]
        def handler(req):
            seen.append(req)
            return httpx.Response(302,headers={"Location":"https://evil.example/"})
        with self.assertRaises(RuntimeError):
            adapters.send(route,"fixed",transport=httpx.MockTransport(handler))
        self.assertEqual(len(seen),1)
        self.assertEqual(json.loads(seen[0].content),{"text":"fixed"})

    def test_real_slo_and_report_failure_does_not_hide_readiness(self):
        with patch.object(ops,"clock",return_value=NOW):
            for _ in range(10):
                ops.observe("demo_a",503,5)
            self.assertEqual(inc.scan()["opened"],0)
        with patch.object(ops,"clock",return_value=NOW+timedelta(minutes=5)):
            self.assertEqual(inc.scan()["opened"],1)
        self.assertEqual(self.get().json()["incidents"][0]["signal"],"api_success_bps")
        for offset in (2,3):
            stamp=NOW+timedelta(minutes=offset*5)
            with patch.object(ops,"clock",return_value=stamp),patch.object(ops,"operator_report",side_effect=RuntimeError("private")):
                with jobs.db() as conn:
                    conn.execute("INSERT INTO operational_readiness VALUES(?,0)",(int(stamp.timestamp())//300,))
                r=inc.scan()
                self.assertEqual(r["report_errors"],2)
        self.assertEqual(r["opened"],1)
        self.assertEqual(inc.operator_list(inc.GLOBAL)["incidents"][0]["signal"],"readiness")

    def test_smtp_tls_and_teams_payload(self):
        route=Route(alias="mail",scope="demo_a",channel="email",secret_env="STARTER_ALERT_A",
                    recipient="ops@example.com",sender="alerts@example.com",smtp_host="smtp.example.com",
                    smtp_port=587,smtp_user="alerts@example.com")
        with patch.dict(os.environ,{"STARTER_ALERT_A":"synthetic-password"}),patch.object(adapters.smtplib,"SMTP") as mock:
            smtp=mock.return_value.__enter__.return_value
            smtp.send_message.return_value={}
            adapters.send(route,"fixed")
            smtp.starttls.assert_called_once()
            smtp.login.assert_called_once_with("alerts@example.com","synthetic-password")
            message=smtp.send_message.call_args.args[0]
            self.assertEqual(message["To"],"ops@example.com")
        teams=Route(alias="teams",scope="demo_a",channel="teams",secret_env="STARTER_ALERT_A")
        with patch.dict(os.environ,{"STARTER_ALERT_A":"https://prod-00.eastus.logic.azure.com/workflows/test?sig=synthetic"}):
            seen=[]
            def handler(req):
                seen.append(req)
                return httpx.Response(202)
            adapters.send(teams,"fixed",transport=httpx.MockTransport(handler))
            self.assertEqual(json.loads(seen[0].content),{"text":"fixed"})

    def test_auditor_read_only_and_init(self):
        from crewai_starter.ops import initialize, preflight
        policy=yaml.safe_load((ROOT/"examples/saas/policy.yaml").read_text())
        policy["principals"].append({"id":"auditor","tenant":"demo_a","roles":["auditor"],"key_env":"STARTER_PRINCIPAL_AUDITOR"})
        path=self.profile.parent/"policy.yaml"
        path.write_text(yaml.safe_dump(policy))
        with patch.dict(os.environ,{"STARTER_GOVERNANCE_POLICY":str(path),"STARTER_PRINCIPAL_AUDITOR":"e"*40,
                 "STARTER_LLM_PROVIDER":"groq","GROQ_API_KEY":"synthetic","GROQ_MODEL":"synthetic"}):
            initialize()
            self.assertTrue(preflight()["checks"]["incident_config"])
            self.scan(0);self.scan(1)
            item=self.get("e"*40).json()["incidents"][0]
            self.assertEqual(self.ack(item["incident_id"],"e"*40).status_code,403)

    def test_sending_recovery(self):
        self.scan(0);self.scan(1)
        with jobs.db() as conn:
            conn.execute("UPDATE incident_outbox SET state='sending'")
        with patch.object(adapters,"send") as send:
            self.assertEqual(inc.deliver()["uncertain"],1)
            send.assert_not_called()


if __name__=="__main__":
    unittest.main()
