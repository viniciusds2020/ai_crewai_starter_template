"""Shared automation boundary; no model calls in synchronous automation runs."""
from threading import BoundedSemaphore
from .contracts import AutomationRequest, AutomationResult, HybridRequest, HybridResult
from ..governance.policy import assert_action, GovernanceError
from ..platform import store
from ..saas.limits import reserve_automation


_slots = BoundedSemaphore(1)


class AutomationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__("Automation is busy." if code == "busy" else "Automation execution failed.")


def _run(request: AutomationRequest) -> AutomationResult:
    if not _slots.acquire(blocking=False):
        raise AutomationError("busy")
    try:
        reserve_automation(len(request.batch.records))
        # Lazy: keep API health and tool discovery independent of the CrewAI runtime.
        from .engine import AutomationFlow, AutomationState
        valid = AutomationRequest.model_validate(request.model_dump())
        flow = AutomationFlow(initial_state=AutomationState(request=valid),
                              tracing=False, suppress_flow_events=True)
        flow.kickoff()
        if flow.state.result is None:
            raise RuntimeError("No terminal result.")
        return AutomationResult.model_validate(flow.state.result.model_dump())
    except (GovernanceError,store.JobError):
        raise
    except Exception:
        raise AutomationError("execution") from None
    finally:
        _slots.release()


def run_automation(request: AutomationRequest) -> AutomationResult:
    assert_action("automation")
    return _run(request)


def run_hybrid(request: HybridRequest) -> HybridResult:
    # Reuse the existing generate capability, model-processing policy, owner-scoped
    # queue, worker budget and explicit human approval. No inline inference.
    assert_action("generate")
    result = _run(request.automation)
    # Never escalate blocked records; only an actual review exception qualifies.
    # Only the explicit separate job request leaves this automation boundary.
    job = store.submit(request.review_job) if result.review else None
    return HybridResult(automation=result, job=job)
