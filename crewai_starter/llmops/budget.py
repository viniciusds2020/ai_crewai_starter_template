"""Pinned pricing profiles and conservative observed-cost gates, not provider hard caps."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from ..settings import ConfigurationError

Micro = Annotated[int, Field(strict=True, ge=0, le=10**10)]
PositiveMicro = Annotated[int, Field(strict=True, gt=0, le=10**12)]


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    route: str = Field(pattern=r"^[A-Za-z0-9._/:-]{1,180}$")
    artifact_revision: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")
    input_micro_usd_per_mtok: Micro
    output_micro_usd_per_mtok: Micro
    max_job_micro_usd: PositiveMicro
    max_tenant_day_micro_usd: PositiveMicro
    max_deployment_day_micro_usd: PositiveMicro

    @property
    def fingerprint(self):
        return sha256(self.model_dump_json().encode()).hexdigest()

    def estimate(self, prompt_tokens, completion_tokens):
        # Integer arithmetic, conservatively rounded up to one micro-dollar.
        return (prompt_tokens*self.input_micro_usd_per_mtok +
                completion_tokens*self.output_micro_usd_per_mtok + 999999)//1000000


def profile_for(settings):
    raw = os.getenv("STARTER_LLMOPS_PROFILE", "").strip()
    if not raw:
        return None
    from ..governance.policy import enabled, saas_enabled
    if not enabled() or not saas_enabled():
        raise ConfigurationError("LLMOps cost controls require enforced SaaS governance.")
    try:
        p = Path(raw)
        if p.is_symlink() or not p.is_file():
            raise ValueError
        with p.open("rb") as f:
            data = f.read(16385)
        if len(data)>16384:
            raise ValueError
        profile = Profile.model_validate_json(data)
        if profile.route != settings.route:
            raise ValueError
        return profile
    except Exception:
        raise ConfigurationError("Invalid LLMOps model profile.") from None


def costs(conn, day, *, tenant=None, exclude=None):
    """Aggregate all started jobs including failed/interrupted and older revisions."""
    from ..platform.contracts import Usage
    sql = "SELECT usage FROM jobs WHERE started>=?"
    args = [day]
    if tenant is not None:
        sql += " AND tenant=?"
        args.append(tenant)
    if exclude is not None:
        sql += " AND id<>?"
        args.append(exclude)
    known = unknown = total = 0
    for row in conn.execute(sql,args):
        try:
            u = Usage.model_validate_json(row[0]) if row[0] else None
        except ValueError:
            u = None
        if u is None or u.llmops_cost_micro_usd is None:
            unknown += 1
        else:
            known += 1
            total += u.llmops_cost_micro_usd
    return {"known_jobs":known,"unknown_jobs":unknown,"known_micro_usd":total}


def remaining(row, profile):
    from ..platform import store
    # Single exclusive job worker. Exclude its just-claimed row and account
    # all other started rows; unknown charge blocks further paid work.
    day = row["started"][:10]
    with store.db() as conn:
        tenant = costs(conn,day,tenant=row["tenant"],exclude=row["id"])
        deployment = costs(conn,day,exclude=row["id"])
    if tenant["unknown_jobs"] or deployment["unknown_jobs"]:
        return 0
    return max(0,min(profile.max_job_micro_usd,
                     profile.max_tenant_day_micro_usd-tenant["known_micro_usd"],
                     profile.max_deployment_day_micro_usd-deployment["known_micro_usd"]))


@dataclass
class Budget:
    profile: Profile
    route: str
    allowance: int
    totals: dict
    blocked: bool = False

    def observed(self):
        t = self.totals
        if t["incomplete"] or not t["reports"]:
            return None
        return self.profile.estimate(t["prompt_tokens"], t["completion_tokens"])

    def check(self):
        estimate = self.observed()
        if self.allowance <= 0 or self.totals["incomplete"] or (
                self.totals["reports"] and (estimate is None or estimate >= self.allowance)):
            self.blocked = True
            raise ConfigurationError("Observed cost budget exhausted or incomplete.")


_scope = ContextVar("starter_llmops_budget",default=None)


@contextmanager
def scoped(profile, route, allowance, totals):
    b = Budget(profile,route,allowance,totals) if profile else None
    token = _scope.set(b)
    try:
        yield b
    finally:
        _scope.reset(token)


def check_model(settings):
    """Prevent route/profile drift and new crews after budget exhaustion."""
    b = _scope.get()
    if b is not None:
        if settings.admission_route != b.route:
            raise ConfigurationError("LLMOps model profile changed.")
        b.check()


def tracked_kickoff(crew, *, inputs):
    """An unreported failed kickoff is an unknown observed cost."""
    b = _scope.get()
    if b is not None:
        b.check()
    try:
        return crew.kickoff(inputs=inputs)
    except BaseException:
        if b is not None:
            b.totals["incomplete"] += 1
        raise
