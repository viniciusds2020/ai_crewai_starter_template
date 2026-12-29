"""Operator-only production checks, worker heartbeat and offline SQLite backups."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import stat
import tempfile
import threading
import time

from filelock import FileLock

DB_ENV = {
    "jobs.sqlite3": "STARTER_JOBS_DB",
    "triggers.sqlite3": "STARTER_TRIGGERS_DB",
    "audit.sqlite3": "STARTER_GOVERNANCE_AUDIT",
}
WORKERS = ("jobs", "processes", "triggers")
SCHEMAS = {
    "jobs.sqlite3": {"platform_meta", "jobs", "events", "processes", "process_events",
                     "workforce_missions", "workforce_children"},
    "triggers.sqlite3": {"trigger_meta", "schedules", "runs"},
    "audit.sqlite3": {"decisions"},
}


def private(path: Path, *, directory=False):
    """Trust a regular operator-owned file/directory, not a symlink."""
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(st.st_mode) or st.st_mode & 0o077 or st.st_uid != os.getuid():
        raise ValueError("Unsafe state path.")


def paths(*, missing=False):
    result = {}
    for name, env in DB_ENV.items():
        value = os.getenv(env, "").strip()
        if not value:
            raise ValueError("Missing state path.")
        p = Path(value).absolute()
        private(p.parent, directory=True)
        if p.is_symlink() or p.exists() or not missing:
            private(p)
        result[name] = p
    if len({p.resolve() for p in result.values()}) != len(result):
        raise ValueError("State paths must be different.")
    present = [p.stat() for p in result.values() if p.exists()]
    if len({(s.st_dev, s.st_ino) for s in present}) != len(present):
        raise ValueError("State files must be different.")
    return result


def production():
    from .governance.policy import enabled, saas_enabled, read_policy
    mode = os.getenv("STARTER_PRODUCTION_MODE", "off")
    if mode not in {"off", "on"}:
        raise ValueError("Invalid production mode.")
    enforced = enabled()
    if mode == "on" and not (enforced and saas_enabled()):
        raise ValueError("Production requires SaaS governance.")
    if enforced:
        policy, _ = read_policy()
        keys = [os.getenv(p.key_env, "") for p in policy.principals]
        if (not keys or len(set(keys)) != len(keys) or
                any(not 32 <= len(k) <= 512 or not k.strip() or k.strip() != k for k in keys)):
            raise ValueError("Invalid credentials.")
    elif len(os.getenv("STARTER_API_KEY", "").strip()) < 32 or os.getenv("STARTER_API_KEY") == "your_local_service_key_here":
        raise ValueError("Invalid service key.")


def connect_ro(path):
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)


def inspect_db(name, path, *, integrity=False, check_mode=True):
    from .saas.limits import mode
    from .governance.audit import MAX_EVENTS, MAX_BYTES
    with closing(connect_ro(path)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not SCHEMAS[name] <= tables:
            raise ValueError("State schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_INCIDENTS") == "on" and not {"incident_monitor","incidents","incident_outbox"} <= tables:
            raise ValueError("Incident schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_OPERATIONAL_OBSERVABILITY") == "on" and not {"operational_api_daily","operational_readiness"} <= tables:
            raise ValueError("Operational observability schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_MARKETPLACE") == "on" and not {"marketplace_releases","marketplace_installs"} <= tables:
            raise ValueError("Marketplace schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_KNOWLEDGE_STUDIO") == "on" and not {"studio_knowledge_docs","studio_knowledge_versions"} <= tables:
            raise ValueError("Knowledge studio schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_AGENT_STUDIO") == "on" and not {"studio_agents","studio_agent_versions","studio_agent_tests"} <= tables:
            raise ValueError("Agent studio schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_CONVERSATION_STUDIO") == "on" and not {"conversations","conversation_turns","conversation_plans"} <= tables:
            raise ValueError("Conversation studio schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_WORKFLOW_DESIGNER") == "on" and "designer_requests" not in tables:
            raise ValueError("Workflow designer schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_ENTERPRISE_PILOT") == "on" and not {"enterprise_pilot_candidates","enterprise_pilot_admissions"} <= tables:
            raise ValueError("Enterprise pilot schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_PROCESS_INTELLIGENCE") == "on" and "process_improvement_proposals" not in tables:
            raise ValueError("Process intelligence schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_MULTI_AGENT_SUPERVISOR") == "on" and not {"supervisor_cases","supervisor_attempts"} <= tables:
            raise ValueError("Supervisor schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_AUTOMATION_SANDBOX") == "on" and not {"sandbox_reports","sandbox_publications"} <= tables:
            raise ValueError("Sandbox schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_WORKFLOW_BUILDER") == "on" and not {"workflow_designs","workflow_versions","workflow_runs"} <= tables:
            raise ValueError("Workflow schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_BILLING") == "on" and not {"billing_periods","billing_job_costs"} <= tables:
            raise ValueError("Billing schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_INTEGRATION_STUDIO") == "on" and not {"integration_mappings","integration_mapping_versions","integration_dry_runs"} <= tables:
            raise ValueError("Integration studio schema missing.")
        if check_mode and name == "jobs.sqlite3" and os.getenv("STARTER_INTEGRATIONS") == "on" and "integration_requests" not in tables:
            raise ValueError("Integration schema missing.")
        if check_mode and name != "audit.sqlite3":
            table = "platform_meta" if name == "jobs.sqlite3" else "trigger_meta"
            if conn.execute(f"SELECT mode FROM {table} WHERE id=1").fetchone() != (mode(),):
                raise ValueError("State mode mismatch.")
        if check_mode and name == "audit.sqlite3":
            if path.stat().st_size > MAX_BYTES or conn.execute("SELECT count(*) FROM decisions").fetchone()[0] >= MAX_EVENTS:
                raise ValueError("Audit capacity reached.")
        if integrity and conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Database consistency check failed.")


def required_workers():
    raw = os.getenv("STARTER_REQUIRED_WORKERS", "")
    values = tuple(x.strip() for x in raw.split(",") if x.strip())
    if len(set(values)) != len(values) or not set(values) <= set(WORKERS):
        raise ValueError("Invalid required workers.")
    if os.getenv("STARTER_INTEGRATIONS") == "on" and "processes" not in values:
        raise ValueError("Integrations require process worker readiness.")
    if os.getenv("STARTER_PRODUCTION_MODE") == "on" and set(values) != set(WORKERS):
        raise ValueError("Production requires all workers.")
    return values


def heartbeat_dir():
    raw = os.getenv("STARTER_OPS_DIR", "").strip()
    if not raw:
        raise ValueError("Missing heartbeat directory.")
    path = Path(raw).absolute()
    private(path, directory=True)
    return path


def live(name):
    path = heartbeat_dir() / (name + ".json")
    private(path)
    with path.open() as f:
        data = json.loads(f.read(1024))
    if data["running"] is not True or not 0 <= time.time() - data["timestamp"] <= 30:
        raise ValueError("Worker heartbeat stale.")


def preflight(*, integrity=False):
    """Return only fixed diagnostic codes; never paths, credentials or content."""
    from .settings import Settings
    checks = {}

    def check(name, fn):
        try:
            fn()
        except Exception:
            checks[name] = False
        else:
            checks[name] = True

    check("governance", production)
    check("model_config", lambda: Settings.from_env().admission_route)
    if os.getenv("STARTER_PORTAL","off") != "off":
        from .portal import available
        check("portal_config", available)
    if os.getenv("STARTER_IDENTITY","off")!="off":
        from .iam.service import preflight as identity_preflight
        check("identity_config", identity_preflight)
    if os.getenv("STARTER_BILLING","off")!="off":
        from .billing.service import preflight as billing_preflight
        check("billing_config", billing_preflight)
    if os.getenv("STARTER_KNOWLEDGE_STUDIO","off")!="off":
        from .knowledge_studio.service import preflight as knowledge_preflight
        check("knowledge_studio_config",knowledge_preflight)
    if os.getenv("STARTER_AGENT_STUDIO","off")!="off":
        from .agent_studio.service import preflight as agent_preflight
        check("agent_studio_config", agent_preflight)
    if os.getenv("STARTER_CONVERSATION_STUDIO","off")!="off":
        from .conversation.service import preflight as conversation_preflight
        check("conversation_config",conversation_preflight)
    if os.getenv("STARTER_WORKFLOW_DESIGNER","off")!="off":
        from .designer.service import preflight as designer_preflight
        check("designer_config",designer_preflight)
    if os.getenv("STARTER_ENTERPRISE_PILOT","off")!="off":
        from .enterprise_pilot.service import preflight as pilot_preflight
        check("enterprise_pilot_config",pilot_preflight)
    if os.getenv("STARTER_PROCESS_INTELLIGENCE","off")!="off":
        from .process_intelligence.service import preflight as intelligence_preflight
        check("process_intelligence_config",intelligence_preflight)
    if os.getenv("STARTER_MULTI_AGENT_SUPERVISOR","off")!="off":
        from .supervisor.service import preflight as supervisor_preflight
        check("supervisor_config",supervisor_preflight)
    if os.getenv("STARTER_AUTOMATION_SANDBOX","off")!="off":
        from .sandbox.service import preflight as sandbox_preflight
        check("sandbox_config", sandbox_preflight)
    if os.getenv("STARTER_WORKFLOW_BUILDER","off")!="off":
        from .workflows.service import preflight as workflow_preflight
        check("workflow_config", workflow_preflight)
    if os.getenv("STARTER_MARKETPLACE","off")!="off":
        from .marketplace.service import preflight as marketplace_preflight
        check("marketplace_config", marketplace_preflight)
    if os.getenv("STARTER_OPERATIONAL_OBSERVABILITY","off")!="off":
        from .operations.service import preflight as operational_preflight
        check("operational_config", operational_preflight)
    if os.getenv("STARTER_INCIDENTS","off")!="off":
        from .incidents.service import preflight as incident_preflight
        check("incident_config", incident_preflight)
    if os.getenv("STARTER_COMMAND_CENTER","off")!="off":
        from .command_center.service import preflight as command_preflight
        check("command_center_config", command_preflight)
    if os.getenv("STARTER_INTEGRATION_STUDIO","off")!="off":
        from .integration_studio.service import preflight as integration_studio_preflight
        check("integration_studio_config",integration_studio_preflight)
    from .integrations.store import validate_config
    if os.getenv("STARTER_INTEGRATIONS", "off") != "off":
        check("integration_config", validate_config)
    try:
        dbs = paths()
    except Exception:
        checks["state_paths"] = False
    else:
        checks["state_paths"] = True
        for name, path in dbs.items():
            check(name.split(".")[0] + "_db", lambda: inspect_db(name, path, integrity=integrity))
    try:
        workers = required_workers()
    except Exception:
        checks["worker_config"] = False
    else:
        checks["worker_config"] = True
        for name in workers:
            check("worker_" + name, lambda: live(name))
    return {"ready": all(checks.values()), "checks": checks}


def initialize():
    """Initialize all stores without submitting work or calling a model."""
    from .settings import Settings
    from .workforce import store as workforce
    from .integrations import store as integrations
    from .triggers import store as triggers
    from .governance.audit import _db
    production()
    Settings.from_env().admission_route
    if os.getenv("STARTER_PORTAL","off") != "off":
        from .portal import available
        available()
    paths(missing=True)
    if os.getenv("STARTER_IDENTITY","off")!="off":
        from .iam.service import preflight as identity_preflight
        identity_preflight()
    if required_workers():
        heartbeat_dir()
    from .operations import service as operations
    if operations.active():
        operations.preflight()
    from .incidents import service as incidents
    if incidents.active():
        incidents.preflight()
    from .command_center import service as command_center
    if command_center.active():
        command_center.preflight()
    with workforce.db() as conn:
        if incidents.active():
            incidents.init(conn)
        if operations.active():
            operations.init(conn)
        from .billing import service as billing
        if billing.active():
            billing.pricing()
            billing.init(conn)
        from .knowledge_studio import service as knowledge_studio
        if knowledge_studio.active():
            knowledge_studio.init(conn)
        from .agent_studio import service as studio
        if studio.active():
            studio.init(conn)
        from .workflows import service as workflows
        if workflows.active():
            workflows.init(conn)
        from .sandbox import service as sandbox
        if sandbox.active():
            sandbox.init(conn)
        from .supervisor import service as supervisor
        if supervisor.active():
            supervisor.init(conn)
        from .enterprise_pilot import service as pilot
        if pilot.active():
            pilot.init(conn)
        from .process_intelligence import service as intelligence
        if intelligence.active():
            intelligence.init(conn)
        from .designer import service as designer
        if designer.active():
            designer.init(conn)
        from .conversation import service as conversation
        if conversation.active():
            conversation.init(conn)
        from .marketplace import service as marketplace
        if marketplace.active():
            marketplace.init(conn)
    with triggers.db():
        pass
    from .integration_studio import service as integration_studio
    studio_enabled=integration_studio.active()
    if integrations.active():
        integrations.validate_config()
        with integrations.db() as conn:
            if studio_enabled:integration_studio.init(conn)
    with closing(_db()) as db, db:
        pass


class Heartbeat:
    def __init__(self, name):
        if name not in WORKERS:
            raise ValueError("Unknown worker.")
        self.path = heartbeat_dir() / (name + ".json") if os.getenv("STARTER_OPS_DIR") else None
        self.stop = threading.Event()
        self.thread = None

    def write(self, running):
        fd, tmp = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"running": running, "timestamp": time.time()}, f)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def tick(self):
        while not self.stop.wait(5):
            try:
                self.write(True)
            except OSError:
                # A stale heartbeat fails readiness; do not reveal paths.
                return

    def __enter__(self):
        if self.path:
            self.write(True)
            self.thread = threading.Thread(target=self.tick, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *_):
        if self.thread:
            self.stop.set()
            self.thread.join()
            self.write(False)


def run_loop(name, action, once=False):
    if once:
        action()
        return 0
    stop = threading.Event()
    old = {}
    def shutdown(*_):
        stop.set()
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            old[sig] = signal.signal(sig, shutdown)
        with Heartbeat(name):
            while not stop.is_set():
                if not action():
                    stop.wait(2)
        return 0
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def backup(destination):
    """Caller must stop all writers (including API) before this operation."""
    dbs = paths()
    destination = Path(destination).absolute()
    private(destination.parent, directory=True)
    if destination.exists() or destination.is_symlink():
        raise ValueError("Backup destination already exists.")
    with ExitStack() as stack:
        for path, suffix in ((dbs["jobs.sqlite3"], ".worker.lock"),
                             (dbs["jobs.sqlite3"], ".process-worker.lock"),
                             (dbs["jobs.sqlite3"], ".incident-delivery.lock"),
                             (dbs["triggers.sqlite3"], ".worker.lock")):
            stack.enter_context(FileLock(str(path) + suffix, timeout=0))
        stage = Path(tempfile.mkdtemp(prefix=".backup-", dir=destination.parent))
        try:
            manifest = {}
            for name, source in dbs.items():
                target = stage / name
                target.touch(mode=0o600, exist_ok=False)
                with closing(connect_ro(source)) as src, closing(sqlite3.connect(target)) as dst:
                    src.backup(dst)
                inspect_db(name, target, integrity=True, check_mode=False)
                manifest[name] = digest(target)
            file = stage / "manifest.json"
            file.touch(mode=0o600, exist_ok=False)
            file.write_text(json.dumps({"format": 1, "sha256": manifest}, sort_keys=True))
            verify(stage)
            stage.rename(destination)
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def verify(directory):
    directory = Path(directory).absolute()
    private(directory, directory=True)
    manifest = directory / "manifest.json"
    private(manifest)
    with manifest.open() as f:
        data = json.loads(f.read(4096))
    if data["format"] != 1 or set(data["sha256"]) != set(DB_ENV):
        raise ValueError("Invalid manifest.")
    for name, expected in data["sha256"].items():
        path = directory / name
        private(path)
        if digest(path) != expected:
            raise ValueError("Backup checksum mismatch.")
        inspect_db(name, path, integrity=True, check_mode=False)


def main(argv=None):
    from dotenv import load_dotenv
    load_dotenv(Path.cwd() / ".env", override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("preflight")
    commands.add_parser("identity-validate")
    commands.add_parser("operational-sample")
    portfolio=commands.add_parser("enterprise-portfolio")
    portfolio.add_argument("--days",type=int,choices=(1,7,30),default=7)
    commands.add_parser("incident-scan")
    commands.add_parser("incident-deliver")
    commands.add_parser("incident-outbox")
    iq=commands.add_parser("incident-quarantine")
    iq.add_argument("--offline-confirmed",required=True,action="store_true")
    for name in ("incident-list","incident-acknowledge"):
        ip=commands.add_parser(name)
        ip.add_argument("--scope",required=True)
        if name=="incident-acknowledge":
            ip.add_argument("--incident-id",required=True)
    for name in ("operational-report","operational-status"):
        op=commands.add_parser(name)
        op.add_argument("--days",type=int,choices=(1,7,30),default=7)
        if name=="operational-report":
            op.add_argument("--tenant",required=True)
    publish=commands.add_parser("marketplace-publish")
    publish.add_argument("--file",required=True)
    retire=commands.add_parser("marketplace-retire")
    retire.add_argument("--slug",required=True)
    retire.add_argument("--version",required=True,type=int)
    for operation in ("billing-open","billing-close","billing-report"):
        bp=commands.add_parser(operation)
        bp.add_argument("--tenant",required=True)
        bp.add_argument("--period",required=True)
    onboard=commands.add_parser("identity-onboard")
    onboard.add_argument("--tenant", required=True)
    onboard.add_argument("--principal", required=True)
    onboard.add_argument("--subject", required=True)
    onboard.add_argument("--offline-confirmed", required=True, action="store_true")
    qid=commands.add_parser("identity-purge")
    qid.add_argument("--offline-confirmed", required=True, action="store_true")
    q = commands.add_parser("integration-quarantine")
    q.add_argument("--offline-confirmed", required=True, action="store_true")
    b = commands.add_parser("backup")
    b.add_argument("--destination", required=True)
    b.add_argument("--offline-confirmed", required=True, action="store_true")
    v = commands.add_parser("verify")
    v.add_argument("--directory", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            report = preflight(integrity=True)
            print(json.dumps(report, sort_keys=True))
            return 0 if report["ready"] else 2
        if args.command=="enterprise-portfolio":
            from .command_center import service as command_center
            print(json.dumps(command_center.portfolio(args.days),sort_keys=True))
            return 0
        if args.command.startswith("incident-"):
            from .incidents import service as incidents
            if args.command=="incident-scan":
                result=incidents.scan()
            elif args.command=="incident-deliver":
                result=incidents.deliver()
            elif args.command=="incident-outbox":
                result=incidents.outbox_status()
            elif args.command=="incident-quarantine":
                result=incidents.quarantine()
            elif args.command=="incident-list":
                result=incidents.operator_list(args.scope)
            else:
                from .incidents.contracts import Ref
                result=incidents.operator_ack(args.scope,Ref(incident_id=args.incident_id).incident_id)
            print(json.dumps(result,sort_keys=True))
            return 2 if ((args.command=="incident-deliver" and (result["uncertain"] or result["blocked"])) or (args.command=="incident-scan" and result["report_errors"])) else 0
        if args.command in ("operational-sample","operational-report","operational-status"):
            from .operations import service as operations
            if args.command=="operational-sample":
                result=operations.sample()
            elif args.command=="operational-report":
                result=operations.operator_report(args.tenant,args.days)
            else:
                result=operations.operator_status(args.days)
            print(json.dumps(result,sort_keys=True))
            return 2 if args.command=="operational-sample" and not result["current_ready"] else 0
        if args.command in ("marketplace-publish","marketplace-retire"):
            from .marketplace import service as marketplace
            result=marketplace.publish_file(args.file) if args.command=="marketplace-publish" else marketplace.retire(args.slug,args.version)
            print(json.dumps(result,sort_keys=True))
            return 0
        if args.command in ("billing-open","billing-close","billing-report"):
            from .billing import service as billing
            operation={"billing-open":billing.open_period,"billing-close":billing.close_period,"billing-report":billing.operator_report}[args.command]
            report=operation(args.tenant,args.period)
            print(json.dumps(report,sort_keys=True))
            return 0
        elif args.command == "identity-onboard":
            from .iam.service import onboard
            onboard(tenant=args.tenant,principal=args.principal,subject=args.subject)
        elif args.command == "identity-validate":
            from .iam.service import preflight as identity_preflight
            identity_preflight()
        elif args.command == "identity-purge":
            from .iam.service import purge
            purge()
        elif args.command == "init":
            initialize()
        elif args.command == "integration-quarantine":
            from .integrations import store as integrations
            from .platform import store as jobs
            with FileLock(str(jobs.path()) + ".process-worker.lock", timeout=0):
                integrations.quarantine_restored()
        elif args.command == "backup":
            backup(args.destination)
        else:
            verify(args.directory)
        print(json.dumps({"status": "ok", "operation": args.command}))
        return 0
    except Exception:
        print(json.dumps({"status": "failed", "operation": args.command}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
