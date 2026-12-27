"use strict";
// All nodes are native process steps. The diagram edits data, never executable code.
const wfKinds={automation:"Automação",branch:"Condição",approval:"Aprovação humana",agent:"Agente CrewAI",end:"Conclusão"};
const wfPredicates={all_ready:"Todos prontos",has_review:"Há revisão",has_blocked:"Há bloqueio"};
const wfIcons={automation:"↯",branch:"◇",approval:"✓",agent:"◎",end:"■"};
const wfId=()=> "n_"+uuid().slice(0,12);
const wfCopy=value=>JSON.parse(JSON.stringify(value));
const wfRecord=workflow=>({record_id:"registro-1",...(workflow==="document_intake"?{category:"legal",metadata_complete:false}:workflow==="invoice_reconciliation"?{expected_cents:0,received_cents:0}:{consent_to_contact:false,qualified:false})});
function wfAutomation(workflow="document_intake"){
  return {batch:{workflow,records:[wfRecord(workflow)],...(workflow==="invoice_reconciliation"?{tolerance_cents:0}:{})}};
}
function wfTemplate(branch=false){
  const a={id:wfId(),kind:"automation",automation:wfAutomation()},h={id:wfId(),kind:"approval"},e={id:wfId(),kind:"end"};
  h.next=e.id;
  if(!branch){a.next=h.id;return {title:"Nova automação",steps:[a,h,e]};}
  const b={kind:"branch",id:wfId(),source:a.id,predicate:"all_ready",if_true:e.id,if_false:h.id};
  a.next=b.id;
  return {title:"Triagem com decisão",steps:[a,b,h,e]};
}
function wfTargets(step){
  if(step.kind==="end")return [];
  if(step.kind==="branch")return [[step.if_true,"Sim"],[step.if_false,"Não"]];
  return [[step.next,""]];
}
function wfLabel(step){
  return step.kind==="automation"?workflows[step.automation.batch.workflow]:
    step.kind==="branch"?wfPredicates[step.predicate]:
    step.kind==="agent"?templates[step.job.template]:wfKinds[step.kind];
}
function wfErrors(draft){
  const errors=[],steps=draft.steps,ids=new Map(steps.map((s,i)=>[s.id,i]));
  if(!draft.title.trim()||draft.title.length>120)errors.push("Informe um título válido.");
  if(steps.length<2||steps.length>12)errors.push("O fluxo precisa ter de 2 a 12 etapas.");
  if(steps[0]?.kind!=="automation")errors.push("A primeira etapa deve ser uma automação.");
  if(ids.size!==steps.length)errors.push("Identificadores de etapas duplicados.");
  if(steps.filter(s=>s.kind==="agent").length>2)errors.push("O máximo é de dois agentes por fluxo.");
  if(steps.some(s=>s.kind==="agent")&&!allowed("generate"))errors.push("Seu perfil não pode executar agentes.");
  const incoming=new Map(steps.length?[[steps[0].id,new Set()]]:[]);
  for(const [i,s] of steps.entries()){
    const tag="Etapa "+(i+1)+" ("+wfKinds[s.kind]+")";
    if(!incoming.has(s.id)){errors.push(tag+": não alcançável.");continue;}
    const guaranteed=new Set(incoming.get(s.id));
    if(s.kind==="branch"&&!guaranteed.has(s.source))errors.push(tag+": a automação consultada deve existir em todos os caminhos anteriores.");
    if(s.kind==="automation"){
      guaranteed.add(s.id);
      const b=s.automation.batch,seen=new Set();
      if(!b.records.length||b.records.length>100)errors.push(tag+": use de 1 a 100 registros.");
      for(const rec of b.records){
        if(!/^[A-Za-z0-9_-]{1,64}$/.test(rec.record_id)||seen.has(rec.record_id))errors.push(tag+": identificador de registro ausente, inválido ou duplicado.");
        seen.add(rec.record_id);
        if(b.workflow==="invoice_reconciliation"&&[rec.expected_cents,rec.received_cents,b.tolerance_cents].some(v=>!Number.isInteger(v)||v<0||v>1000000000000))errors.push(tag+": valores em centavos devem ser inteiros válidos.");
      }
    }
    if(s.kind==="agent"&&(!s.job.topic.trim()||s.job.topic.length>500))errors.push(tag+": informe o assunto do agente.");
    for(const [target] of wfTargets(s)){
      if(!ids.has(target)||ids.get(target)<=i){errors.push(tag+": selecione uma próxima etapa posterior.");continue;}
      if(incoming.has(target))incoming.set(target,new Set([...incoming.get(target)].filter(x=>guaranteed.has(x))));
      else incoming.set(target,new Set(guaranteed));
    }
  }
  return [...new Set(errors)];
}
function wfSvg(tag,attrs={},content){
  const n=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));
  if(content!==undefined)n.textContent=content;
  return n;
}
function wfGraph(steps,selected,choose){
  const w=488,h=Math.max(125,steps.length*97+20);
  const svg=wfSvg("svg",{viewBox:"0 0 "+w+" "+h,width:w,height:h,role:"group","aria-label":"Diagrama do fluxo"});
  const defs=wfSvg("defs"),marker=wfSvg("marker",{id:"wf-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"});
  marker.append(wfSvg("path",{d:"M 0 0 L 10 5 L 0 10 z",class:"wf-arrow"}));defs.append(marker);svg.append(defs);
  const positions=new Map(steps.map((s,i)=>[s.id,i]));
  const x=113,y=i=>12+i*97,nw=262,nh=66;
  for(const [i,s] of steps.entries()){
    for(const [target,label] of wfTargets(s)){
      const j=positions.get(target);if(j===undefined||j<=i)continue;
      const branch=s.kind==="branch",right=label==="Não"||(!branch&&j>i+1),rail=right?430+(i%3)*9:50-(i%3)*9;
      let path;
      if(!branch&&j===i+1){path="M244 "+(y(i)+nh)+" V"+y(j);}
      else{const startX=right?x+nw:x;path="M"+startX+" "+(y(i)+nh/2)+" H"+rail+" V"+(y(j)-12)+" H244 V"+y(j);}
      svg.append(wfSvg("path",{d:path,class:"wf-edge "+(label==="Sim"?"wf-true":label==="Não"?"wf-false":""),"marker-end":"url(#wf-arrow)"}));
      if(label)svg.append(wfSvg("text",{x:right?rail-8:rail+8,y:y(i)+nh/2-7,"text-anchor":right?"end":"start",class:"wf-edge-label"},label));
    }
  }
  for(const [i,s] of steps.entries()){
    const g=wfSvg("g",{class:"wf-node wf-"+s.kind+(selected===s.id?" wf-selected":""),role:"button",tabindex:0,"aria-label":"Selecionar etapa "+(i+1)+": "+wfKinds[s.kind],"aria-pressed":String(selected===s.id)});
    g.append(wfSvg("rect",{x,y:y(i),width:nw,height:nh,rx:13,class:"wf-node-bg"}),
      wfSvg("rect",{x:x+12,y:y(i)+12,width:39,height:39,rx:10,class:"wf-node-icon"}),
      wfSvg("text",{x:x+31.5,y:y(i)+37,"text-anchor":"middle",class:"wf-symbol"},wfIcons[s.kind]),
      wfSvg("text",{x:x+62,y:y(i)+24,class:"wf-title"},(i+1)+". "+wfKinds[s.kind]),
      wfSvg("text",{x:x+62,y:y(i)+45,class:"wf-subtitle"},wfLabel(s).slice(0,29)),
      wfSvg("title",{},wfLabel(s)));
    g.addEventListener("click",()=>choose(s.id));
    g.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();choose(s.id);}});
    svg.append(g);
  }
  return svg;
}
async function workflowBuilder(){
  workflowDirty=null;
  const list=await optional("/v1/workflows");
  if(!list){show(el("div","section",heading("Editor de fluxos","Monte processos com as etapas permitidas."),notice("Editor indisponível neste ambiente.")));return;}
  const open=async id=>wfEditor(await api("/v1/workflows/detail",{workflow_id:id}));
  show(el("div","section",heading("Editor de fluxos","Crie, valide e execute versões reutilizáveis de processos."),
    panel("Novo fluxo",el("div","actions",button("Fluxo com aprovação",()=>wfEditor(null,wfTemplate(false)),"primary"),
      button("Triagem com condição",()=>wfEditor(null,wfTemplate(true))))),
    panel("Meus fluxos",list.workflows.length?el("div","rows",list.workflows.map(w=>el("div","task",el("div","",el("strong","",w.title),el("small","muted","Versão "+w.latest_version+" · "+w.updated_at.slice(0,10))),el("span","pill","v"+w.latest_version),button("Abrir",()=>open(w.workflow_id),"link-btn")))):notice("Nenhum fluxo salvo."))));
}
function wfEditor(data=null,initial=null){
  let draft=wfCopy(data?.draft||initial||wfTemplate()),saved=data,selected=draft.steps[0].id,dirty=!data,
    createEvent=uuid(),runEvent=uuid();
  workflowDirty=()=>dirty;
  const graph=el("div","wf-canvas"),inspector=el("div","wf-inspector"),status=el("p","notice"),validation=el("div","wf-validation"),
    history=el("div","section"),title=input("text",draft.title,{required:true,maxLength:120});
  const localButton=(label,action,cls="secondary")=>{const b=el("button",cls,label);b.type="button";b.addEventListener("click",action);return b;};
  const save=button("Salvar versão",()=>saveDesign(false),"primary");
  const copy=button("Salvar como novo",()=>saveDesign(true));
  const execute=button("Executar versão salva",executeDesign,"primary");
  const validate=button("Validar fluxo",async()=>{
    if(!checkGraph())return;
    const r=await api("/v1/workflows/validate",draft);
    validation.replaceChildren(el("p","notice","Válido: "+r.steps+" etapas, "+r.agent_steps+" agentes. Nenhuma execução realizada."));
  });
  const versionBox=el("div","actions"),palette=el("div","wf-palette");
  function updateToolbar(){
    status.textContent=saved?(dirty?"Alterações não salvas · versão "+saved.version:"Versão "+saved.version+" salva"):"Rascunho não salvo";
    save.disabled=!!saved&&(!dirty||saved.version!==saved.latest_version);
    copy.hidden=!saved;
    execute.disabled=dirty||!saved;
    versionBox.replaceChildren();
    if(saved){
      const versions=select(Object.fromEntries(saved.versions.map(v=>[String(v),"Versão "+v])));
      versions.value=String(saved.version);
      versions.addEventListener("change",()=>{
        const chosen=Number(versions.value);
        if(dirty&&!confirm("Descartar alterações locais ao abrir outra versão?")){versions.value=String(saved.version);return;}
        run(async()=>wfEditor(await api("/v1/workflows/detail",{workflow_id:saved.workflow_id,version:chosen})));
      });
      versionBox.append(field("Histórico de versões",versions));
    }
  }
  function redraw(){graph.replaceChildren(wfGraph(draft.steps,selected,id=>{selected=id;redraw();renderInspector();}));}
  function changed(){dirty=true;validation.replaceChildren();updateToolbar();redraw();}
  function checkGraph(){
    const errors=wfErrors(draft);
    validation.replaceChildren(...(errors.length?[el("strong","","Revise o fluxo"),el("ul","",errors.map(e=>el("li","",e)))]:[]));
    return !errors.length;
  }
  function drawHistory(){
    history.replaceChildren(panel("Execuções da definição",saved?.runs.length?el("div","rows",saved.runs.map(r=>
      el("div","task",el("div","",el("strong","","Versão "+r.version),el("small","muted",r.process_id)),el("span","muted",r.created_at.slice(0,10)),button("Ver processo",async()=>{if(!dirty||confirm("Descartar alterações locais?")){workflowDirty=null;await processDetail(r.process_id);}},"link-btn")))):notice("Nenhuma execução registrada.")));
  }
  async function saveDesign(asCopy){
    if(!checkGraph())return;
    let r;
    if(!saved||asCopy){r=await api("/v1/workflows",{event_id:createEvent,draft});}
    else{r=await api("/v1/workflows/update",{workflow_id:saved.workflow_id,expected_version:saved.version,draft});}
    wfEditor(r);
  }
  async function executeDesign(){
    if(!saved||dirty||!confirm("Executar a versão "+saved.version+" com os dados gravados? A execução pode consumir franquias e créditos."))return;
    const r=await api("/v1/workflows/run",{workflow_id:saved.workflow_id,version:saved.version,event_id:runEvent});
    runEvent=uuid();
    saved.runs=[{process_id:r.process_id,version:saved.version,created_at:r.created_at},...saved.runs.filter(x=>x.process_id!==r.process_id)].slice(0,25);
    drawHistory();
    message.textContent="Processo "+r.process_id+" enfileirado. Acompanhe e aprove as etapas na lista de execuções.";
  }
  function optionsFor(items,placeholder="Selecione uma etapa"){
    return Object.fromEntries([["",placeholder],...items.map(s=>[s.id,(draft.steps.indexOf(s)+1)+". "+wfKinds[s.kind]])]);
  }
  function bindSelect(label,options,value,cb){
    const s=select(options);s.value=Object.hasOwn(options,value)?value:"";
    s.addEventListener("change",()=>{cb(s.value);changed();});
    return field(label,s);
  }
  function bindInput(label,value,cb,type="text",attrs={}){
    const i=input(type,String(value??""),attrs);
    i.addEventListener("input",()=>{cb(type==="number"?i.valueAsNumber:i.value);changed();});
    return field(label,i);
  }
  function bindCheck(label,value,cb){
    const [wrapper,c]=check(label);c.checked=value;c.addEventListener("change",()=>{cb(c.checked);changed();});return wrapper;
  }
  function automationInspector(s){
    const b=s.automation.batch,container=el("div","fields");
    const flow=select(workflows);flow.value=b.workflow;
    flow.addEventListener("change",()=>{
      if(!confirm("Trocar regra e substituir os registros desta etapa?")){flow.value=b.workflow;return;}
      s.automation=wfAutomation(flow.value);changed();renderInspector();
    });
    container.append(field("Regra",flow));
    if(b.workflow==="invoice_reconciliation")container.append(bindInput("Tolerância (centavos)",b.tolerance_cents,v=>b.tolerance_cents=v,"number",{min:0,max:1000000000000,step:1}));
    b.records.forEach((rec,i)=>{
      const fields=[bindInput("Identificador do registro",rec.record_id,v=>rec.record_id=v,"text",{maxLength:64})];
      if(b.workflow==="document_intake")fields.push(bindSelect("Categoria",{legal:"Jurídico",technical:"Técnico",invoice:"Nota/fatura",other:"Outro",unknown:"Desconhecido"},rec.category,v=>rec.category=v),bindCheck("Metadados completos",rec.metadata_complete,v=>rec.metadata_complete=v));
      else if(b.workflow==="invoice_reconciliation")fields.push(bindInput("Valor esperado (centavos)",rec.expected_cents,v=>rec.expected_cents=v,"number",{min:0,max:1000000000000,step:1}),bindInput("Valor recebido (centavos)",rec.received_cents,v=>rec.received_cents=v,"number",{min:0,max:1000000000000,step:1}));
      else fields.push(bindCheck("Consentimento de contato",rec.consent_to_contact,v=>rec.consent_to_contact=v),bindCheck("Lead qualificado",rec.qualified,v=>rec.qualified=v));
      const remove=localButton("Remover registro",()=>{b.records.splice(i,1);changed();renderInspector();},"link-btn");remove.disabled=b.records.length<=1;
      container.append(el("div","wf-record",el("strong","","Registro "+(i+1)),fields,remove));
    });
    const add=localButton("Adicionar registro",()=>{b.records.push({...wfRecord(b.workflow),record_id:"registro-"+uuid().slice(0,8)});changed();renderInspector();});
    add.disabled=b.records.length>=100;container.append(add);return container;
  }
  function renderInspector(){
    const i=draft.steps.findIndex(s=>s.id===selected),s=draft.steps[i];if(!s){inspector.replaceChildren(notice("Selecione uma etapa."));return;}
    const following=draft.steps.slice(i+1),previous=draft.steps.slice(0,i).filter(n=>n.kind==="automation");
    const fields=[];
    if(s.kind==="automation")fields.push(automationInspector(s));
    if(s.kind==="agent"){
      if(s.job.agent){
        fields.push(notice("Agente personalizado · versão "+s.job.agent.version+" · "+s.job.agent.agent_id));
        fields.push(localButton("Usar modelo nativo em vez do agente personalizado",()=>{if(confirm("Remover a referência personalizada desta etapa?")){delete s.job.agent;changed();renderInspector();}}));
      }else fields.push(bindSelect("Trabalho",templates,s.job.template,v=>s.job.template=v));
      const t=textarea();t.value=s.job.topic;t.addEventListener("input",()=>{s.job.topic=t.value;changed();});fields.push(field("Assunto do agente",t));
      fields.push(notice("A saída do agente requer revisão antes de liberar a próxima etapa."));
    }
    if(s.kind==="branch"){
      fields.push(bindSelect("Automação consultada",optionsFor(previous),s.source,v=>s.source=v),
        bindSelect("Condição",wfPredicates,s.predicate,v=>s.predicate=v),
        bindSelect("Se verdadeiro (Sim)",optionsFor(following),s.if_true,v=>s.if_true=v),
        bindSelect("Se falso (Não)",optionsFor(following),s.if_false,v=>s.if_false=v));
    }else if(s.kind!=="end")fields.push(bindSelect("Próxima etapa",optionsFor(following),s.next,v=>s.next=v));
    else fields.push(notice("Encerra este caminho."));
    const move=(delta)=>{const j=i+delta;if(j>=0&&j<draft.steps.length){[draft.steps[i],draft.steps[j]]=[draft.steps[j],draft.steps[i]];changed();renderInspector();}};
    const up=localButton("Subir",()=>move(-1)),down=localButton("Descer",()=>move(1)),remove=localButton("Excluir etapa",()=>{
      if(!confirm("Excluir esta etapa? Revise as conexões que apontavam para ela."))return;
      draft.steps.splice(i,1);
      for(const n of draft.steps)for(const k of ["next","if_true","if_false","source"])if(n[k]===s.id)n[k]="";
      selected=draft.steps[Math.max(0,i-1)]?.id;changed();renderInspector();
    },"danger");
    up.disabled=i===0;down.disabled=i===draft.steps.length-1;remove.disabled=draft.steps.length<=2;
    inspector.replaceChildren(el("h2","","Etapa "+(i+1)+" · "+wfKinds[s.kind]),el("p","muted",s.id),el("div","fields",fields),el("div","actions",up,down,remove));
  }
  function addNode(kind){
    if(draft.steps.length>=12){validation.replaceChildren(notice("O fluxo já contém o máximo de 12 etapas."));return;}
    const i=draft.steps.findIndex(s=>s.id===selected),old=draft.steps[i],index=old.kind==="end"?i:i+1;
    const later=draft.steps[index]?.id||"",next=old.next||later,id=wfId();
    const s={kind,id,...(kind==="automation"?{automation:wfAutomation(),next}:kind==="approval"?{next}:kind==="agent"?{job:{template:"knowledge_briefing",topic:""},next}:kind==="branch"?{source:draft.steps.slice(0,index).findLast(s=>s.kind==="automation")?.id||"",predicate:"all_ready",if_true:next,if_false:next}:{})};
    // Simple linear insertion preserves its outgoing connector. Branch insertion
    // leaves explicit route choices to the author rather than guessing.
    if(old.kind!=="end"&&old.kind!=="branch"&&kind!=="end")old.next=id;
    else if(old.kind==="end"&&kind!=="end"){
      const predecessors=draft.steps.slice(0,index).filter(n=>n.next===old.id);
      if(predecessors.length===1)predecessors[0].next=id;
    }
    draft.steps.splice(index,0,s);selected=id;changed();renderInspector();
  }
  for(const [kind,name] of Object.entries(wfKinds)){
    if(kind==="agent"&&!allowed("generate"))continue;
    palette.append(localButton(wfIcons[kind]+" "+name,()=>addNode(kind),"wf-palette-btn wf-"+kind));
  }
  title.addEventListener("input",()=>{draft.title=title.value;changed();});
  const back=button("Voltar aos fluxos",async()=>{if(!dirty||confirm("Descartar alterações não salvas?"))await workflowBuilder();});
  show(el("div","section",heading("Editor de fluxos","Selecione etapas no canvas, configure as conexões e salve versões."),
    el("div","actions",back,versionBox),panel("Definição",field("Título do fluxo",title),el("div","actions",validate,save,copy,execute),status,validation),
    el("div","wf-editor",el("section","panel wf-graph-panel",el("h2","","Canvas"),palette,graph),el("section","panel",inspector)),history));
  updateToolbar();redraw();renderInspector();drawHistory();
}
