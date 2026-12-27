"use strict";
// A guided client of the existing workflow API. No new executor, storage or permissions.
const studioKinds={
  automation:{title:"Automação de negócio",description:"Avalie regras e encaminhe exceções para revisão, sem consumir LLM.",icon:"↯"},
  agent:{title:"Agente especializado",description:"Configure um trabalho CrewAI com triagem documental inicial e revisão humana.",icon:"◎"},
  hybrid:{title:"Processo agentico",description:"Combine uma regra de negócio, condição, agente CrewAI e aprovação.",icon:"◇"}
};

function studioDraft(kind,title,automation,template,topic,canGenerate,agent=null){
  if(!Object.hasOwn(studioKinds,kind))throw new Error("Tipo de serviço inválido.");
  if(!title.trim()||title.trim().length>120)throw new Error("Informe um nome de serviço válido.");
  if(!automation?.batch||!Object.hasOwn(workflows,automation.batch.workflow))throw new Error("Selecione uma regra de negócio.");
  if(kind==="agent"&&automation.batch.workflow!=="document_intake")throw new Error("O serviço de agente exige triagem documental.");
  if(kind!=="automation"&&(!canGenerate||!Object.hasOwn(templates,template)))throw new Error("Seu perfil não permite este agente.");
  if(kind!=="automation"&&(!topic.trim()||topic.trim().length>500))throw new Error("Informe o assunto do agente.");
  // Every exception requires review; only an all-ready batch can dispatch an agent.
  const steps=[
    {kind:"automation",id:"intake",automation:wfCopy(automation),next:"decision"},
    {kind:"branch",id:"decision",source:"intake",predicate:"all_ready",if_true:kind==="automation"?"done":"agent",if_false:"review"}
  ];
  if(kind!=="automation")steps.push({kind:"agent",id:"agent",job:{template,topic:topic.trim(),...(agent?{agent}: {})},next:"review"});
  steps.push({kind:"approval",id:"review",next:"done"},{kind:"end",id:"done"});
  const draft={title:title.trim(),steps};
  const errors=wfErrors(draft);
  if(errors.length)throw new Error(errors.join(" "));
  return draft;
}

function studioFilter(items,query){
  const q=query.trim().toLocaleLowerCase("pt-BR");
  return items.filter(w=>w.title.toLocaleLowerCase("pt-BR").includes(q));
}

function studioOpenEditor(data){
  workflowDirty=null;current="builder";$("breadcrumb").textContent="Editor de fluxos";
  for(const n of nav.children)n.setAttribute("aria-current",n.dataset.page==="builder"?"page":"false");
  wfEditor(data);
}

async function serviceStudio(){
  workflowDirty=null;
  const data=await optional("/v1/workflows");
  if(!data){show(el("div","section",heading("Estúdio de serviços","Crie serviços reutilizáveis."),notice("Editor de fluxos indisponível. Confira a configuração do ambiente.")));return;}
  const search=input("search","",{placeholder:"Buscar pelo nome do serviço"}),list=el("div","rows");
  function draw(){
    const matches=studioFilter(data.workflows,search.value);
    list.replaceChildren(...(matches.length?matches.map(w=>el("div","task",el("div","",el("strong","",w.title),el("small","muted","Atualizado em "+w.updated_at.slice(0,10))),el("span","pill","v"+w.latest_version),
      button("Abrir serviço",async()=>studioOpenEditor(await api("/v1/workflows/detail",{workflow_id:w.workflow_id})),"link-btn"))):[notice("Nenhum serviço encontrado.")]));
  }
  search.addEventListener("input",draw);draw();
  const options=Object.entries(studioKinds).filter(([k])=>k==="automation"||allowed("generate")).map(([k,v])=>
    el("article","studio-option",el("span","market-icon",v.icon),el("h2","",v.title),el("p","muted",v.description),button("Configurar",()=>studioWizard(k),"primary")));
  show(el("div","section",heading("Estúdio de serviços","Crie e gerencie serviços a partir dos fluxos nativos CrewAI."),
    panel("Novo serviço",el("div","studio-options",options),allowed("generate")?null:notice("Seu perfil permite apenas automações.")),
    panel("Meus serviços",notice("Todos os seus fluxos salvos, incluindo soluções instaladas do Marketplace."),field("Buscar serviço",search),list),
    el("div","actions",button("Abrir Marketplace",()=>render("marketplace")),button("Editor avançado",()=>render("builder")))));
}

