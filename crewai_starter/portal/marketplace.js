"use strict";
// The catalog is read-only; typed tenant inputs are required for an installation.
const marketCategories={legal:"Jurídico",technical:"Manuais técnicos",finance:"Financeiro",commercial:"Comercial",
 administration:"Administrativo",architecture:"Arquitetura",projects:"Projetos",marketing:"Marketing",quality:"Qualidade",knowledge:"Conhecimento"};
const marketIcons={legal:"§",technical:"▤",finance:"$",commercial:"◉",administration:"▣",architecture:"◇",projects:"◫",marketing:"✎",quality:"✓",knowledge:"≋"};
function marketFilter(solutions,category,query){
  const q=query.trim().toLocaleLowerCase("pt-BR");
  return solutions.filter(s=>(!category||s.category===category)&&(!q||[s.title,s.summary,marketCategories[s.category]].some(v=>String(v).toLocaleLowerCase("pt-BR").includes(q))));
}
async function marketplaceView(){
  workflowDirty=null;
  const data=await optional("/v1/marketplace/catalog");
  if(!data){show(el("div","section",heading("Marketplace","Soluções reutilizáveis de agentes e automações."),notice("Marketplace indisponível neste ambiente.")));return;}
  const history=await api("/v1/marketplace/installations");
  const search=input("search","",{placeholder:"Buscar soluções"}),category=select({"":"Todas as categorias",...marketCategories}),cards=el("div","market-grid");
  function draw(){
    const matches=marketFilter(data.solutions,category.value,search.value);
    cards.replaceChildren(...(matches.length?matches.map(s=>el("article","market-card",
      el("div","market-card-head",el("span","market-icon",marketIcons[s.category]),el("span","pill","v"+s.version)),
      el("small","muted",marketCategories[s.category]),el("h2","",s.title),el("p","muted",s.summary),
      el("div","market-meta",el("span","pill",s.requires_agent?"CrewAI + automação":"Automação determinística"),el("span","muted",s.steps_count+" etapas")),
      s.installable?null:notice("Seu perfil não permite agentes neste ambiente."),
      button("Ver solução",()=>marketplaceDetail(s.slug,s.version),"secondary"))):[notice("Nenhuma solução encontrada.")]));
  }
  search.addEventListener("input",draw);category.addEventListener("change",draw);draw();
  show(el("div","section",heading("Marketplace","Escolha soluções publicadas pela Data-Flow e configure seus próprios dados."),
    el("div","market-filters",field("Buscar",search),field("Categoria",category)),cards,
    panel("Minhas instalações",history.installations.length?el("div","rows",history.installations.map(i=>el("div","task",
      el("div","",el("strong","",i.slug),el("small","muted",i.installed_at.slice(0,10))),el("span","pill","v"+i.version),
      button("Abrir fluxo",async()=>openInstalled(await api("/v1/workflows/detail",{workflow_id:i.workflow_id})),"link-btn")))):notice("Nenhuma solução instalada."))));
}
function openInstalled(data){
  current="builder";$("breadcrumb").textContent="Editor de fluxos";
  for(const n of nav.children)n.setAttribute("aria-current",n.dataset.page==="builder"?"page":"false");
  wfEditor(data);
}
function marketAutomation(step){
  const id=input("text","",{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"}),fields=[field("Identificador do registro",id)];
  let read,extra=()=>({});
  if(step.workflow==="document_intake"){
    const cat=select({legal:"Jurídico",technical:"Técnico",invoice:"Nota/fatura",other:"Outro",unknown:"Desconhecido"}),[complete,c]=check("Metadados completos");
    fields.push(field("Categoria",cat),complete);
    read=()=>({category:cat.value,metadata_complete:c.checked});
  }else if(step.workflow==="invoice_reconciliation"){
    const amount=()=>input("number","",{required:true,min:0,max:1000000000000,step:1}),expected=amount(),received=amount(),tol=input("number","0",{required:true,min:0,max:1000000000000,step:1});
    fields.push(field("Valor esperado (centavos)",expected),field("Valor recebido (centavos)",received),field("Tolerância (centavos)",tol));
    read=()=>({expected_cents:expected.valueAsNumber,received_cents:received.valueAsNumber});extra=()=>({tolerance_cents:tol.valueAsNumber});
  }else{
    const [consent,c]=check("Consentimento de contato"),[qualified,q]=check("Lead qualificado");
    fields.push(consent,qualified);read=()=>({consent_to_contact:c.checked,qualified:q.checked});
  }
  return {node:el("div","wf-record",el("strong","",workflows[step.workflow]),fields),
    read:()=>({kind:"automation",step_id:step.id,automation:{batch:{workflow:step.workflow,records:[{record_id:id.value,...read()}],...extra()}}})};
}
async function marketplaceDetail(slug,version){
  const solution=await api("/v1/marketplace/detail",{slug,version});
  const event=uuid(),bindings=[];
  const steps=solution.steps.map(s=>s.kind==="automation"?{kind:s.kind,id:s.id,next:s.next,automation:wfAutomation(s.workflow)}:
    s.kind==="agent"?{kind:s.kind,id:s.id,next:s.next,job:{template:s.template,topic:""}}:s);
  const diagram=el("div","wf-canvas");
  function draw(id){diagram.replaceChildren(wfGraph(steps,id,draw));}draw(steps[0].id);
  for(const s of solution.steps){
    if(s.kind==="automation")bindings.push(marketAutomation(s));
    if(s.kind==="agent"){
      const topic=textarea();bindings.push({node:el("div","wf-record",el("strong","",templates[s.template]),field("Assunto do agente",topic)),
        read:()=>({kind:"agent",step_id:s.id,topic:topic.value})});
    }
  }
  const installForm=solution.installable?form(bindings.map(b=>b.node),"Instalar no editor de fluxos",async()=>{
    if(!confirm("Instalar esta versão com os dados informados? Nenhuma automação ou agente será executado agora."))return;
    const result=await api("/v1/marketplace/install",{slug,version,event_id:event,bindings:bindings.map(b=>b.read())});
    openInstalled(result.workflow);
    message.textContent="Solução instalada. Confira a definição e execute apenas quando estiver pronta.";
  }):notice("Instalação não disponível para seu perfil ou política de processamento.");
  show(el("div","section",heading(solution.title,solution.summary),el("div","actions",button("Voltar ao marketplace",marketplaceView),
      el("span","pill","Versão "+solution.version),el("span","pill",marketCategories[solution.category])),
    el("div","wf-editor",panel("Fluxo da solução",diagram,notice("A topologia publicada não contém dados de clientes.")),
      panel("Configurar instalação",notice("Informe um registro por automação e o assunto de cada agente. Depois você poderá editar outros registros no editor."),installForm))));
}
