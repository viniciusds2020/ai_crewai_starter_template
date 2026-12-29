"""Authenticated local HTTP API for the CrewAI article-generation Flow."""
import os
import time
from pathlib import Path
from secrets import compare_digest

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.security import APIKeyHeader
from starlette.concurrency import run_in_threadpool

from .schemas import Article
from .memory import MemorySession, MemorySessionRequest, MemoryForgotten, MemoryCapacityError, memory_store
from .service import ArticleRequest, ServiceError, VERSION, generate_article
from .structured.contracts import DataCatalog, DataRequest, DataResult
from .structured.service import DataError, get_catalog, query_data

from .enterprise.contracts import EnterpriseStatus
from .enterprise.snapshot import status as enterprise_status

from .graph.service import GraphRequest, GraphResult, query_graph
from .settings import ConfigurationError

from .multimodal.contracts import MultimodalStatus
from .multimodal.snapshot import status as multimodal_status

from .governance.policy import enabled, authorize, GovernanceError, identity
from .governance.audit import summary as audit_summary
from .governance.knowledge_service import KnowledgeRequest, KnowledgeResult, query_knowledge
from .knowledge_studio import service as knowledge_studio
from .knowledge_studio.contracts import Inspect as KSInspect, Stage as KSStage, VersionInspect as KSVersionInspect, Publish as KSPublish, Withdraw as KSWithdraw, Evaluate as KSEvaluate
from .platform import store as jobs
from .platform.contracts import JobRequest, JobRef, Decision, JobStatus, JobList, Draft, PlanningDraft
from .automation.contracts import AutomationRequest, AutomationResult, HybridRequest, HybridResult
from .automation.service import run_automation, run_hybrid, AutomationError
from .workforce import store as workforce
from . import portal
from .operations import service as operations
from .incidents import service as incidents
from .incidents.contracts import Ref as IncidentRef
from .command_center import service as command_center
from .command_center.contracts import Period as CommandPeriod
from .iam import service as iam
from .billing import service as billing
from .billing.contracts import PeriodRef
from .marketplace import service as marketplace
from .marketplace.contracts import Ref as MarketplaceRef, Install as MarketplaceInstall
from .workflows import service as workflows
from .sandbox import service as sandbox
from .supervisor import service as supervisor
from .enterprise_pilot import service as pilot
from .enterprise_pilot.contracts import Create as PilotCreate, Ref as PilotRef, Decision as PilotDecision
from .process_intelligence import service as intelligence
from .process_intelligence.contracts import Report as IntelligenceReport, Window as IntelligenceWindow, Propose as ImprovementRequest, Ref as ImprovementRef, Decision as ImprovementDecision
from .supervisor.contracts import Create as SupervisorCreate, Ref as SupervisorRef, Retry as SupervisorRetry, Review as SupervisorReview, SpecialistDraft
from .sandbox.contracts import Run as SandboxRun, Ref as SandboxRef, Review as SandboxReview
from .designer import service as designer
from .designer.contracts import Describe, PlanJob, Compile
from .conversation import service as conversation
from .conversation.contracts import Create as ConversationCreate, Ref as ConversationRef, Turn as ConversationTurn, RevisionRef as ConversationRevision, Compile as ConversationCompile
from .agent_studio import service as agent_studio
from .agent_studio.contracts import AgentSpec, AgentRef, Create as AgentCreate, Update as AgentUpdate, Detail as AgentDetail, TestRun as AgentTestRun
from .workflows.contracts import Draft as WorkflowDraft, Create as WorkflowCreate, Ref as WorkflowRef, Update as WorkflowUpdate, Run as WorkflowRun
from .integrations import store as integrations
from .integration_studio import service as integration_studio
from .integration_studio.contracts import Create as MappingCreate, Ref as MappingRef, Update as MappingUpdate, DryRun as MappingDryRun, Submit as MappingSubmit
from .integrations.contracts import Proposal, Ref as IntegrationRef, Decision as IntegrationDecision
from .workforce.contracts import Catalog, MissionRequest, MissionRef, MissionDecision, MissionStatus, MissionList
from .saas import service as saas
from .saas.contracts import TenantPlan, UsageReport
from .processes import store as processes
from .processes.contracts import ProcessRequest, ProcessRef, ProcessDecision, ProcessSummary, ProcessStatus
from .triggers import store as triggers
from .triggers.connectors import from_csv
from .triggers.contracts import (ScheduleRequest, ScheduleStatus, ScheduleRef,
                                 RunRef, RunStatus, WebhookRequest, CSVRequest)

