"use strict";
const pilotChecks={
  contract_reviewed:"Contrato revisado",data_access_reviewed:"Acessos e dados revisados",
  backup_restore_exercised:"Backup e restauração exercitados",live_provider_tested:"Provedores reais previstos testados",
  cost_budget_reviewed:"Orçamento e limites revisados",support_owner_assigned:"Responsável por suporte e incidentes definido",
  availability_objectives_defined:"Objetivos de disponibilidade definidos",rollback_exercised:"Rollback exercitado"
};
function pilotAttestations(checks){return Object.fromEntries(checks.map(x=>[x[0],x[2].checked===true]));}
async function enterprisePilotStudio(){
  const root=el("div","",heading("Implantação piloto","Autorize uma versão testada por prazo e quantidade de execuções. Não é certificação de produção."));
  const panels=[];
  if(allowed("automation")){
    const [designs,candidates]=await Promise.all([api("/v1/workflows"),api("/v1/enterprise-pilot/candidates")]);
    const wf=select(Object.fromEntries(designs.workflows.map(w=>[w.workflow_id,w.title])));
    const version=input("number","1",{min:1,max:20,required:true});
    const caseId=input("text","",{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"});
    const ref=input("text","",{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"});
    const max=input("number","5",{min:1,max:25,required:true});
    const days=input("number","7",{min:1,max:30,required:true});
    const event=eventId(),checks=Object.entries(pilotChecks).map(([key,label])=>[key,...check(label)]);
    for(const [, ,control] of checks)control.required=true;
    panels.push(panel("1. Preparação",notice("Crie o fluxo no estúdio conversacional ou editor, publique o relatório no Sandbox e obtenha o reconhecimento independente da supervisão sem pendências."),
      el("div","actions",button("Editor de fluxos",()=>render("builder")),button("Sandbox",()=>render("sandbox")),
        allowed("generate")?button("Supervisor",()=>render("supervisor")):null)));
    if(designs.workflows.length)panels.push(panel("2. Candidato ao piloto",notice("As confirmações abaixo são declarações humanas. A referência identifica um registro de evidências mantido pela empresa; não inclua segredos nem dados pessoais."),
      form([field("Fluxo",wf),field("Versão exata",version),field("ID do caso de supervisão reconhecido",caseId),field("Referência de evidência",ref),
        field("Máximo de execuções",max),field("Dias de autorização",days),field("Evento",event),...checks.map(x=>x[1])],
        "Enviar para revisão",async()=>{
          if(!checks.every(x=>x[2].checked))throw new Error("Confirme todas as validações realizadas.");
          await api("/v1/enterprise-pilot/create",{workflow_id:wf.value,version:Number(version.value),case_id:caseId.value,evidence_ref:ref.value,
            max_runs:Number(max.value),days:Number(days.value),event_id:event.value,attestations:pilotAttestations(checks)});
          await enterprisePilotStudio();
        })));
    panels.push(panel("3. Meus pilotos",listing(candidates.candidates,"candidate_id",x=>x.workflow_id+" · v"+x.version+" · "+x.admitted_runs+"/"+x.max_runs,
      async x=>{
        const value=await api("/v1/enterprise-pilot/detail",{candidate_id:x.candidate_id});
        show(panel("Piloto",details(value),button("Indicadores dos últimos 7 dias",async()=>{
          const metrics=await api("/v1/process-intelligence/report",{workflow_id:value.workflow_id,version:value.version,days:7});
          show(panel("Indicadores observados",details(metrics),button("Voltar",enterprisePilotStudio)));
        }),button("Voltar",enterprisePilotStudio)));
      })));
  }
  if(allowed("sandbox_review")){
    const data=await api("/v1/enterprise-pilot/review/candidates");
    panels.push(panel("Revisão independente",notice("Confira a referência de evidência real antes de autorizar. A decisão não executa o fluxo."),
      listing(data.candidates,"candidate_id",x=>x.workflow_id+" · v"+x.version,async x=>{
        const v=await api("/v1/enterprise-pilot/review/detail",{candidate_id:x.candidate_id});
        const actions=v.state==="pending_review"?["authorize","reject"]:v.state==="authorized"?["revoke"]:[];
        const confirmation=input("checkbox");
        show(panel("Decisão de piloto",details(v),el("label","inline",confirmation,"Confirmei a evidência e a decisão selecionada."),
          ...actions.map(d=>button(({authorize:"Autorizar piloto",reject:"Rejeitar",revoke:"Revogar autorização"})[d],async()=>{
            if(!confirmation.checked)throw new Error("Confirme a decisão.");
            await api("/v1/enterprise-pilot/review/decision",{candidate_id:v.candidate_id,digest:v.digest,decision:d});
            await enterprisePilotStudio();
          })),button("Voltar",enterprisePilotStudio)));
      })));
  }
  root.append(...panels);show(root);
}
