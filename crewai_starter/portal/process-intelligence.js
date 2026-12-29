"use strict";
const intelligenceLabels={collect_history:"Coletar mais histórico",investigate_failures:"Investigar falhas",review_human_wait:"Revisar espera humana",review_agent_wait:"Revisar espera por agentes",review_exceptions:"Revisar rotas de exceção",validate_cost_coverage:"Validar cobertura dos custos",repair_trace_coverage:"Verificar integridade dos registros"};
function intelligenceRate(value){return value==null?"Sem dados":(value/100).toLocaleString("pt-BR",{maximumFractionDigits:2})+"%";}
function intelligenceTime(ms){return ms==null?"Sem dados":(ms/1000).toLocaleString("pt-BR",{maximumFractionDigits:2})+" s";}
function intelligenceCost(cost){
  if(!cost||!cost.known_jobs)return "Sem custo conhecido";
  const value=money(cost.known_estimated_micro_usd/1000000,"USD");
  return cost.complete?value:value+" (parcial)";
}
function intelligencePanel(r){
  const m=r.metrics;
  return el("div","",grid(metric("Execuções retidas",num(m.matched_runs),"Coorte de versões salvas"),metric("Conclusão",intelligenceRate(m.completion_bps),"Entre estados terminais"),metric("Falhas",intelligenceRate(m.failure_bps),"Entre estados terminais"),metric("P95 ponta a ponta",intelligenceTime(m.end_to_end.p95_ms),num(m.end_to_end.samples)+" amostras"),metric("P95 espera humana",intelligenceTime(m.human_wait.p95_ms),num(m.human_wait.open)+" abertas"),metric("P95 espera agente",intelligenceTime(m.agent_wait.p95_ms),num(m.agent_wait.open)+" abertas"),metric("Custo estimado conhecido",intelligenceCost(m.model_cost),num(m.model_cost.unknown_jobs)+" jobs sem custo"),metric("Intervenções humanas",intelligenceRate(m.intervention_bps),"Somente registros válidos")),
    panel("Estados e cobertura",details({states:m.states,missing_links:m.missing_links,invalid_traces:m.invalid_traces,model_cost:m.model_cost,automation_outcomes:m.automation_outcomes})),
    ...(r.scope==="workflow_version"?[panel("Caminhos observados",details(m.paths)),panel("Transições de decisão",details(m.branch_transitions)),panel("Gargalos — intervalos entre eventos",details(m.event_intervals),notice("Intervalos incluem agendamento e espera, não apenas tempo computacional.")),panel("Esperas por etapa",details(m.wait_steps)),panel("Execuções recentes",details(m.recent_runs))]:[]));
}
async function intelligenceStudio(){
  const root=el("div","",heading("Inteligência de processos","Histórico retido por versão, gargalos e propostas de melhoria sem execução automática."));
  if(allowed("automation")){
    const {workflows:list}=await api("/v1/workflows"),{proposals}=await api("/v1/process-intelligence/proposals");
    root.append(panel("Meus workflows",listing(list,"workflow_id",r=>r.title,r=>intelligenceWorkflow(r.workflow_id,r.latest_version))),
      panel("Propostas de melhoria",listing(proposals,"proposal_id",p=>intelligenceLabels[p.recommendation]+" · "+p.state,p=>intelligenceProposal(p.proposal_id,false))));
  }
  if(allowed("saas_usage"))root.append(panel("Indicadores agregados do tenant",button("Abrir relatório",()=>intelligenceTenant(30))));
  if(allowed("sandbox_review")){
    const {proposals}=await api("/v1/process-intelligence/review/pending");
    root.append(panel("Revisão independente",listing(proposals,"proposal_id",p=>intelligenceLabels[p.recommendation]+" · "+p.state,p=>intelligenceProposal(p.proposal_id,true))));
  }
  view.replaceChildren(root);
}
const intelligenceDays=d=>{const el=select({7:"7 dias",30:"30 dias",90:"90 dias"});el.value=String(d);return el;};
async function intelligenceTenant(days){
  const r=await api("/v1/process-intelligence/tenant",{days}),period=intelligenceDays(days);
  view.replaceChildren(heading("Indicadores do tenant","Dados agregados, sem identificadores de workflows ou registros."),panel("Período",field("Dias UTC",period),button("Atualizar",()=>intelligenceTenant(Number(period.value)))),intelligencePanel(r),panel("Recomendações",...r.recommendations.map(x=>notice(intelligenceLabels[x.code]))),button("Voltar",intelligenceStudio));
}
async function intelligenceWorkflow(id,version,days=30){
  const draft=await api("/v1/workflows/detail",{workflow_id:id,version}),r=await api("/v1/process-intelligence/report",{workflow_id:id,version,days});
  const period=intelligenceDays(days),versions=select(Object.fromEntries(draft.versions.map(v=>[v,"Versão "+v])));versions.value=String(version);
  const actions=r.recommendations.map(rec=>{
    const event=uuid();
    return panel(intelligenceLabels[rec.code],details(rec.evidence),button("Propor melhoria para revisão",async()=>{
      if(!confirm("Registrar uma proposta consultiva? O workflow não será modificado."))return;
      const p=await api("/v1/process-intelligence/propose",{workflow_id:id,version,days,recommendation:rec.code,evidence_digest:r.evidence_digest,event_id:event});
      await intelligenceProposal(p.proposal_id,false);
    }));
  });
  view.replaceChildren(heading(draft.title,"Versão "+version+" · "+r.start_utc+" a "+r.as_of_utc),panel("Filtro",field("Versão",versions),field("Dias UTC",period),button("Atualizar",()=>intelligenceWorkflow(id,Number(versions.value),Number(period.value)))),intelligencePanel(r),panel("Recomendações",...actions),button("Voltar",intelligenceStudio));
}
async function intelligenceProposal(id,review){
  const prefix=review?"/v1/process-intelligence/review/":"/v1/process-intelligence/";
  const p=await api(prefix+"detail",{proposal_id:id});
  const buttons=[];
  if(review&&p.state==="proposed")for(const [decision,label] of [["acknowledge","Registrar ciência"],["request_changes","Solicitar revisão"]])
    buttons.push(button(label,async()=>{if(confirm(label+"? Nenhum fluxo será alterado.")){await api(prefix+"decision",{proposal_id:id,digest:p.digest,decision});await intelligenceStudio();}}));
  view.replaceChildren(heading(intelligenceLabels[p.recommendation],p.state+" · Versão "+p.version),panel("Evidência da proposta",details(p.evidence),notice("A alteração exige nova versão, testes do Sandbox e publicação independente. A ciência desta proposta não autoriza execução."),...buttons),button("Voltar",intelligenceStudio));
}
