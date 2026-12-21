"""Execute at most one process transition per iteration; agents use the existing worker."""
import argparse
import os
from contextlib import contextmanager
from filelock import FileLock, Timeout
from ..automation.service import run_automation, AutomationError
from ..governance.policy import enabled, read_policy, authorize, GovernanceError
from ..platform import store as jobs
from ..settings import ConfigurationError
from . import store
from ..integrations import store as integrations
from ..saas.limits import QuotaError
from .contracts import AutomationStep, BranchStep, ApprovalStep, AgentStep, EndStep


@contextmanager
def authorization(row,action):
    scope=(row["tenant"],row["principal"],row["revision"])
    if not enabled():
        if scope!=("local","local","local"):
            raise GovernanceError(403,"Process identity mismatch.")
        yield
        return
    policy,revision=read_policy()
    principal=next((p for p in policy.principals if (p.tenant,p.id)==scope[:2]),None)
    if not principal or revision!=scope[2]:
        raise GovernanceError(403,"Process authorization changed.")
    with authorize(os.getenv(principal.key_env),action) as access:
        if not access or (access.tenant.id,access.principal.id,access.revision)!=scope:
            raise GovernanceError(403,"Process authorization changed.")
        yield


def check_revision(row):
    if enabled() and read_policy()[1]!=row["revision"]:
        raise GovernanceError(403,"Process authorization changed.")


def execute(row):
    try:
        step=store.step_for(row)
        action="generate" if isinstance(step,AgentStep) else "automation"
        with authorization(row,action):
            if isinstance(step,AutomationStep):
                result=run_automation(step.automation)
                check_revision(row)
                store.transition(row,"automation","queued",target=step.next,result=result)
            elif isinstance(step,BranchStep):
                result=store.result_for(row,step.source)
                matches={"all_ready":result.ready==result.total,
                         "has_review":result.review>0,"has_blocked":result.blocked>0}[step.predicate]
                check_revision(row)
                store.transition(row,"branch","queued",target=step.if_true if matches else step.if_false)
            elif isinstance(step,ApprovalStep):
                check_revision(row)
                store.transition(row,"approval_requested","waiting_approval")
            elif isinstance(step,AgentStep):
                check_revision(row)
                if row["status"]=="waiting_agent":
                    state=store.agent_outcome(row)
                    check_revision(row)
                    if state=="approved":
                        store.transition(row,"agent_approved","queued",target=step.next,job_id=None)
                    elif state=="rejected":
                        store.transition(row,"rejected","rejected",job_id=row["job_id"])
                    else:
                        store.transition(row,"failed","failed",job_id=row["job_id"],error="agent_failed")
                else:
                    store.enqueue_agent(row,step)
            elif isinstance(step,EndStep):
                check_revision(row)
                store.transition(row,"completed","completed")
            else:
                raise ValueError("Invalid step.")
    except QuotaError:
        store.transition(row,"failed","failed",job_id=row["job_id"],error="tenant_quota")
    except GovernanceError:
        store.transition(row,"failed","failed",job_id=row["job_id"],error="authorization_changed")
    except (ConfigurationError,jobs.JobError):
        store.transition(row,"failed","failed",job_id=row["job_id"],error="configuration")
    except AutomationError as exc:
        store.transition(row,"failed","failed",error=exc.code)
    except Exception:
        store.transition(row,"failed","failed",job_id=row["job_id"],error="execution")


def run_once():
    row=store.claim()
    if row is None:
        return False
    execute(row)
    return True


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args(argv)
    try:
        with FileLock(str(jobs.path())+".process-worker.lock",timeout=0):
            store.recover()
            if integrations.active():
                integrations.recover()
            from ..ops import run_loop
            def iteration():
                # Each queue receives at most one transition per iteration.
                processed = run_once()
                integrated = integrations.run_once()
                return processed or integrated
            return run_loop("processes", iteration, args.once)
    except (jobs.JobError,store.ProcessError,GovernanceError,integrations.IntegrationError,Timeout,OSError,ValueError):
        print("Process worker unavailable; check storage, governance and exclusive lock.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
