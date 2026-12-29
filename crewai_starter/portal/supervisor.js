"use strict";
function supervisorActions(state,member){
  if(state!=="open")return [];
  if(member.job.status==="review")return ["approve","reject"];
  if(member.job.status==="queued")return ["cancel"];
  if(["failed","rejected","cancelled"].includes(member.job.status)&&member.attempt===1)return ["retry"];
  return [];
}
function supervisorCanSubmit(state,members){
  return state==="open"&&members.length===3&&members.every(m=>["approved","rejected","failed","cancelled"].includes(m.job.status));
}
async function supervisorStudio(){
  const root=el("div","",heading("Supervisor multiagente","Avaliações consultivas de qualidade, governança e operação. Não publicam automações."));
  if(allowed("generate")&&allowed("automation")){
    const cases=await api("/v1/supervisor/cases"),reports=await api("/v1/sandbox/reports");
    const caseReports=new Set(cases.cases.map(x=>x.report_id));
    const eventByReport=new Map();
    root.append(panel("Relatórios disponíveis",listing(reports.reports.filter(x=>!caseReports.has(x.report_id)),"report_id",r=>"Versão "+r.version+" · "+(r.passed?"Testes passaram":"Testes falharam"),async r=>{
      if(!confirm("Solicitar três avaliações via fila de agentes? Podem consumir tokens e orçamento."))return;
      if(!eventByReport.has(r.report_id))eventByReport.set(r.report_id,uuid());
      const created=await api("/v1/supervisor/create",{report_id:r.report_id,event_id:eventByReport.get(r.report_id)});await supervisorDetail(created.case_id,false);
    })));
    root.append(panel("Minhas supervisões",listing(cases.cases,"case_id",r=>r.state,r=>supervisorDetail(r.case_id,false))));
  }
  if(allowed("sandbox_review")){
    const review=await api("/v1/supervisor/review/pending");
    root.append(panel("Revisões independentes",listing(review.cases,"case_id",r=>r.state,r=>supervisorDetail(r.case_id,true))));
  }
  view.replaceChildren(root);
}
async function supervisorDetail(id,review){
  const prefix=review?"/v1/supervisor/review/":"/v1/supervisor/";
  const r=await api(prefix+"detail",{case_id:id}),result=r.result;
  const root=el("div","",heading("Avaliação de supervisão",r.state+" · "+result.disposition),panel("Evidência sintética agregada",details(result.evidence)));
  const names={quality:"Qualidade",governance:"Governança",operations:"Operação"};
  for(const member of result.specialists){
    const event=uuid(),actions=[];
    if(!review)for(const action of supervisorActions(r.state,member)){
      const labels={approve:"Aceitar parecer para consolidação",reject:"Rejeitar parecer",cancel:"Cancelar trabalho",retry:"Solicitar nova tentativa paga"};
      actions.push(button(labels[action],async()=>{
        if(!confirm(labels[action]+"? Nenhuma ação publica o workflow."))return;
        if(action==="retry")await api("/v1/supervisor/retry",{case_id:id,specialist:member.specialist,event_id:event,confirm_paid_retry:true});
        else if(action==="cancel")await api("/v1/jobs/cancel",{job_id:member.job.job_id});
        else await api("/v1/jobs/decision",{job_id:member.job.job_id,decision:action});
        await supervisorDetail(id,false);
      }));
    }
    root.append(panel(names[member.specialist],pill(member.job.status),details({attempt:member.attempt,assessment:member.assessment,usage:member.job.usage,history:member.history}),...actions));
  }
  if(!review&&supervisorCanSubmit(r.state,result.specialists))root.append(button("Encaminhar análise consolidada para revisão",async()=>{await api("/v1/supervisor/request-review",{case_id:id});await supervisorDetail(id,false);},"primary"));
  if(review&&r.state==="pending_review")for(const [decision,label] of [["acknowledge","Registrar ciência"],["request_changes","Solicitar melhorias"]])
    root.append(button(label,async()=>{if(confirm(label+"? Não autoriza publicação.")){await api(prefix+"decision",{case_id:id,digest:r.review_digest,decision});await supervisorStudio();}}));
  root.append(notice("Parecer consultivo: não concede permissões, não modifica o fluxo e não substitui a publicação revisada do Sandbox."),button("Atualizar avaliação",()=>supervisorDetail(id,review)),button("Voltar",supervisorStudio));
  view.replaceChildren(root);
}
