"use strict";
// Governed text ingestion and native retrieval diagnostics. No model or filesystem calls from browser.
const ksProfiles={"":"Todos",generic:"Genérico",legal:"Jurídico",technical:"Técnico",structured:"Estruturado",long_document:"Documento extenso",
 petition:"Petição",linkedin:"LinkedIn",instagram:"Instagram",facebook:"Facebook",x:"X",enterprise:"Corporativo",code:"Código",api:"API",multimodal:"Multimodal",image:"Imagem",table:"Tabela",diagram:"Diagrama"};
const ksStrategies={search:"Busca",overview:"Visão geral",summary:"Resumo extrativo",graph:"GraphRAG",agentic:"Agentic RAG"};
function ksEvaluation(topic,profile,strategy,limit,expected){
  if(!topic.trim()||topic.trim().length>500)throw new Error("Informe uma pergunta válida.");
  if(!Object.hasOwn(ksStrategies,strategy)||!Object.hasOwn(ksProfiles,profile))throw new Error("Estratégia ou perfil inválido.");
  if(!Number.isInteger(limit)||limit<1||limit>(strategy==="summary"?20:5))throw new Error("Quantidade de resultados inválida.");
  if(expected.length>10||new Set(expected).size!==expected.length)throw new Error("Selecione até 10 documentos distintos.");
  return {topic:topic.trim(),profile:profile||null,strategy,limit,expected_documents:expected};
}
function ksEvidence(chunks){
  return chunks.length?el("div","fields",chunks.map(c=>el("article","knowledge-evidence",
    el("strong","",c.document||c.section||c.profile),el("small","muted",c.locator+" · "+c.chunk_id),
    c.parent_id?el("small","muted","Chunk pai: "+c.parent_id):null,
    c.score!=null?el("span","muted","Score: "+c.score):null,el("p","",c.excerpt)))):notice("Nenhum trecho encontrado.");
}
async function knowledgeStudio(){
  workflowDirty=null;
  const data=await optional("/v1/knowledge-studio/catalog");
  const slots=allowed("knowledge_manage")?await optional("/v1/knowledge-studio/slots"):null;
  const docs=data?.documents||[],q=input("search","",{placeholder:"Buscar documento"}),rows=el("div","rows");
  function draw(){
    const matches=docs.filter(d=>d.resource.toLocaleLowerCase("pt-BR").includes(q.value.trim().toLocaleLowerCase("pt-BR")));
    rows.replaceChildren(...(matches.length?matches.map(d=>el("div","task",el("div","",el("strong","",d.resource),el("small","muted",d.classification+" · "+(d.model_allowed?"Modelo permitido pela ACL":"Somente recuperação"))),
      el("span","pill",d.chunks+" chunks"),button("Inspecionar",()=>ksInspect(d.resource),"link-btn"))):[notice("Nenhum documento disponível.")]));
  }
  q.addEventListener("input",draw);draw();
  const manager=slots?panel("Documentos gerenciados",notice("Selecione um espaço previamente autorizado pelo operador. Rascunhos não entram no RAG."),
    slots.slots.length?el("div","rows",slots.slots.map(s=>el("div","task",el("div","",el("strong","",s.resource),el("small","muted",s.published_version?"Publicado v"+s.published_version:"Não publicado")),el("span","pill","v"+s.latest_version),button("Gerenciar",()=>ksManage(s),"link-btn")))):notice("Nenhum espaço autorizado para gerenciamento.")):null;
  show(el("div","section",heading("Estúdio de conhecimento","Gerencie evidências, inspecione chunks e teste a recuperação governada."),
    data?el("div","grid metrics",metric("Documentos",num(docs.length),"Recursos autorizados"),metric("Chunks",num(docs.reduce((n,d)=>n+d.chunks,0)),"Corpus atual"),metric("Recuperação","BM25","Local, sem inferência")):notice("Catálogo indisponível. Verifique o corpus e as permissões."),
    panel("Catálogo de conhecimento",field("Buscar documento",q),rows),manager,
    panel("Laboratório de recuperação",notice("Compare estratégias usando os mesmos documentos autorizados. Não há chamadas ao LLM."),button("Testar recuperação",()=>ksLab(docs),"primary"))));
}
async function ksInspect(resource,version=null,offset=0,viewKind="parents"){
  const endpoint=version===null?"/v1/knowledge-studio/inspect":"/v1/knowledge-studio/version";
  const result=await api(endpoint,{resource,offset,limit:10,view:viewKind,...(version===null?{}:{version})});
  const mode=select({parents:"Chunks nativos",children:"Parent-child (simulação local)"});mode.value=viewKind;
  mode.addEventListener("change",()=>run(()=>ksInspect(resource,version,0,mode.value)));
  const back=button("Voltar ao conhecimento",()=>render("knowledge"));
  const prev=button("Anterior",()=>ksInspect(resource,version,Math.max(0,offset-10),viewKind));prev.disabled=offset===0;
  const next=button("Próxima",()=>ksInspect(resource,version,offset+10,viewKind));next.disabled=offset+10>=result.total;
  show(el("div","section",heading(resource,version===null?"Documento publicado ou fonte autorizada.":"Prévia da versão "+version),el("div","actions",back),
    panel("Trechos",field("Visualização",mode),notice("Total: "+result.total+" · "+(viewKind==="children"?"Simulação; não altera o RAG ativo.":"Chunking nativo por perfil.")),ksEvidence(result.chunks),el("div","actions",prev,next))));
}
function ksManage(slot){
  const resource=slot.resource,content=textarea(512*1024),file=input("file","",{accept:".md,.txt,.csv,.jsonl",className:"knowledge-file"}),fileStatus=el("div","notice");
  let dirty=false,loadedFile=null;
  workflowDirty=()=>dirty;
  content.addEventListener("input",()=>{dirty=true;loadedFile=null;file.value="";fileStatus.textContent="";});
  file.addEventListener("change",()=>run(async()=>{
    const selected=file.files?.[0];if(!selected)return;
    if(selected.size>512*1024)throw new Error("Arquivo excede 512 KiB.");
    const suffix=resource.slice(resource.lastIndexOf(".")).toLowerCase();
    if(!selected.name.toLowerCase().endsWith(suffix))throw new Error("O tipo do arquivo deve corresponder ao espaço autorizado.");
    let text;try{text=new TextDecoder("utf-8",{fatal:true}).decode(await selected.arrayBuffer());}catch{throw new Error("Utilize um arquivo UTF-8 válido.");}
    content.value=text;loadedFile=selected.name;dirty=true;fileStatus.textContent="Arquivo carregado: "+loadedFile+". Ainda não salvo.";
  }));
  const upload=form([field("Arquivo UTF-8 (opcional)",file),fileStatus,field("Conteúdo",content)],"Salvar nova versão",async()=>{
    if(new TextEncoder().encode(content.value).length>512*1024)throw new Error("Conteúdo excede 512 KiB.");
    if(!confirm("Salvar rascunho desta base? Nenhum agente será executado."))return;
    const saved=await api("/v1/knowledge-studio/stage",{resource,expected_version:slot.latest_version,text:content.value});
    dirty=false;ksManage(saved);message.textContent="Versão salva. Inspecione e publique quando estiver pronta.";
  });
  const versionRows=slot.versions.map(v=>el("div","task",el("div","",el("strong","","Versão "+v.version),el("small","muted",v.chunk_count+" chunks · "+v.created.slice(0,10))),
    el("span","pill",slot.published_version===v.version?"Publicada":"Não publicada"),el("div","actions",
      button("Prévia",async()=>{if(dirty&&!confirm("Descartar alterações locais?"))return;workflowDirty=null;await ksInspect(resource,v.version);},"link-btn"),
      slot.published_version!==v.version?button("Publicar",async()=>{
        if(dirty&&!confirm("Descartar alterações locais?"))return;
        if(!confirm("Publicar esta versão para o RAG autorizado? Trabalhos futuros poderão usar seu conteúdo."))return;
        const updated=await api("/v1/knowledge-studio/publish",{resource,version:v.version,expected_published:slot.published_version});
        dirty=false;ksManage(updated);
      },"secondary"):null)));
  show(el("div","section",heading(resource,"Espaço privado · "+slot.classification+" · "+(slot.model_allowed?"ACL permite modelo":"Somente recuperação")),
    el("div","actions",button("Voltar ao conhecimento",()=>render("knowledge")),
    slot.published_version?button("Retirar publicação",async()=>{
      if(dirty&&!confirm("Descartar alterações locais?"))return;
      if(!confirm("Retirar esta versão do RAG? O histórico será preservado."))return;
      const updated=await api("/v1/knowledge-studio/withdraw",{resource,expected_published:slot.published_version});dirty=false;ksManage(updated);
    },"danger"):null),
    el("div","wf-editor",panel("Adicionar versão",notice("Aceita Markdown, texto, CSV ou JSONL conforme o espaço. Não envie credenciais nem dados sensíveis."),upload),
      panel("Histórico",versionRows.length?el("div","rows",versionRows):notice("Nenhuma versão salva.")))));
}
function ksLab(docs){
  const topic=textarea(),profile=select(ksProfiles),strategy=select(ksStrategies),limit=input("number","4",{required:true,min:1,max:5,step:1});
  strategy.addEventListener("change",()=>{limit.max=strategy.value==="summary"?20:5;if(Number(limit.value)>Number(limit.max))limit.value=limit.max;});
  const expected=docs.map(d=>{const [node,control]=check(d.resource);return {node,control,resource:d.resource};});
  const result=el("div","fields",notice("Execute uma consulta para comparar resultados."));
  const queryForm=form([field("Pergunta",topic),field("Perfil",profile),field("Estratégia",strategy),field("Top K",limit),
    el("div","fields",el("strong","","Documentos relevantes esperados (opcional, até 10)"),...expected.map(e=>e.node))],"Testar recuperação",async()=>{
      const payload=ksEvaluation(topic.value,profile.value,strategy.value,Number(limit.value),expected.filter(e=>e.control.checked).map(e=>e.resource));
      const r=await api("/v1/knowledge-studio/evaluate",payload);
      const m=r.metrics;
      result.replaceChildren(el("div","grid metrics",metric("Resultados",num(r.hits.length),"Trechos recuperados"),metric("Chamadas LLM",num(r.llm_calls),"Consulta local"),
        ...(m?[metric("Precisão@K",num(Math.round(m.precision_at_k*100))+"%","Documentos relevantes únicos / K"),metric("Recall",num(Math.round(m.recall*100))+"%","Documentos esperados recuperados"),metric("Reciprocal rank",num(m.reciprocal_rank),"Primeira evidência relevante")]:[])),
        ksEvidence(r.hits),r.agentic_report?panel("Relatório Agentic RAG",details(r.agentic_report)):notice("Consulta finalizada."));
    });
  show(el("div","section",heading("Laboratório de recuperação","Teste BM25, GraphRAG, resumo extrativo e Agentic RAG sobre o corpus autorizado."),
    button("Voltar ao conhecimento",()=>render("knowledge")),el("div","wf-editor",panel("Consulta",queryForm),panel("Resultado",result))));
}
