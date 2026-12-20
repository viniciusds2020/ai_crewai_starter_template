"""Dedicated worker process; no credentials stored in queued records."""
import argparse
import os
import time
import math
from contextlib import contextmanager
from filelock import FileLock,Timeout
from ..governance.policy import enabled,authorize,read_policy,GovernanceError,screen_model
from ..settings import Settings,ConfigurationError
from ..service import generate_article,ServiceError
from ..observability import collect_usage
from .contracts import JobRequest,Draft,Usage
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
    with collect_usage() as totals:
        try:
            with job_authorization(row), worker_model_scope():
                token_limit=effective_token_limit(token_limit)
                settings=Settings.from_env()
                if settings.route!=row["route"]:
                    raise ConfigurationError("Job model route changed.")
                request=JobRequest.model_validate_json(row["request"])
                article=generate_article(request.article_request())
                if not article.knowledge_sources:
                    raise ConfigurationError("Knowledge citation required.")
                screen_model(article.model_dump_json())
                # Stop before second crew if observed budget is already exceeded.
                if enabled() and read_policy()[1]!=row["revision"]:
                    raise GovernanceError(403,"Job authorization changed.")
                first=usage(totals)
                if token_limit and (first.total_tokens is None or first.total_tokens>token_limit):
                    error="token_budget"
                else:
                    result=Draft(job_id=row["id"],article=article,review=review(request.topic,article,settings))
        except GovernanceError:
            error="authorization_changed"
        except ServiceError as exc:
            error=exc.code
        except ConfigurationError:
            error="configuration"
        except Exception:
            error="execution"
    if result and totals["reports"]<2:
        totals["incomplete"]+=1
    observed=usage(totals)
    if token_limit and not error and (observed.total_tokens is None or observed.total_tokens>token_limit):
        error="token_budget"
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
            while True:
                processed=run_once(daily,tokens)
                if args.once:
                    return 0
                if not processed:
                    time.sleep(2)
    except (store.JobError,ConfigurationError,Timeout,GovernanceError):
        print("Worker unavailable; check exclusive lock, queue and settings.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