async function studioWizard(kind){
  if(!Object.hasOwn(studioKinds,kind)||(kind!=="automation"&&!allowed("generate")))return;
  const title=input("text","",{required:true,maxLength:120});
  const automation=automationFields(kind==="agent"?{document_intake:workflows.document_intake}:workflows);
  const profiles=kind!=="automation"&&session.agentStudio?await optional("/v1/agent-studio"):null;
  const published=(profiles?.agents||[]).filter(a=>a.published_version);
  const choices={...templates,...Object.fromEntries(published.map(a=>["custom_"+a.agent_id,a.published_title+" (personalizado v"+a.published_version+")"]))};
  const template=select(choices),topic=textarea(),status=el("div","wf-validation"),preview=el("ol","studio-plan");
  const event=uuid();
  // Keep the same event and identical payload after a lost create response.
  let submitted=null,dirty=true;
  workflowDirty=()=>dirty;
  const read=()=>{
    const custom=published.find(a=>"custom_"+a.agent_id===template.value);
    return studioDraft(kind,title.value,automation.read(),custom?custom.published_template:template.value,topic.value,allowed("generate"),
      custom?{agent_id:custom.agent_id,version:custom.published_version}:null);
  };
  const agentFields=kind==="automation"?[]:[field("Especialidade do agente",template),field("Assunto e objetivo do trabalho",topic),
    notice("O agente consulta somente o conhecimento autorizado. Não recebe automaticamente os registros ou resultados da regra.")];
  preview.replaceChildren(...[
    el("li","","Avaliar a regra de negócio."),
    el("li","",kind==="automation"?"Todos prontos: concluir; exceção: solicitar revisão.":"Todos prontos: executar o agente CrewAI; exceção: solicitar revisão sem agente."),
    ...(kind==="automation"?[]:[el("li","","Revisar a saída do agente e aprovar o processo.")]),
    el("li","","Concluir após as aprovações exigidas.")
  ]);
  const fields=[field("Nome do serviço",title),automation.node,...agentFields];
  const wizard=form(fields,"Criar serviço",async()=>{
    const draft=read();
    if(submitted&&JSON.stringify(draft)!==submitted)throw new Error("Uma criação já foi enviada. Confira a lista de serviços antes de alterar e reenviar.");
    if(!confirm("Salvar este serviço como versão 1? Nenhuma execução será iniciada."))return;
    await api("/v1/workflows/validate",draft);
    submitted=JSON.stringify(draft);
    const saved=await api("/v1/workflows",{event_id:event,draft});
    dirty=false;studioOpenEditor(saved);
    message.textContent="Serviço criado. Revise o fluxo e execute a versão salva quando estiver pronto.";
  });
  const validate=button("Validar configuração",async()=>{
    if(!wizard.reportValidity())return;
    const r=await api("/v1/workflows/validate",read());
    status.replaceChildren(notice("Configuração válida: "+r.steps+" etapas, "+r.agent_steps+" agente(s). Nenhuma execução realizada."));
  });
  wizard.addEventListener("input",()=>status.replaceChildren());
  wizard.addEventListener("change",()=>status.replaceChildren());
  show(el("div","section",heading(studioKinds[kind].title,"Configure os dados iniciais e revise o processo antes de salvar."),
    el("div","actions",button("Voltar aos serviços",()=>render("studio"))),
    el("div","wf-editor",panel("Configuração",wizard,validate,status),
      panel("Como funciona",preview,notice("Os dados e o assunto ficam gravados na versão. Use IDs fictícios ou opacos; não envie informações sensíveis. Você pode editar e versionar no editor de fluxos."))),
    notice("A validação não executa o serviço. A execução explícita usa as franquias e aprovações existentes.")));
}
