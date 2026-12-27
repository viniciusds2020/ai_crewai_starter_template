"use strict";
// Uses the authenticated portal API, never stores credentials or invokes models locally.
const agentBase={title:"",template:"workforce_architecture",role:"",goal:"",instructions:"",expected_output:""};
function agentSpec(values){
  const result=Object.fromEntries(Object.keys(agentBase).map(k=>[k,String(values[k]??"").trim()]));
  const limits={title:120,role:120,goal:500,instructions:1500,expected_output:500};
  for(const [key,max] of Object.entries(limits)){
    if(!result[key]||result[key].length>max||/[{}]/.test(result[key]))throw new Error("Preencha os campos com texto literal dentro dos limites.");
  }
  if(!Object.hasOwn(templates,result.template))throw new Error("Selecione um modelo nativo válido.");
  return result;
}
async function agentStudio(){
  workflowDirty=null;
  const data=await api("/v1/agent-studio");
  const search=input("search","",{placeholder:"Buscar agente"}),list=el("div","rows");
  function draw(){
    const q=search.value.trim().toLocaleLowerCase("pt-BR");
    const items=data.agents.filter(a=>a.title.toLocaleLowerCase("pt-BR").includes(q));
    list.replaceChildren(...(items.length?items.map(a=>el("div","task",
      el("div","",el("strong","",a.title),el("small","muted",a.published_version?"Publicado v"+a.published_version:"Rascunho")),
      el("span","pill","v"+a.latest_version),button("Configurar",async()=>agentEditor(await api("/v1/agent-studio/detail",{agent_id:a.agent_id})),"link-btn"))):[notice("Nenhum agente encontrado.")]));
  }
  search.addEventListener("input",draw);draw();
  show(el("div","section",heading("Estúdio de agentes","Configure, teste e publique especialistas CrewAI privados."),
    panel("Novo agente",notice("O agente utiliza a equipe nativa de pesquisa e redação, a base autorizada e a revisão de resultados."),button("Criar agente",()=>agentEditor(),"primary")),
    panel("Meus agentes",field("Buscar",search),list)));
}
function agentEditor(data=null){
  const spec=data?.spec||agentBase,event=uuid();
  let dirty=!data,submitted=null,testEvent=uuid(),testPayload=null;
  workflowDirty=()=>dirty;
  const title=input("text",spec.title,{required:true,maxLength:120}),role=input("text",spec.role,{required:true,maxLength:120}),
    base=select(templates),goal=textarea(500),instructions=textarea(1500),output=textarea(500),status=el("div","notice");
  base.value=spec.template;goal.value=spec.goal;instructions.value=spec.instructions;output.value=spec.expected_output;
  const read=()=>agentSpec({title:title.value,role:role.value,template:base.value,goal:goal.value,instructions:instructions.value,expected_output:output.value});
  const editor=form([field("Nome do agente",title),field("Modelo nativo e estratégia de conhecimento",base),field("Função",role),
    field("Objetivo",goal),field("Instruções da tarefa",instructions),field("Resultado esperado",output)],"Salvar versão",async()=>{
      const body=read();
      if(!data&&submitted&&submitted!==JSON.stringify(body))throw new Error("Confira a lista antes de reenviar uma criação alterada.");
      await api("/v1/agent-studio/validate",body);
      if(!data)submitted=JSON.stringify(body);
      const saved=await api(data?"/v1/agent-studio/update":"/v1/agent-studio",data?{agent_id:data.agent_id,expected_version:data.version,spec:body}:{event_id:event,spec:body});
      dirty=false;agentEditor(saved);
    });
  const validate=button("Validar sem executar",async()=>{
    if(!editor.reportValidity())return;
    await api("/v1/agent-studio/validate",read());status.textContent="Configuração válida. Nenhuma chamada ao modelo.";
  });
  const historical=!!data&&data.version!==data.latest_version;
  const save=editor.querySelector("button[type=submit]");
  const testTopic=textarea(),testStatus=el("div","notice");
  const openJob=async id=>{if(dirty&&!confirm("Descartar alterações não salvas?"))return;workflowDirty=null;await jobDetail(id);};
  const testForm=form([field("Assunto de teste",testTopic)],"Enfileirar teste CrewAI",async()=>{
    if(dirty||!data)throw new Error("Salve a versão antes de testar.");
    const payload={agent_id:data.agent_id,version:data.version,topic:testTopic.value.trim(),event_id:testEvent};
    if(testPayload&&JSON.stringify(payload)!==testPayload)throw new Error("Confira as execuções anteriores antes de alterar um teste enviado.");
    if(!confirm("Executar teste da versão "+data.version+"? Consome franquia e pode gerar custo do modelo."))return;
    testPayload=JSON.stringify(payload);
    const result=await api("/v1/agent-studio/test",payload);
    testEvent=uuid();testPayload=null;
    testStatus.replaceChildren(notice("Teste enfileirado: "+result.job_id),button("Ver trabalho",()=>openJob(result.job_id),"link-btn"));
  });
  const publish=button("Publicar versão",async()=>{
    if(dirty||!data||!confirm("Publicar esta versão exata para uso em serviços? Revise os testes e as instruções antes de confirmar."))return;
    agentEditor(await api("/v1/agent-studio/publish",{agent_id:data.agent_id,version:data.version}));
  },"primary");
  function sync(){
    save.disabled=historical||(!dirty&&!!data);
    publish.disabled=!data||dirty||data.published;
    testForm.querySelector("button[type=submit]").disabled=!data||dirty;
  }
  editor.addEventListener("input",()=>{dirty=true;status.textContent="";sync();});
  editor.addEventListener("change",()=>{dirty=true;status.textContent="";sync();});
  if(historical)for(const control of editor.querySelectorAll("input,textarea,select"))control.disabled=true;
  const versions=select(data?Object.fromEntries(data.versions.map(v=>[String(v.version),"Versão "+v.version+(v.published?" · publicada":" · rascunho")])):{"":"Nova versão"});
  if(data){versions.value=String(data.version);versions.addEventListener("change",()=>run(async()=>{
    if(dirty&&!confirm("Descartar alterações não salvas?")){versions.value=String(data.version);return;}
    agentEditor(await api("/v1/agent-studio/detail",{agent_id:data.agent_id,version:Number(versions.value)}));
  }));}
  sync();
  show(el("div","section",heading(data?"Configurar agente":"Criar agente","Defina instruções literais; não inclua segredos, ferramentas, caminhos ou placeholders."),
    el("div","actions",button("Voltar aos agentes",()=>render("agents")),data?field("Histórico",versions):null),
    el("div","wf-editor",panel("Configuração",editor,validate,status),
      panel("Playground e publicação",notice(data?"Versão "+data.version+(data.published?" publicada.":" em rascunho."):"Salve a primeira versão para testar."),
        testForm,testStatus,publish,notice("Testes usam o worker normal, as cotas e a revisão humana. Publicar não executa o agente."))),
    panel("Testes anteriores",data?.tests.length?el("div","rows",data.tests.map(t=>el("div","task",
      el("div","",el("strong","","Versão "+t.version),el("small","muted",t.job_id)),button("Ver trabalho",()=>openJob(t.job_id),"link-btn")))):notice("Nenhum teste registrado."))
  ));
}