_ACTIONS = {
    "/v1/articles":"generate",
    "/v1/portal/session":"identity",
    "/v1/command-center/catalog":"identity", "/v1/command-center/dashboard":"saas_usage",
    "/v1/identity/members":"identity_admin", "/v1/identity/revoke":"identity_admin",
    **{"/v1/integration-studio/"+suffix:"integration_request" for suffix in ("catalog","mappings","detail","update","dry-run","submit")},
    **{"/v1/integrations/"+suffix:"integration_request" for suffix in ("catalog","requests","requests/status")},
    **{"/v1/integrations/"+suffix:"integration_review" for suffix in ("review/pending","review/preview","review/decision")},
    **{"/v1/workforce/"+suffix:"automation" for suffix in ("catalog","missions","missions/status","missions/decision")},
    "/v1/saas/plan":"saas_usage", "/v1/saas/usage":"saas_usage",
    "/v1/llmops/usage":"saas_usage", "/v1/operations/report":"saas_usage",
    "/v1/incidents":"saas_usage", "/v1/incidents/acknowledge":"incident_manage",
    "/v1/billing/periods":"saas_usage", "/v1/billing/statement":"saas_usage",
    **{"/v1/agent-studio"+suffix:"generate" for suffix in ("","/validate","/detail","/update","/publish","/test")},
    **{"/v1/conversations"+suffix:"automation" for suffix in ("","/detail","/turn","/compile")},
    "/v1/conversations/plan":"generate",
    "/v1/designer/preview":"automation", "/v1/designer/plan":"generate", "/v1/designer/compile":"automation",
    **{"/v1/enterprise-pilot/"+suffix:"automation" for suffix in ("candidates","create","detail")},
    **{"/v1/enterprise-pilot/review/"+suffix:"sandbox_review" for suffix in ("candidates","detail","decision")},
    **{"/v1/process-intelligence/"+suffix:"automation" for suffix in ("report","propose","proposals","detail")},
    "/v1/process-intelligence/tenant":"saas_usage",
    **{"/v1/process-intelligence/review/"+suffix:"sandbox_review" for suffix in ("pending","detail","decision")},
    **{"/v1/supervisor/"+suffix:"generate" for suffix in ("cases","create","detail","retry","request-review")},
    **{"/v1/supervisor/review/"+suffix:"sandbox_review" for suffix in ("pending","detail","decision")},
    **{"/v1/sandbox/"+suffix:"automation" for suffix in ("reports","run","detail","request-review")},
    **{"/v1/sandbox/review/"+suffix:"sandbox_review" for suffix in ("pending","detail","decision")},
    **{"/v1/workflows"+suffix:"automation" for suffix in ("","/validate","/detail","/update","/run")},
    **{"/v1/marketplace/"+suffix:"automation" for suffix in ("catalog","detail","install","installations")},
    "/v1/automations/run":"automation", "/v1/automations/hybrid":"generate",
    **{"/v1/processes"+suffix:"automation" for suffix in ("","/status","/decision","/cancel")},
    **{"/v1/triggers/"+suffix:"automation" for suffix in (
        "schedules","schedules/status","schedules/cancel","webhook","csv","runs","runs/status")},
    "/v1/memory/sessions":"memory", "/v1/memory/sessions/forget":"memory",
    "/v1/data/catalog":"catalog", "/v1/data/query":"data_query",
    "/v1/graph/query":"graph", "/v1/knowledge/query":"knowledge",
    **{"/v1/knowledge-studio/"+suffix:"knowledge" for suffix in ("catalog","inspect","evaluate")},
    **{"/v1/knowledge-studio/"+suffix:"knowledge_manage" for suffix in ("slots","stage","version","publish","withdraw")},
    "/v1/enterprise/status":"status_global", "/v1/multimodal/status":"status_global",
    **{"/v1/jobs"+suffix:"generate" for suffix in ("","/status","/preview","/decision","/cancel","/result")},
    "/v1/governance/identity":"identity", "/v1/governance/audit":"audit",
}

security = APIKeyHeader(name="X-API-Key", auto_error=False)
_STATUS = {
    "forbidden": 403, "configuration": 503, "busy": 429,
    "invalid_article": 502, "missing_sources": 502, "execution": 502, "memory_session": 404,
}


