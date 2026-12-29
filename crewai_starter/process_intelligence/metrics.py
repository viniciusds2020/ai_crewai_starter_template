"""Bounded event-log analytics, no inference or production execution."""
from collections import Counter,defaultdict
from hashlib import sha256
from ..workflows.contracts import Draft
from datetime import datetime,timezone
from decimal import Decimal,ROUND_HALF_UP
import math
from ..platform.contracts import Usage
from ..processes.contracts import StepEvent,ProcessRequest
from ..governance.policy import GovernanceError

STATES=("queued","running","waiting_approval","waiting_agent","completed","rejected","failed","cancelled")
TERMINAL={"completed","rejected","failed","cancelled"}
MAX_LINKS=5000
MAX_EVENTS=30

def instant(raw):
    try:
        value=datetime.fromisoformat(raw)
        return value.astimezone(timezone.utc) if value.tzinfo is not None else None
    except (ValueError,TypeError,OverflowError):return None

def millis(a,b):
    if a is None or b is None or b<a:return None
    return math.ceil((b-a).total_seconds()*1000)

def stats(values):
    ordered=sorted(values)
    def p(q):return ordered[math.ceil(len(ordered)*q)-1] if ordered else None
    return {"samples":len(ordered),"p50_ms":p(.5),"p95_ms":p(.95),"total_ms":sum(ordered)}

def bps(n,d):return n*10000//d if d else None

def trace(conn,row,steps,as_of):
    """Project validated events; never return automation payloads or prompts."""
    begin=instant(row["created"]);updated=instant(row["updated"])
    if begin is None or updated is None or not begin<=updated<=as_of:
        raise ValueError("invalid time")
    events=conn.execute("SELECT payload FROM process_events WHERE process_id=? ORDER BY seq LIMIT ?",(row["id"],MAX_EVENTS+1)).fetchall()
    if len(events)>MAX_EVENTS:raise ValueError("trace bound")
    previous=begin;path=[];intervals=[];waits=[];pending={};edges=[];linked=set();outcomes=Counter()
    for raw in events:
        event=StepEvent.model_validate_json(raw["payload"])
        at=instant(event.at)
        if event.step_id not in steps or at is None or not previous<=at<=updated:
            raise ValueError("invalid event")
        if event.target is not None and event.target not in steps:raise ValueError("invalid target")
        key=event.step_id
        if not path or path[-1]!=key:path.append(key)
        intervals.append((key,event.event,millis(previous,at)));previous=at
        if event.event in {"approval_requested","agent_queued"}:
            if key in pending:raise ValueError("duplicate wait")
            pending[key]=(event.event,at)
            if event.event=="agent_queued":
                if not event.job_id or event.job_id in linked:raise ValueError("missing or duplicate job")
                linked.add(event.job_id)
        elif event.event in {"approved","rejected","agent_approved","failed","cancelled"} and key in pending:
            kind,start=pending.pop(key)
            waits.append(("human" if kind=="approval_requested" else "agent",key,millis(start,at)))
        if event.event=="branch":
            if event.target is None:raise ValueError("missing branch target")
            edges.append((key,event.target))
        if event.event=="automation":
            if event.result is None:raise ValueError("missing rule result")
            for code in ("ready","review","blocked"):outcomes[code]+=getattr(event.result,code)
    if row["status"] in TERMINAL and (not events or pending or event.event!=row["status"]):
        raise ValueError("terminal trace missing or open")
    # waiting states without an observed wait are incomplete histories.
    if row["status"] in {"waiting_approval","waiting_agent"} and row["step"] not in pending:raise ValueError("unmatched wait")
    return {"path":tuple(path),"intervals":intervals,"waits":waits,"edges":edges,"jobs":linked,
            "outcomes":outcomes,"human_open":sum(k=="approval_requested" for k,_ in pending.values()),
            "agent_open":sum(k=="agent_queued" for k,_ in pending.values())}

def job_cost(conn,id_,owner):
    job=conn.execute("SELECT usage,status FROM jobs WHERE id=? AND tenant=? AND principal=? AND revision=?",(id_,*owner)).fetchone()
    if not job or not job["usage"]:return None,None,None
    try:usage=Usage.model_validate_json(job["usage"])
    except ValueError:return None,None,None
    tokens=usage.total_tokens if usage.reports and not usage.incomplete else None
    if usage.llmops_cost_micro_usd is not None:return usage.llmops_cost_micro_usd,tokens,"llmops"
    if usage.estimated_cost_usd is not None and tokens is not None:
        return int((Decimal(str(usage.estimated_cost_usd))*1000000).to_integral_value(rounding=ROUND_HALF_UP)),tokens,"configured_rates"
    return None,tokens,None

