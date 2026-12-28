"""Pure bounded graph interpretation: no Flow kickoff, queue, billing or network."""
from ..automation.contracts import AutomationRequest
from ..automation.rules import _decisions, result_from_decisions
from ..processes.contracts import AutomationStep, BranchStep, ApprovalStep, AgentStep, EndStep, branch_matches
from ..governance.policy import GovernanceError

ENGINE_VERSION=1

def fixture(step, mode):
    kind=step.automation.batch.workflow
    modes=["ready","review"]+ (["blocked"] if kind=="lead_triage" else []) if mode=="mixed" else [mode]
    records=[]
    for n,m in enumerate(modes):
        row={"record_id":f"synthetic-{n+1}"}
        if m=="blocked" and kind!="lead_triage":
            raise GovernanceError(422,"Blocked fixture is only supported for lead triage.")
        if kind=="document_intake":row.update(category="legal",metadata_complete=m=="ready")
        elif kind=="invoice_reconciliation":
            tolerance=step.automation.batch.tolerance_cents
            if m!="ready" and tolerance>=10**12:
                raise GovernanceError(422,"The invoice tolerance makes a review fixture impossible.")
            row.update(expected_cents=0,received_cents=0 if m=="ready" else tolerance+1)
        else:row.update(consent_to_contact=m!="blocked",qualified=m=="ready")
        records.append(row)
    batch={"workflow":kind,"records":records}
    if kind=="invoice_reconciliation":batch["tolerance_cents"]=step.automation.batch.tolerance_cents
    return AutomationRequest.model_validate({"batch":batch})

def scenario(process,case,unit_cost):
    steps={s.id:s for s in process.steps}
    automations={s.id for s in process.steps if isinstance(s,AutomationStep)}
    approvals={s.id for s in process.steps if isinstance(s,ApprovalStep)}
    agents={s.id for s in process.steps if isinstance(s,AgentStep)}
    if set(case.fixtures)!=automations or set(case.approvals)!=approvals or set(case.agents)!=agents:
        raise GovernanceError(422,"Provide a synthetic fixture or outcome for every corresponding step.")
    if not set(case.expected_path)<=steps.keys() or not set(case.expected_results)<=automations:
        raise GovernanceError(422,"Expected step does not exist.")
    # Validate even unvisited fixtures; caller cannot inject arbitrary records.
    inputs={id_:fixture(steps[id_],mode) for id_,mode in case.fixtures.items()}
    at=process.steps[0].id
    path=[];results={};branches=[];human=[];simulated_agents=[];status="completed"
    for _ in process.steps:
        step=steps[at];path.append(at)
        if isinstance(step,AutomationStep):
            req=inputs[at];results[at]=result_from_decisions(req,_decisions(req))
            at=step.next
        elif isinstance(step,BranchStep):
            match=branch_matches(step.predicate,results[step.source])
            branches.append([at,match]);at=step.if_true if match else step.if_false
        elif isinstance(step,ApprovalStep):
            decision=case.approvals[at];human.append([at,decision])
            if decision=="reject":status="rejected";break
            at=step.next
        elif isinstance(step,AgentStep):
            outcome=case.agents[at];simulated_agents.append([at,outcome])
            if outcome!="approved":status="rejected" if outcome=="rejected" else "failed";break
            at=step.next
        elif isinstance(step,EndStep):break
    else:raise GovernanceError(422,"Simulation did not terminate.")
    counts={k:{f:getattr(v,f) for f in ("ready","review","blocked")} for k,v in results.items()}
    expected={k:v.model_dump() for k,v in case.expected_results.items()}
    checks={"path":path==list(case.expected_path),"status":status==case.expected_status,"results":counts==expected}
    return {"name":case.name,"passed":all(checks.values()),"checks":checks,
            "expected_path":list(case.expected_path),"expected_status":case.expected_status,"expected_results":expected,"fixtures":case.fixtures,
            "path":path,"status":status,"results":{k:v.model_dump(mode="json") for k,v in results.items()},
            "branches":branches,"simulated_approvals":human,"simulated_agents":simulated_agents,
            "estimated_agent_jobs":len(simulated_agents),
            "assumed_agent_job_brl_cents":unit_cost,
            "estimated_agent_cost_brl_cents":0 if not simulated_agents else None if unit_cost is None else len(simulated_agents)*unit_cost}

def suite(process,cases,unit_cost):
    runs=[scenario(process,c,unit_cost) for c in cases]
    covered={id_ for r in runs for id_ in r["path"]}
    edges={tuple(x) for r in runs for x in r["branches"]}
    human={tuple(x) for r in runs for x in r["simulated_approvals"]}
    agents={tuple(x) for r in runs for x in r["simulated_agents"]}
    missing_steps=sorted({s.id for s in process.steps}-covered)
    missing_branches=sorted([s.id,b] for s in process.steps if isinstance(s,BranchStep) for b in (False,True) if (s.id,b) not in edges)
    missing_approvals=sorted([s.id,b] for s in process.steps if isinstance(s,ApprovalStep) for b in ("approve","reject") if (s.id,b) not in human)
    missing_agents=sorted([s.id,b] for s in process.steps if isinstance(s,AgentStep) for b in ("approved","rejected","failed") if (s.id,b) not in agents)
    coverage={"missing_steps":missing_steps,"missing_branches":missing_branches,"missing_approvals":missing_approvals,"missing_agents":missing_agents,
              "completed_scenario":any(r["status"]=="completed" for r in runs)}
    passed=all(r["passed"] for r in runs) and not any((missing_steps,missing_branches,missing_approvals,missing_agents)) and coverage["completed_scenario"]
    return {"passed":passed,"coverage":coverage,"scenarios":runs,"engine_version":ENGINE_VERSION,
            "external_calls":0,"llm_calls":0,"production_runs":0,"billing_reserved":False}