def create_app(api_key: str | None = None) -> FastAPI:
    """Create an API with a separate service key (never the Groq credential)."""
    if api_key is None:
        load_dotenv(dotenv_path=Path.cwd() / ".env", override=False)
        api_key = os.getenv("STARTER_API_KEY", "")
    key = api_key.strip()

    app = FastAPI(title="CrewAI Starter Template API", version=VERSION)

    async def require_key(request: Request, provided: str | None = Depends(security)):
        # Async yield dependency sets ContextVar in the request context. FastAPI
        # copies it to synchronous endpoint workers, then resets it on exit.
        try:
            if enabled():
                action = _ACTIONS.get(request.url.path, "unknown")
                if provided is None and request.headers.get("X-Portal-Session") is not None:
                    with iam.browser_authorize(request, action) as access:
                        request.state.operational_tenant = access.tenant.id
                        yield
                else:
                    with authorize(provided, action) as access:
                        request.state.operational_tenant = access.tenant.id
                        yield
            else:
                if len(key) < 32 or key == "your_local_service_key_here":
                    raise HTTPException(503, detail="Service API key is not configured.")
                if not provided or not compare_digest(provided.encode(), key.encode()):
                    raise HTTPException(401, detail="Invalid or missing service API key.")
                yield
        except GovernanceError as exc:
            raise HTTPException(exc.status, detail=str(exc)) from None

    @app.middleware("http")
    async def private_api_cache(request: Request, call_next):
        track = (os.getenv("STARTER_OPERATIONAL_OBSERVABILITY") == "on"
                 and request.url.path in _ACTIONS and request.url.path not in ("/v1/operations/report","/v1/incidents","/v1/incidents/acknowledge","/v1/command-center/catalog","/v1/command-center/dashboard"))
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            tenant = getattr(request.state, "operational_tenant", None)
            if track and tenant:
                await run_in_threadpool(operations.observe_safely, tenant, status,
                                        (time.perf_counter()-started)*1000)
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(GovernanceError)
    async def governance_error(_: Request, exc: GovernanceError):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, __: RequestValidationError):
        # Do not echo incoming request bodies or accidental credential fields.
        return JSONResponse(status_code=422, content={"detail": "Invalid article request."})

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        """Process liveness only; does not check Groq availability."""
        return {"status": "ok", "version": VERSION}

    @app.get("/ready", tags=["health"])
    def readiness():
        """Generic readiness; operator details available only via CLI."""
        from .ops import preflight
        ready = preflight()["ready"]
        return JSONResponse(status_code=200 if ready else 503,
                            content={"status": "ready" if ready else "not_ready"},
                            headers={"Cache-Control": "no-store"})

    @app.post(
        "/v1/articles", response_model=Article, tags=["articles"],
        dependencies=[Depends(require_key)],
        responses={401: {"description": "Missing or invalid service key"},
                   404: {"description": "Unknown or expired memory session"},
                   422: {"description": "Invalid request"},
                   429: {"description": "Generation already running"},
                   502: {"description": "Generation failed"},
                   503: {"description": "Service not configured"}},
    )
    def create_article(request: ArticleRequest) -> Article:
        try:
            return generate_article(request)
        except ServiceError as exc:
            headers = {"Retry-After": "5"} if exc.code == "busy" else None
            raise HTTPException(
                _STATUS[exc.code], detail={"code": exc.code, "message": str(exc)},
                headers=headers,
            ) from None

    @app.post("/v1/memory/sessions", response_model=MemorySession, tags=["memory"],
              dependencies=[Depends(require_key)], status_code=201)
    def create_memory_session() -> MemorySession:
        try:
            return memory_store.create()
        except MemoryCapacityError:
            raise HTTPException(429, detail="Memory session capacity reached.") from None

    @app.post("/v1/memory/sessions/forget", response_model=MemoryForgotten, tags=["memory"],
              dependencies=[Depends(require_key)])
    def forget_memory_session(request: MemorySessionRequest) -> MemoryForgotten:
        return MemoryForgotten(forgotten=memory_store.forget(request.memory_session))

    def data_error(exc):
        status = {"configuration":503, "busy":429, "invalid_sql":422,
                  "planning_failed":502, "query_failed":502}[exc.code]
        return HTTPException(status,detail={"code":exc.code,"message":str(exc)})

    @app.get("/v1/data/catalog",response_model=DataCatalog,tags=["structured-data"],
             dependencies=[Depends(require_key)])
    def data_catalog():
        try:
            return get_catalog()
        except DataError as exc:
            raise data_error(exc) from None

    @app.post("/v1/data/query",response_model=DataResult,tags=["structured-data"],
              dependencies=[Depends(require_key)])
    def data_query(request:DataRequest):
        try:
            return query_data(request)
        except DataError as exc:
            raise data_error(exc) from None

    @app.get("/v1/enterprise/status", response_model=EnterpriseStatus, tags=["enterprise"],
             dependencies=[Depends(require_key)])
    def get_enterprise_status():
        return enterprise_status()

    @app.post("/v1/graph/query", response_model=GraphResult, tags=["knowledge-graph"],
              dependencies=[Depends(require_key)])
    def graph_query(request: GraphRequest):
        try:
            return query_graph(request)
        except ConfigurationError:
            raise HTTPException(503, detail="Knowledge graph unavailable; check corpus and limits.") from None

    @app.get("/v1/multimodal/status", response_model=MultimodalStatus, tags=["multimodal"],
             dependencies=[Depends(require_key)])
    def get_multimodal_status():
        return multimodal_status()

    @app.post("/v1/knowledge/query",response_model=KnowledgeResult,tags=["knowledge"],
              dependencies=[Depends(require_key)])
    def knowledge_query(request:KnowledgeRequest):
        try:
            return query_knowledge(request)
        except GovernanceError:
            raise
        except ConfigurationError:
            raise HTTPException(503,detail="Knowledge corpus unavailable.") from None

    @app.get("/v1/governance/identity",tags=["governance"],dependencies=[Depends(require_key)])
    def get_identity():
        return identity()

    @app.get("/v1/governance/audit",tags=["governance"],dependencies=[Depends(require_key)])
    def get_audit():
        return audit_summary()

    @app.exception_handler(jobs.JobError)
    async def job_error(_: Request, exc: jobs.JobError):
        return JSONResponse(status_code=exc.status, content={"detail":str(exc)})

    @app.exception_handler(AutomationError)
    async def automation_error(_: Request, exc: AutomationError):
        return JSONResponse(status_code=429 if exc.code == "busy" else 502,
                            content={"detail": str(exc)})

    @app.post("/v1/automations/run", response_model=AutomationResult,
              tags=["automations"], dependencies=[Depends(require_key)])
    def automation_run(request: AutomationRequest):
        return run_automation(request)

    @app.post("/v1/automations/hybrid", response_model=HybridResult,
              tags=["automations"], dependencies=[Depends(require_key)])
    def automation_hybrid(request: HybridRequest):
        try:
            return run_hybrid(request)
        except GovernanceError:
            raise
        except ConfigurationError:
            raise HTTPException(503, detail="Model gateway not configured.") from None

    @app.exception_handler(triggers.TriggerError)
    async def trigger_error(_: Request, exc: triggers.TriggerError):
        return JSONResponse(status_code=exc.status, content={"detail":str(exc)})

    @app.post("/v1/triggers/schedules", response_model=ScheduleStatus, status_code=201,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def create_schedule(request: ScheduleRequest):
        return triggers.create_schedule(request)

    @app.get("/v1/triggers/schedules", response_model=list[ScheduleStatus],
             tags=["triggers"], dependencies=[Depends(require_key)])
    def list_schedules():
        return triggers.list_schedules()

    @app.post("/v1/triggers/schedules/status", response_model=ScheduleStatus,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def get_schedule(request: ScheduleRef):
        return triggers.schedule_status(request.schedule_id)

    @app.post("/v1/triggers/schedules/cancel", response_model=ScheduleStatus,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def cancel_schedule(request: ScheduleRef):
        return triggers.cancel(request.schedule_id)

    @app.post("/v1/triggers/webhook", response_model=RunStatus, status_code=202,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def automation_webhook(request: WebhookRequest):
        return triggers.enqueue("webhook", request.event_id, request.automation)

    @app.post("/v1/triggers/csv", response_model=RunStatus, status_code=202,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def automation_csv(request: CSVRequest):
        try:
            automation = from_csv(request)
        except ValueError:
            raise HTTPException(422, detail="Invalid CSV input.") from None
        return triggers.enqueue("csv", request.event_id, automation)

    @app.get("/v1/triggers/runs", response_model=list[RunStatus],
             tags=["triggers"], dependencies=[Depends(require_key)])
    def list_trigger_runs():
        return triggers.list_runs()

    @app.post("/v1/triggers/runs/status", response_model=RunStatus,
              tags=["triggers"], dependencies=[Depends(require_key)])
    def get_trigger_run(request: RunRef):
        return triggers.run_status(request.run_id)

    @app.exception_handler(processes.ProcessError)
    async def process_error(_: Request, exc: processes.ProcessError):
        return JSONResponse(status_code=exc.status, content={"detail":str(exc)})

    @app.post("/v1/processes", response_model=ProcessStatus, status_code=202,
              tags=["processes"], dependencies=[Depends(require_key)])
    def create_process(request: ProcessRequest):
        return processes.submit(request)

    @app.get("/v1/processes", response_model=list[ProcessSummary],
             tags=["processes"], dependencies=[Depends(require_key)])
    def list_processes():
        return processes.list_processes()

    @app.post("/v1/processes/status", response_model=ProcessStatus,
              tags=["processes"], dependencies=[Depends(require_key)])
    def process_status(request: ProcessRef):
        return processes.status(request.process_id)

    @app.post("/v1/processes/decision", response_model=ProcessStatus,
              tags=["processes"], dependencies=[Depends(require_key)])
    def decide_process(request: ProcessDecision):
        return processes.decide(request)

    @app.post("/v1/processes/cancel", response_model=ProcessStatus,
              tags=["processes"], dependencies=[Depends(require_key)])
    def cancel_process(request: ProcessRef):
        return processes.cancel(request.process_id)

    @app.get("/v1/marketplace/catalog", tags=["marketplace"], dependencies=[Depends(require_key)])
    def marketplace_catalog():
        return marketplace.catalog()

    @app.post("/v1/marketplace/detail", tags=["marketplace"], dependencies=[Depends(require_key)])
    def marketplace_detail(request: MarketplaceRef):
        return marketplace.detail(request)

    @app.post("/v1/marketplace/install", tags=["marketplace"], dependencies=[Depends(require_key)], status_code=201)
    def marketplace_install(request: MarketplaceInstall):
        return marketplace.install(request)

    @app.get("/v1/marketplace/installations", tags=["marketplace"], dependencies=[Depends(require_key)])
    def marketplace_installations():
        return marketplace.installations()

    @app.get("/v1/knowledge-studio/catalog",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_catalog():
        return knowledge_studio.catalog()

    @app.post("/v1/knowledge-studio/inspect",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_inspect(request:KSInspect):
        return knowledge_studio.inspect(request)

    @app.post("/v1/knowledge-studio/evaluate",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_evaluate(request:KSEvaluate):
        return knowledge_studio.evaluate(request)

    @app.get("/v1/knowledge-studio/slots",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_slots():
        return knowledge_studio.slots()

    @app.post("/v1/knowledge-studio/stage",tags=["knowledge-studio"],dependencies=[Depends(require_key)],status_code=201)
    def ks_stage(request:KSStage):
        return knowledge_studio.stage(request)

    @app.post("/v1/knowledge-studio/version",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_version(request:KSVersionInspect):
        return knowledge_studio.inspect_version(request)

    @app.post("/v1/knowledge-studio/publish",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_publish(request:KSPublish):
        return knowledge_studio.publish(request)

    @app.post("/v1/knowledge-studio/withdraw",tags=["knowledge-studio"],dependencies=[Depends(require_key)])
    def ks_withdraw(request:KSWithdraw):
        return knowledge_studio.withdraw(request)

    @app.get("/v1/conversations",tags=["conversation-studio"],dependencies=[Depends(require_key)])
    def conversation_list():
        return conversation.list_conversations()

    @app.post("/v1/conversations",tags=["conversation-studio"],dependencies=[Depends(require_key)],status_code=201)
    def conversation_create(request:ConversationCreate):
        return conversation.create(request)

    @app.post("/v1/conversations/detail",tags=["conversation-studio"],dependencies=[Depends(require_key)])
    def conversation_detail(request:ConversationRef):
        return conversation.detail(request)

    @app.post("/v1/conversations/turn",tags=["conversation-studio"],dependencies=[Depends(require_key)])
    def conversation_turn(request:ConversationTurn):
        return conversation.turn(request)

    @app.post("/v1/conversations/plan",tags=["conversation-studio"],dependencies=[Depends(require_key)],response_model=JobStatus,status_code=202)
    def conversation_plan(request:ConversationRevision):
        return conversation.plan(request)

    @app.post("/v1/conversations/compile",tags=["conversation-studio"],dependencies=[Depends(require_key)])
    def conversation_compile(request:ConversationCompile):
        return conversation.compile_current(request)

    @app.post("/v1/designer/preview",tags=["designer"],dependencies=[Depends(require_key)])
    def designer_preview(request:Describe):
        return designer.preview(request)

    @app.post("/v1/designer/plan",response_model=JobStatus,tags=["designer"],dependencies=[Depends(require_key)],status_code=202)
    def designer_plan(request:PlanJob):
        return designer.queue(request)

    @app.post("/v1/designer/compile",tags=["designer"],dependencies=[Depends(require_key)])
    def designer_compile(request:Compile):
        return designer.compile_intent(request)

    @app.get("/v1/agent-studio",tags=["agent-studio"],dependencies=[Depends(require_key)])
    def agents_list():
        return agent_studio.list_agents()

    @app.post("/v1/agent-studio/validate",tags=["agent-studio"],dependencies=[Depends(require_key)])
    def agents_validate(request:AgentSpec):
        return agent_studio.validate(request)

    @app.post("/v1/agent-studio",tags=["agent-studio"],dependencies=[Depends(require_key)],status_code=201)
    def agents_create(request:AgentCreate):
        return agent_studio.create(request)

    @app.post("/v1/agent-studio/detail",tags=["agent-studio"],dependencies=[Depends(require_key)])
    def agents_detail(request:AgentDetail):
        return agent_studio.detail(request)

    @app.post("/v1/agent-studio/update",tags=["agent-studio"],dependencies=[Depends(require_key)])
    def agents_update(request:AgentUpdate):
        return agent_studio.update(request)

    @app.post("/v1/agent-studio/publish",tags=["agent-studio"],dependencies=[Depends(require_key)])
    def agents_publish(request:AgentRef):
        return agent_studio.publish(request)

    @app.post("/v1/agent-studio/test",tags=["agent-studio"],dependencies=[Depends(require_key)],status_code=202)
    def agents_test(request:AgentTestRun):
        return agent_studio.test_run(request)

    @app.get("/v1/enterprise-pilot/candidates",tags=["enterprise-pilot"],dependencies=[Depends(require_key)])
    def pilot_candidates():
        return {"candidates":pilot.list_candidates()}

    @app.post("/v1/enterprise-pilot/create",tags=["enterprise-pilot"],dependencies=[Depends(require_key)],status_code=201)
    def pilot_create(request:PilotCreate):
        return pilot.create(request)

    @app.post("/v1/enterprise-pilot/detail",tags=["enterprise-pilot"],dependencies=[Depends(require_key)])
    def pilot_detail(request:PilotRef):
        return pilot.detail(request)

    @app.get("/v1/enterprise-pilot/review/candidates",tags=["enterprise-pilot"],dependencies=[Depends(require_key)])
    def pilot_review_candidates():
        return {"candidates":pilot.list_candidates(review=True)}

    @app.post("/v1/enterprise-pilot/review/detail",tags=["enterprise-pilot"],dependencies=[Depends(require_key)])
    def pilot_review_detail(request:PilotRef):
        return pilot.detail(request,review=True)

    @app.post("/v1/enterprise-pilot/review/decision",tags=["enterprise-pilot"],dependencies=[Depends(require_key)])
    def pilot_decision(request:PilotDecision):
        return pilot.decide(request)

    @app.post("/v1/process-intelligence/report",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_report(request:IntelligenceReport):
        return intelligence.workflow_report(request)

    @app.post("/v1/process-intelligence/tenant",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_tenant(request:IntelligenceWindow):
        return intelligence.tenant_report(request)

    @app.post("/v1/process-intelligence/propose",tags=["process-intelligence"],dependencies=[Depends(require_key)],status_code=201)
    def intelligence_propose(request:ImprovementRequest):
        return intelligence.propose(request)

    @app.get("/v1/process-intelligence/proposals",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_proposals():
        return intelligence.list_proposals()

    @app.post("/v1/process-intelligence/detail",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_detail(request:ImprovementRef):
        return intelligence.detail(request)

    @app.get("/v1/process-intelligence/review/pending",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_pending():
        return intelligence.list_proposals(review=True)

    @app.post("/v1/process-intelligence/review/detail",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_review_detail(request:ImprovementRef):
        return intelligence.detail(request,review=True)

    @app.post("/v1/process-intelligence/review/decision",tags=["process-intelligence"],dependencies=[Depends(require_key)])
    def intelligence_review_decision(request:ImprovementDecision):
        return intelligence.decide(request)

    @app.get("/v1/supervisor/cases",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_cases():
        return supervisor.list_cases()

    @app.post("/v1/supervisor/create",tags=["supervisor"],dependencies=[Depends(require_key)],status_code=202)
    def supervisor_create(request:SupervisorCreate):
        return supervisor.create(request)

    @app.post("/v1/supervisor/detail",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_detail(request:SupervisorRef):
        return supervisor.detail(request)

    @app.post("/v1/supervisor/retry",tags=["supervisor"],dependencies=[Depends(require_key)],status_code=202)
    def supervisor_retry(request:SupervisorRetry):
        return supervisor.retry(request)

    @app.post("/v1/supervisor/request-review",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_request_review(request:SupervisorRef):
        return supervisor.submit_review(request)

    @app.get("/v1/supervisor/review/pending",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_pending():
        return supervisor.list_cases(review=True)

    @app.post("/v1/supervisor/review/detail",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_review_detail(request:SupervisorRef):
        return supervisor.detail(request,review=True)

    @app.post("/v1/supervisor/review/decision",tags=["supervisor"],dependencies=[Depends(require_key)])
    def supervisor_decision(request:SupervisorReview):
        return supervisor.decide(request)

    @app.get("/v1/sandbox/reports",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_reports():
        return sandbox.list_reports()

    @app.post("/v1/sandbox/run",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_run(request:SandboxRun):
        return sandbox.run(request)

    @app.post("/v1/sandbox/detail",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_detail(request:SandboxRef):
        return sandbox.detail(request)

    @app.post("/v1/sandbox/request-review",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_request_review(request:SandboxRef):
        return sandbox.request_review(request)

    @app.get("/v1/sandbox/review/pending",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_review_pending():
        return sandbox.list_reports(review=True)

    @app.post("/v1/sandbox/review/detail",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_review_detail(request:SandboxRef):
        return sandbox.detail(request,review=True)

    @app.post("/v1/sandbox/review/decision",tags=["sandbox"],dependencies=[Depends(require_key)])
    def sandbox_review_decision(request:SandboxReview):
        return sandbox.decision(request)

    @app.get("/v1/workflows", tags=["workflows"], dependencies=[Depends(require_key)])
    def workflow_list():
        return workflows.list_designs()

    @app.post("/v1/workflows/validate", tags=["workflows"], dependencies=[Depends(require_key)])
    def workflow_validate(request: WorkflowDraft):
        return workflows.validate(request)

    @app.post("/v1/workflows", tags=["workflows"], dependencies=[Depends(require_key)], status_code=201)
    def workflow_create(request: WorkflowCreate):
        return workflows.create(request)

    @app.post("/v1/workflows/detail", tags=["workflows"], dependencies=[Depends(require_key)])
    def workflow_detail(request: WorkflowRef):
        return workflows.get(request)

    @app.post("/v1/workflows/update", tags=["workflows"], dependencies=[Depends(require_key)])
    def workflow_update(request: WorkflowUpdate):
        return workflows.update(request)

    @app.post("/v1/workflows/run", tags=["workflows"], dependencies=[Depends(require_key)], status_code=202)
    def workflow_run(request: WorkflowRun):
        return workflows.run(request)

    @app.get("/v1/billing/periods", tags=["billing"], dependencies=[Depends(require_key)])
    def billing_periods():
        return billing.list_periods()

    @app.post("/v1/billing/statement", tags=["billing"], dependencies=[Depends(require_key)])
    def billing_statement(request: PeriodRef):
        return billing.statement(request)

    @app.get("/v1/command-center/catalog", tags=["command-center"], dependencies=[Depends(require_key)])
    def command_catalog():
        return command_center.catalogue()

    @app.post("/v1/command-center/dashboard", tags=["command-center"], dependencies=[Depends(require_key)])
    def command_dashboard(request: CommandPeriod):
        return command_center.dashboard(request.days)

    @app.get("/v1/incidents", tags=["incidents"], dependencies=[Depends(require_key)])
    def incident_list():
        return incidents.list_current()

    @app.post("/v1/incidents/acknowledge", tags=["incidents"], dependencies=[Depends(require_key)])
    def incident_ack(request: IncidentRef):
        return incidents.acknowledge(request.incident_id)

    @app.post("/v1/operations/report", tags=["operations"], dependencies=[Depends(require_key)])
    def operational_report(request: operations.ReportRequest):
        return operations.report(request.days)

    @app.get("/v1/saas/plan", response_model=TenantPlan, tags=["saas"],
             dependencies=[Depends(require_key)])
    def tenant_plan():
        return saas.plan()

    @app.get("/v1/saas/usage", response_model=UsageReport, tags=["saas"],
             dependencies=[Depends(require_key)])
    def tenant_usage():
        return saas.usage()

    @app.exception_handler(workforce.MissionError)
    async def mission_error(_: Request, exc: workforce.MissionError):
        return JSONResponse(status_code=exc.status, content={"detail":str(exc)})

    @app.get("/v1/workforce/catalog", response_model=Catalog, tags=["workforce"],
             dependencies=[Depends(require_key)])
    def workforce_catalog():
        return workforce.catalog()

    @app.post("/v1/workforce/missions", response_model=MissionStatus, status_code=202,
              tags=["workforce"], dependencies=[Depends(require_key)])
    def submit_mission(request: MissionRequest):
        return workforce.submit(request)

    @app.get("/v1/workforce/missions", response_model=MissionList, tags=["workforce"],
             dependencies=[Depends(require_key)])
    def list_missions():
        return workforce.list_missions()

    @app.post("/v1/workforce/missions/status", response_model=MissionStatus,
              tags=["workforce"], dependencies=[Depends(require_key)])
    def mission_status(request: MissionRef):
        return workforce.status(request.mission_id)

    @app.post("/v1/workforce/missions/decision", response_model=MissionStatus,
              tags=["workforce"], dependencies=[Depends(require_key)])
    def decide_mission(request: MissionDecision):
        try:
            return workforce.decide(request)
        except GovernanceError:
            raise
        except ConfigurationError:
            raise HTTPException(503,detail="Model gateway not configured.") from None

    @app.exception_handler(integrations.IntegrationError)
    async def integration_error(_: Request, exc: integrations.IntegrationError):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.get("/v1/llmops/usage",tags=["llmops"],dependencies=[Depends(require_key)])
    def llmops_usage():
        from .llmops.service import usage
        try:
            return usage()
        except GovernanceError as exc:
            raise HTTPException(exc.status,detail=str(exc)) from None
        except ConfigurationError:
            raise HTTPException(503,detail="LLMOps profile unavailable.") from None

    @app.get("/v1/integration-studio/catalog",tags=["integration-studio"],dependencies=[Depends(require_key)])
    def studio_connector_catalog():
        return integration_studio.catalog()

    @app.get("/v1/integration-studio/mappings",tags=["integration-studio"],dependencies=[Depends(require_key)])
    def studio_mappings():
        return integration_studio.list_mappings()

    @app.post("/v1/integration-studio/mappings",tags=["integration-studio"],dependencies=[Depends(require_key)],status_code=201)
    def studio_mapping_create(request:MappingCreate):
        return integration_studio.create(request)

    @app.post("/v1/integration-studio/detail",tags=["integration-studio"],dependencies=[Depends(require_key)])
    def studio_mapping_detail(request:MappingRef):
        return integration_studio.detail(request)

    @app.post("/v1/integration-studio/update",tags=["integration-studio"],dependencies=[Depends(require_key)])
    def studio_mapping_update(request:MappingUpdate):
        return integration_studio.update(request)

    @app.post("/v1/integration-studio/dry-run",tags=["integration-studio"],dependencies=[Depends(require_key)])
    def studio_mapping_dry_run(request:MappingDryRun):
        return integration_studio.dry_run(request)

    @app.post("/v1/integration-studio/submit",tags=["integration-studio"],dependencies=[Depends(require_key)],status_code=202)
    def studio_submit(request:MappingSubmit):
        return integration_studio.submit(request)

    @app.get("/v1/integrations/catalog", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_catalog():
        return integrations.catalog()

    @app.get("/v1/integrations/requests", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_list():
        return integrations.list_requests()

    @app.post("/v1/integrations/requests", tags=["integrations"], dependencies=[Depends(require_key)], status_code=202)
    def integration_submit(request: Proposal):
        return integrations.submit(request)

    @app.post("/v1/integrations/requests/status", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_status(request: IntegrationRef):
        return integrations.status(request.request_id)

    @app.get("/v1/integrations/review/pending", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_pending():
        return integrations.pending()

    @app.post("/v1/integrations/review/preview", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_preview(request: IntegrationRef):
        return integrations.preview(request.request_id)

    @app.post("/v1/integrations/review/decision", tags=["integrations"], dependencies=[Depends(require_key)])
    def integration_decide(request: IntegrationDecision):
        return integrations.decide(request)

    @app.get("/v1/identity/options", tags=["identity"])
    def identity_options():
        try:
            portal.available()
            # Only feature availability is public, never mappings or provider config.
            if iam.active():
                iam.load()
            return {"sso": iam.active()}
        except GovernanceError as exc:
            raise HTTPException(exc.status, detail=str(exc)) from None

    @app.post("/v1/identity/start", tags=["identity"])
    def identity_start(request: Request):
        return iam.begin(request)

    @app.get("/v1/identity/callback", include_in_schema=False)
    def identity_callback(request: Request):
        try:
            return iam.callback(request)
        except GovernanceError:
            # No provider query strings, errors, tokens or codes in the UI.
            from fastapi.responses import RedirectResponse
            response = RedirectResponse("/portal?auth=failed", status_code=303, headers=portal.HEADERS)
            iam.delete_cookie(response, iam.STATE)
            return response

    @app.post("/v1/identity/logout", tags=["identity"])
    def identity_logout(request: Request):
        return iam.logout(request)

    @app.get("/v1/identity/members", tags=["identity"], dependencies=[Depends(require_key)])
    def identity_members():
        return iam.members()

    @app.post("/v1/identity/revoke", tags=["identity"], dependencies=[Depends(require_key)])
    def identity_revoke(request: iam.Revoke):
        return iam.revoke(request)

    @app.get("/portal", include_in_schema=False)
    def client_portal():
        try:
            return portal.asset("index.html")
        except GovernanceError as exc:
            raise HTTPException(exc.status,detail=str(exc)) from None

    @app.get("/portal/{asset_name}", include_in_schema=False)
    def client_portal_asset(asset_name: str):
        try:
            if asset_name not in {"portal.css","portal.js","workflow.js","marketplace.js","service-studio.js","agent-studio.js","knowledge-studio.js","workflow-designer.js","conversation-studio.js","integration-studio.js","sandbox.js","supervisor.js","process-intelligence.js","enterprise-pilot.js"}:
                raise HTTPException(404,detail="Asset unavailable.")
            return portal.asset(asset_name)
        except GovernanceError as exc:
            raise HTTPException(exc.status,detail=str(exc)) from None

    @app.get("/v1/portal/session",tags=["portal"],dependencies=[Depends(require_key)])
    def portal_session():
        return portal.session()

    @app.get("/workforce", response_class=HTMLResponse, include_in_schema=False)
    def workforce_console():
        return HTMLResponse((Path(__file__).parent/"workforce"/"console.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                                     "Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'","Referrer-Policy":"no-referrer"})

    @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
    def admin():
        # Public static shell only. All job data requires the authenticated API.
        return HTMLResponse((Path(__file__).parent/"platform"/"admin.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
                                     "Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})

    @app.post("/v1/jobs",response_model=JobStatus,status_code=202,dependencies=[Depends(require_key)],tags=["jobs"])
    def submit_job(request:JobRequest):
        try:
            return jobs.submit(request)
        except GovernanceError:
            raise
        except ConfigurationError:
            raise HTTPException(503,detail="Model gateway not configured.") from None

    @app.get("/v1/jobs",response_model=JobList,dependencies=[Depends(require_key)],tags=["jobs"])
    def list_jobs():
        return jobs.list_jobs()

    @app.post("/v1/jobs/status",response_model=JobStatus,dependencies=[Depends(require_key)],tags=["jobs"])
    def job_status(request:JobRef):
        return jobs.status(request.job_id)

    @app.post("/v1/jobs/preview",response_model=Draft|PlanningDraft|SpecialistDraft,dependencies=[Depends(require_key)],tags=["jobs"])
    def job_preview(request:JobRef):
        return jobs.draft(request.job_id)

    @app.post("/v1/jobs/decision",response_model=JobStatus,dependencies=[Depends(require_key)],tags=["jobs"])
    def job_decision(request:Decision):
        return jobs.decide(request)

    @app.post("/v1/jobs/cancel",response_model=JobStatus,dependencies=[Depends(require_key)],tags=["jobs"])
    def cancel_job(request:JobRef):
        return jobs.cancel(request.job_id)

    @app.post("/v1/jobs/result",response_model=Draft|PlanningDraft|SpecialistDraft,dependencies=[Depends(require_key)],tags=["jobs"])
    def job_result(request:JobRef):
        return jobs.draft(request.job_id,approved=True)

    return app


app = create_app()
