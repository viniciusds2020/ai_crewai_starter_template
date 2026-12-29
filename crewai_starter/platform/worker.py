"""Dedicated worker process; no credentials stored in queued records."""
import argparse
import os
import math
from contextlib import contextmanager
from filelock import FileLock,Timeout
from ..governance.policy import enabled,authorize,read_policy,GovernanceError,screen_model
from ..settings import Settings,ConfigurationError
from ..service import generate_article,ServiceError
from ..observability import collect_usage
from ..llmops import budget
from .contracts import JobRequest,Draft,PlanningDraft,Usage
from ..supervisor.contracts import SpecialistDraft
from .supervisor import review
from . import store
from ..saas.limits import worker_model_scope, effective_token_limit


@contextmanager
def job_authorization(row):
    if not enabled():
        if (row["tenant"],row["principal"],row["revision"])!=("local","local","local"):
            raise GovernanceError(403,"Job identity mismatch.")
        yield
        return
    policy,revision=read_policy()
    principal=next((p for p in policy.principals if p.id==row["principal"] and p.tenant==row["tenant"]),None)
    if not principal or revision!=row["revision"]:
        raise GovernanceError(403,"Job authorization changed.")
    with authorize(os.getenv(principal.key_env),"generate") as access:
        if not access or (access.principal.id,access.principal.tenant,access.revision)!=(row["principal"],row["tenant"],row["revision"]):
            raise GovernanceError(403,"Job authorization changed.")
        yield
        if read_policy()[1]!=row["revision"]:
            raise GovernanceError(403,"Job authorization changed.")


def usage(totals):
    if not totals["reports"] or totals["incomplete"]:
        return Usage(reports=totals["reports"],incomplete=totals["incomplete"])
    cost=None
    try:
        rates=[float(os.environ[k]) for k in ("STARTER_INPUT_USD_PER_MTOK","STARTER_OUTPUT_USD_PER_MTOK")]
        if all(math.isfinite(r) and 0<=r<=1e6 for r in rates):
            cost=(totals["prompt_tokens"]*rates[0]+totals["completion_tokens"]*rates[1])/1e6
    except (KeyError,ValueError):
        pass
    return Usage(**totals,estimated_cost_usd=cost)


def _integer(name,default,minimum,maximum):
    try:
        value=int(os.getenv(name,str(default)))
        if minimum<=value<=maximum:
            return value
    except ValueError:
        pass
    raise ConfigurationError("Invalid worker budget configuration.")


def execute(row,token_limit):
    result,error=None,None
    profile=None
    attempted=False
    minimum_reports=2
    b=None
    with collect_usage() as totals:
        try:
            if row.get("billing_ineligible"):
                raise GovernanceError(403,"Job was ineligible at billing claim.")
            with job_authorization(row), worker_model_scope():
                token_limit=effective_token_limit(token_limit)
                settings=Settings.from_env()
                profile=budget.profile_for(settings)
                if settings.route_for_profile(profile)!=row["route"]:
                    raise ConfigurationError("Job model route changed.")
                allowance=budget.remaining(row,profile) if profile else 0
                with budget.scoped(profile,row["route"],allowance,totals) as b:
                    if b:
                        b.check()
                    request=JobRequest.model_validate_json(row["request"])
                    if request.template=="workflow_design":
                        from ..designer import service as designer
                        from ..designer.planner import generate_intent
                        designer.assert_worker(row)
                        minimum_reports=1
                        attempted=True
                        proposal=generate_intent(request.topic,settings)
                        if enabled() and read_policy()[1]!=row["revision"]:
                            raise GovernanceError(403,"Job authorization changed.")
                        result=PlanningDraft(job_id=row["id"],proposal=proposal)
                    elif request.template=="supervisor_review":
                        from ..supervisor import service as supervisor
                        from ..supervisor.crew import assess
                        role,evidence=supervisor.assert_worker(row)
                        minimum_reports=1
                        attempted=True
                        output=assess(role,evidence,settings)
                        result=SpecialistDraft(job_id=row["id"],specialist=role,assessment=output)
                    else:
                        options={}
                        if request.agent:
                            from ..agent_studio import service as studio
                            options['custom_agent']=studio.for_worker(request,row)
                        attempted=True
                        article=generate_article(request.article_request(),**options)
                        if not article.knowledge_sources:
                            raise ConfigurationError("Knowledge citation required.")
                        screen_model(article.model_dump_json())
                        if enabled() and read_policy()[1]!=row["revision"]:
                            raise GovernanceError(403,"Job authorization changed.")
                        first=usage(totals)
                        if token_limit and (first.total_tokens is None or first.total_tokens>token_limit):
                            error="token_budget"
                        else:
                            if b:
                                # A successful article must have a provider usage report.
                                if not totals["reports"]:
                                    totals["incomplete"]+=1
                                b.check()
                            before_review=totals["reports"]
                            result=Draft(job_id=row["id"],article=article,review=review(request.topic,article,settings,**options))
                            if b and totals["reports"]==before_review:
                                totals["incomplete"]+=1
        except GovernanceError:
            error="authorization_changed"
        except ServiceError as exc:
            error=exc.code
        except ConfigurationError:
            error="configuration"
        except Exception:
            error="execution"
    if result and totals["reports"]<minimum_reports:
        totals["incomplete"]+=1
    observed=usage(totals)
    if token_limit and not error and (observed.total_tokens is None or observed.total_tokens>token_limit):
        error="token_budget"
    if profile:
        cost = 0 if not attempted else (
            profile.estimate(totals["prompt_tokens"],totals["completion_tokens"])
            if totals["reports"] and not totals["incomplete"] else None)
        # A failure during possibly paid execution with no trustworthy complete
        # outcome is treated conservatively as unknown, not a zero-dollar run.
        if attempted and error not in {None,"token_budget","cost_budget"} and not (b and b.blocked):
            cost=None
        if (b and b.blocked) or (attempted and (cost is None or (b and cost>b.allowance))):
            error="cost_budget"
        observed=observed.model_copy(update={"estimated_cost_usd":cost/1e6 if cost is not None else None,
            "llmops_cost_micro_usd":cost,"llmops_profile":profile.fingerprint,"llmops_attempted":attempted})
    elif not attempted:
        # New pre-dispatch failures are provably free even if configuration drifted.
        observed=observed.model_copy(update={"llmops_cost_micro_usd":0,"llmops_attempted":False})
    store.finish(row["id"],result if not error else None,observed,error)


def run_once(daily_limit,token_limit):
    row=store.claim(daily_limit)
    if not row:
        return False
    execute(row,token_limit)
    return True


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--once",action="store_true")
    args=p.parse_args(argv)
    try:
        queue=store.path()
        daily=_integer("STARTER_JOBS_DAILY_LIMIT",25,1,1000)
        tokens=_integer("STARTER_JOBS_TOKEN_LIMIT",0,0,10_000_000)
        with FileLock(str(queue)+".worker.lock",timeout=0):
            store.recover()
            from ..ops import run_loop
            return run_loop("jobs", lambda: run_once(daily,tokens), args.once)
    except (store.JobError,ConfigurationError,Timeout,GovernanceError,OSError,ValueError):
        print("Worker unavailable; check exclusive lock, queue and settings.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
