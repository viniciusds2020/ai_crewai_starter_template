/* Governed natural-language proposals. No client-side graph generation. */
const designerBlockers={external_action:"Ações externas ainda não são suportadas pelo designer.",schedule:"Agendamento deve ser configurado separadamente.",dynamic_mapping:"Mapeamento dinâmico, loops ou paralelismo não são suportados.",multiple_rules:"Separe as regras em processos distintos.",unknown_rule:"Identifique uma das três regras suportadas.",ambiguous_agent:"Especifique um único especialista ou escolha sem agente.",unsupported_process:"O processo excede as capacidades atuais.",permission:"O espaço não permite a etapa de IA.",conflict:"A proposta não corresponde aos requisitos reconhecidos."};
async function workflowDesigner(){
  workflowDirty=null;
  const description=textarea(500), event=uuid();
  description.placeholder="Ex.: Triar documentos jurídicos e solicitar pesquisa jurídica ao agente.";
  let submitted=null;
  const rules=form([field("Descreva o processo (até 500 caracteres)",description)],"Propor sem IA",async()=>{
    const text=description.value.trim();
    const r=await api("/v1/designer/preview",{description:text});
    designerProposal(r.intent,{description:text});
  });
  if(allowed("generate"))rules.append(button("Planejar com CrewAI",async()=>{
    if(!rules.reportValidity())return;
    const text=description.value.trim();
    if(submitted!==null&&submitted!==text)throw new Error("Uma solicitação já foi enviada. Confira a fila antes de criar outra.");
    if(!confirm("Enfileirar planejamento com IA? A chamada consome a franquia do espaço. Nenhum serviço será executado."))return;
    submitted=text;
    const job=await api("/v1/designer/plan",{description:text,event_id:event});
    await designerJob(job.job_id);
  }));
  const jobs=allowed("generate")?await optional("/v1/jobs"):null;
  const items=(jobs?.jobs||[]).filter(x=>x.template==="workflow_design");
  show(el("div","section",heading("Designer de automações","Descreva o processo em linguagem natural e transforme a proposta revisada em um fluxo CrewAI."),
    panel("Descrever processo",rules,notice("Sem IA: classificação por palavras-chave. Com CrewAI: planejamento assistido e sujeito a custo, revisão e franquias. Não inclua credenciais ou dados pessoais.")),
    panel("Capacidades atuais",el("ul","",...Object.values(workflows).map(v=>el("li","",v))),notice("Uma regra inicial, uma decisão, um agente consultivo opcional, aprovação humana quando necessária e conclusão. Integrações externas e dados dinâmicos não são gerados.")),
    allowed("generate")?panel("Planejamentos recentes",jobs?listing(items,"job_id",()=> "Planejamento CrewAI",x=>designerJob(x.job_id)):notice("Fila indisponível.")):null));
}
async function designerJob(job_id){
  const r=await api("/v1/jobs/status",{job_id});
  if(r.template!=="workflow_design")throw new Error("Trabalho incompatível.");
  const controls=[button("Atualizar",()=>designerJob(job_id)),button("Voltar ao designer",()=>render("designer"))];
  let proposal=null;
  if(r.status==="approved"||r.status==="review"){
    const result=await api(r.status==="approved"?"/v1/jobs/result":"/v1/jobs/preview",{job_id});
    proposal=result.proposal;
    if(r.status==="approved"){designerProposal(proposal,{planning_job_id:job_id});return;}
    for(const [decision,label] of [["approve","Aprovar proposta"],["reject","Rejeitar proposta"]])
      controls.push(button(label,async()=>{if(confirm(label+"? Isso não executa o fluxo.")){await api("/v1/jobs/decision",{job_id,decision});await designerJob(job_id);}},decision==="approve"?"primary":"danger"));
  }
  if(r.status==="queued")controls.push(button("Cancelar",async()=>{if(confirm("Cancelar planejamento?")){await api("/v1/jobs/cancel",{job_id});await designerJob(job_id);}},"danger"));
  show(el("div","section",heading("Planejamento CrewAI","Aprove ou rejeite o resultado antes de configurar o fluxo."),panel("Estado",pill(r.status),details(r),el("div","actions",controls)),proposal?panel("Proposta para revisão",designerSummary(proposal)):null));
}
function designerSummary(intent){
  return el("div","section",el("h3","",intent.title),el("p","","Regra: "+(workflows[intent.rule]||"Não identificada")),el("p","","Agente: "+(templates[intent.agent_template]||"Nenhum")),intent.objective?el("p","",intent.objective):null,
    ...intent.notes.map(n=>notice(n)),...intent.blockers.map(b=>notice(designerBlockers[b]||"Requisito a esclarecer.")));
}
function designerProposal(intent,source){
  const back=button("Nova descrição",()=>render("designer"));
  if(intent.blockers.length||!intent.rule){
    show(el("div","section",heading("Proposta precisa de esclarecimento","Reformule a descrição antes de criar o fluxo."),panel("Proposta",designerSummary(intent),back)));return;
  }
  const automation=automationFields({[intent.rule]:workflows[intent.rule]});
  const fields=[automation.node];let topic=null;
  if(intent.agent_template){topic=textarea(500);fields.push(field("Assunto confirmado para o agente",topic));}
  const [confirmation,confirmed]=check("Conferi os dados e entendo que o agente não recebe automaticamente os resultados da regra.");
  fields.push(confirmation);
  const wizard=form(fields,"Validar e abrir editor",async()=>{
    if(!confirmed.checked)throw new Error("Confirme os dados operacionais antes de continuar.");
    const result=await api("/v1/designer/compile",{...source,intent,automation:automation.read(),...(topic?{agent_topic:topic.value}:{})});
    workflowDirty=null;current="builder";$("breadcrumb").textContent="Editor de fluxos";
    for(const n of nav.children)n.setAttribute("aria-current",n.dataset.page==="builder"?"page":"false");
    wfEditor(null,result.draft);message.textContent="Rascunho validado. Confira e salve explicitamente uma versão antes de executar.";
  });
  show(el("div","section",heading("Configurar a proposta","O designer requer dados operacionais explícitos; não inventa valores nem registros."),back,panel("Proposta",designerSummary(intent)),panel("Dados operacionais",wizard,notice("Use identificadores opacos. Valores e metadados serão armazenados na versão apenas quando você salvar no editor."))));
}