def report(conn,links,as_of,*,detail):
    if len(links)>MAX_LINKS:raise GovernanceError(429,"Process intelligence cohort exceeds capacity.")
    states=Counter();durations=[];human=[];agent=[];paths=Counter();edges=Counter();intervals=defaultdict(list)
    outcomes=Counter();recent=[];missing=invalid=human_open=agent_open=human_runs=agent_runs=0
    linked_jobs={};seen=set();versions={};wait_steps=defaultdict(list)
    for link in links:
        own=(link["tenant"],link["principal"],link["revision"])
        row=conn.execute("SELECT * FROM processes WHERE id=? AND tenant=? AND principal=? AND revision=?",(link["process_id"],*own)).fetchone()
        expected="wf_"+sha256(f"{link['workflow_id']}:{link['version']}:{link['event_id']}".encode()).hexdigest()[:60]
        if row is None or row["id"] in seen or row["event_id"]!=expected:missing+=1;continue
        seen.add(row["id"])
        state=row["status"] if row["status"] in STATES else "unknown"
        states[state]+=1
        begin,updated=instant(row["created"]),instant(row["updated"])
        elapsed=millis(begin,updated) if state in TERMINAL and updated is not None and updated<=as_of else None
        if elapsed is not None:durations.append(elapsed)
        try:
            process=ProcessRequest.model_validate_json(row["request"])
            key=(link["workflow_id"],link["version"])
            if key not in versions:
                version=conn.execute("SELECT draft FROM workflow_versions WHERE workflow_id=? AND version=?",key).fetchone()
                versions[key]=Draft.model_validate_json(version["draft"]).steps if version else None
            if process.steps!=versions[key]:raise ValueError("version mismatch")
            t=trace(conn,row,{s.id for s in process.steps},as_of)
        except (ValueError,TypeError,KeyError,OverflowError):
            invalid+=1;t=None
        if t is not None:
            if state in TERMINAL and t["path"]:paths[t["path"]]+=1
            for edge in t["edges"]:edges[edge]+=1
            for step,event,ms in t["intervals"]:intervals[(step,event)].append(ms)
            for kind,step,ms in t["waits"]:
                (human if kind=="human" else agent).append(ms)
                wait_steps[(kind,step)].append(ms)
            human_open+=t["human_open"];agent_open+=t["agent_open"]
            human_runs+=bool(t["human_open"] or any(w[0]=="human" for w in t["waits"]))
            agent_runs+=bool(t["agent_open"] or any(w[0]=="agent" for w in t["waits"]))
            outcomes.update(t["outcomes"])
            for jid in t["jobs"]:
                if jid in linked_jobs and linked_jobs[jid]!=own:
                    linked_jobs[jid]=None
                elif jid not in linked_jobs:linked_jobs[jid]=own
        if detail and len(recent)<25:
            recent.append({"process_id":row["id"],"status":state,"created_at":row["created"],"duration_ms":elapsed,
                           "path":list(t["path"]) if t is not None else None})
    cost=0;tokens=0;known=token_known=0;sources=Counter()
    for jid,own in linked_jobs.items():
        amount,token,source=job_cost(conn,jid,own) if own is not None else (None,None,None)
        if amount is not None:cost+=amount;known+=1;sources[source]+=1
        if token is not None:tokens+=token;token_known+=1
    total=sum(states.values());terminal=sum(states[s] for s in TERMINAL)
    metrics={"retained_links":len(links),"matched_runs":total,"missing_links":missing,"invalid_traces":invalid,
             "states":{**{s:states[s] for s in STATES},"unknown":states["unknown"]},
             "terminal_runs":terminal,"completion_bps":bps(states["completed"],terminal),
             "failure_bps":bps(states["failed"],terminal),"intervention_bps":bps(human_runs,total-invalid),
             "human_intervention_runs":human_runs,"agent_runs":agent_runs,
             "end_to_end":stats(durations),"human_wait":{**stats(human),"open":human_open},
             "agent_wait":{**stats(agent),"open":agent_open},
             "automation_outcomes":{k:outcomes[k] for k in ("ready","review","blocked")},
             "model_cost":{"linked_jobs":len(linked_jobs),"known_jobs":known,"unknown_jobs":len(linked_jobs)-known,
                           "known_estimated_micro_usd":cost,"token_known_jobs":token_known,
                           "known_tokens":tokens,"sources":dict(sources),
                           "complete":known==len(linked_jobs) and missing==0 and invalid==0}}
    if detail:
        metrics["paths"]=[{"path":list(path),"count":n} for path,n in sorted(paths.items(),key=lambda x:(-x[1],x[0]))[:20]]
        metrics["branch_transitions"]=[{"step_id":s,"target":t,"count":n} for (s,t),n in sorted(edges.items())]
        metrics["event_intervals"]=[{"step_id":s,"event":e,**stats(v)} for (s,e),v in sorted(intervals.items(),key=lambda x:(-sum(x[1]),x[0]))[:30]]
        metrics["wait_steps"]=[{"kind":k,"step_id":s,**stats(v)} for (k,s),v in sorted(wait_steps.items())]
        metrics["recent_runs"]=recent
    return metrics

def recommendations(m):
    result=[]
    def add(code,evidence):result.append({"code":code,"evidence":evidence})
    if m["terminal_runs"]<3:add("collect_history",{"terminal_runs":m["terminal_runs"],"suggested_minimum":3})
    if m["states"]["failed"]:add("investigate_failures",{"failed_runs":m["states"]["failed"]})
    if m["human_wait"]["samples"]>=3 and m["human_wait"]["p95_ms"]>=3600000:add("review_human_wait",m["human_wait"])
    if m["agent_wait"]["samples"]>=3 and m["agent_wait"]["p95_ms"]>=300000:add("review_agent_wait",m["agent_wait"])
    if m["states"]["rejected"] or m["automation_outcomes"]["review"] or m["automation_outcomes"]["blocked"]:
        add("review_exceptions",{"rejected_runs":m["states"]["rejected"],**m["automation_outcomes"]})
    if m["model_cost"]["unknown_jobs"]:add("validate_cost_coverage",m["model_cost"])
    if m["missing_links"] or m["invalid_traces"] or m["states"]["unknown"]:
        add("repair_trace_coverage",{"missing_links":m["missing_links"],"invalid_traces":m["invalid_traces"],"unknown_states":m["states"]["unknown"]})
    return result
