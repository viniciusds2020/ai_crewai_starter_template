"""Run a dedicated trigger worker; no LLM or external side effects."""
import argparse
import os
import time
from contextlib import contextmanager
from filelock import FileLock, Timeout
from ..automation.contracts import AutomationRequest
from ..automation.service import run_automation
from ..governance.policy import enabled, read_policy, authorize, GovernanceError
from . import store
from ..saas.limits import QuotaError


@contextmanager
def authorization(row):
    scope = (row["tenant"], row["principal"], row["revision"])
    if not enabled():
        if scope != ("local", "local", "local"):
            raise GovernanceError(403, "Trigger identity mismatch.")
        yield
        return
    policy, revision = read_policy()
    principal = next((p for p in policy.principals if (p.tenant,p.id)==scope[:2]), None)
    if principal is None or revision != scope[2]:
        raise GovernanceError(403, "Trigger authorization changed.")
    with authorize(os.getenv(principal.key_env), "automation") as access:
        if not access or (access.tenant.id,access.principal.id,access.revision)!=scope:
            raise GovernanceError(403, "Trigger authorization changed.")
        yield
        if read_policy()[1] != revision:
            raise GovernanceError(403, "Trigger authorization changed.")


def run_once():
    dispatched = store.dispatch_due()
    row = store.claim()
    if row is None:
        return dispatched
    result, error = None, None
    try:
        with authorization(row):
            result = run_automation(AutomationRequest.model_validate_json(row["request"]))
    except QuotaError:
        error = "tenant_quota"
    except GovernanceError:
        error = "authorization_changed"
    except Exception:
        error = "execution"
    store.finish(row["id"], result, error)
    return True


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--once", action="store_true")
    args = p.parse_args(argv)
    try:
        with FileLock(str(store.path())+".worker.lock", timeout=0):
            store.recover()
            while True:
                processed = run_once()
                if args.once:
                    return 0
                if not processed:
                    time.sleep(2)
    except (store.TriggerError, GovernanceError, Timeout, OSError):
        print("Trigger worker unavailable; check storage, policy and exclusive lock.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
