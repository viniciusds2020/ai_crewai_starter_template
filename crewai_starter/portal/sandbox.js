"use strict";
// Local scenario form; only the server decides test coverage and publication.
function sandboxScenario(steps,values){
  const path=values.path.split(",").map(x=>x.trim()).filter(Boolean);
  if(!path.length||new Set(path).size!==path.length||path.some(x=>!steps.some(s=>s.id===x)))throw new Error("Informe a sequência esperada de IDs, sem repetição.");
  const fixtures={},approvals={},agents={},expected_results={};
  for(const s of steps){
    if(s.kind==="automation"){
      fixtures[s.id]=values.fixtures[s.id];
      if(path.includes(s.id)){
        const counts=values.counts[s.id].map(x=>x===""?NaN:Number(x));
        if(counts.some(x=>!Number.isInteger(x)||x<0||x>3))throw new Error("Informe contagens esperadas de 0 a 3.");
        expected_results[s.id]={ready:counts[0],review:counts[1],blocked:counts[2]};
      }
    }else if(s.kind==="approval")approvals[s.id]=values.approvals[s.id];
    else if(s.kind==="agent")agents[s.id]=values.agents[s.id];
  }
  if(!/^[A-Za-z0-9_-]{1,64}$/.test(values.name))throw new Error("Use um nome de cenário sem espaços.");
  return {name:values.name,fixtures,approvals,agents,expected_path:path,expected_status:values.status,expected_results};
}

async function sandboxStudio(){
  const root=el("div","",heading("Sandbox de automações","Teste fluxos salvos com dados sintéticos, sem LLM, cobrança ou ações externas."));
  if(allowed("automation")){
    const list=await api("/v1/workflows"),reports=await api("/v1/sandbox/reports");
    root.append(panel("Fluxos para testar",listing(list.workflows,"workflow_id",r=>r.title,r=>sandboxEditor(r.workflow_id,r.latest_version))));
    root.append(panel("Meus relatórios",listing(reports.reports,"report_id",r=>r.state+" · v"+r.version+" · "+(r.passed?"Aprovado nos testes":"Falhou"),r=>sandboxReport(r.report_id,false))));
  }
  if(allowed("sandbox_review")){
    const queue=await api("/v1/sandbox/review/pending");
    root.append(panel("Publicação e revogação",listing(queue.reports,"report_id",r=>r.state+" · v"+r.version,r=>sandboxReport(r.report_id,true))));
  }
  view.replaceChildren(root);
}

async function sandboxEditor(id,version){
  const data=await api("/v1/workflows/detail",{workflow_id:id,version}),steps=data.draft.steps,cases=[];
  const saved=el("div",""),name=input("text","scenario_1",{maxLength:64}),path=input("text","",{placeholder:"intake,decision,done"}),status=select({completed:"Concluído",rejected:"Rejeitado",failed:"Falhou"});
  const cost=input("number","",{min:0,max:1000000,step:1}),controls={fixtures:{},approvals:{},agents:{},counts:{}};
  const form=el("div","",field("Nome do cenário (ID)",name),field("Caminho esperado (IDs separados por vírgula)",path),field("Estado final esperado",status));
  for(const s of steps){
    if(s.kind==="automation"){
      const options={ready:"Pronto",review:"Revisão",mixed:"Misto"};if(s.automation.batch.workflow==="lead_triage")options.blocked="Bloqueado";
      const fixture=select(options),counts=[input("number","",{min:0,max:3}),input("number","",{min:0,max:3}),input("number","",{min:0,max:3})];controls.fixtures[s.id]=fixture;controls.counts[s.id]=counts;
      form.append(panel(s.id,field("Fixture sintética",fixture),grid(...counts.map((x,i)=>field(["Esperado: pronto","Esperado: revisão","Esperado: bloqueado"][i],x)))));
    }else if(s.kind==="approval"){const x=select({approve:"Simular aprovação",reject:"Simular rejeição"});controls.approvals[s.id]=x;form.append(field(s.id,x));}
    else if(s.kind==="agent"){const x=select({approved:"Aprovado simulado",rejected:"Rejeitado simulado",failed:"Falha simulada"});controls.agents[s.id]=x;form.append(field(s.id,x));}
  }
  const values=o=>Object.fromEntries(Object.entries(o).map(([k,v])=>[k,v.value]));
  function add(){
    if(cases.length>=16)throw new Error("Limite de 16 cenários.");
    const scenario=sandboxScenario(steps,{name:name.value,path:path.value,status:status.value,fixtures:values(controls.fixtures),approvals:values(controls.approvals),agents:values(controls.agents),counts:Object.fromEntries(Object.entries(controls.counts).map(([k,v])=>[k,v.map(x=>x.value)]))});
    if(cases.some(x=>x.name===scenario.name))throw new Error("Nome duplicado.");
    cases.push(scenario);saved.replaceChildren(details(cases));name.value="scenario_"+(cases.length+1);
  }
  let event=null,last=null;
  async function runSuite(){
    if(!cases.length)throw new Error("Adicione pelo menos um cenário.");
    const cents=cost.value===""?null:Number(cost.value);
    if(cents!==null&&(!Number.isInteger(cents)||cents<0||cents>1000000))throw new Error("Custo inválido.");
    const payload={workflow_id:id,version,scenarios:cases,assumed_agent_job_brl_cents:cents},key=JSON.stringify(payload);
    if(last!==key){event=uuid();last=key;}
    const result=await api("/v1/sandbox/run",{...payload,event_id:event});await sandboxReport(result.report_id,false);
  }
  const versionSelect=select(Object.fromEntries(data.versions.map(v=>[v,"Versão "+v])));versionSelect.value=String(version);
  view.replaceChildren(heading(data.title,"Versão "+version+" · IDs e transições do fluxo"),panel("Versão",field("Versão do workflow",versionSelect),button("Abrir versão",()=>sandboxEditor(id,Number(versionSelect.value)))),panel("Mapa do fluxo",details(steps.map(s=>({id:s.id,kind:s.kind,next:s.next,if_true:s.if_true,if_false:s.if_false})))),panel("Cenário",form,button("Adicionar cenário",add)),panel("Suíte",saved,button("Limpar cenários",()=>{cases.length=0;saved.replaceChildren();}),field("Custo hipotético por job de agente (centavos BRL; opcional)",cost),button("Executar testes sintéticos",runSuite,"primary")));
}
async function sandboxReport(id,review){
  const prefix=review?"/v1/sandbox/review/":"/v1/sandbox/";
  const r=await api(prefix+"detail",{report_id:id});
  const buttons=[];
  if(!review&&r.state==="tested"&&r.passed)buttons.push(button("Solicitar revisão de publicação",async()=>{await api("/v1/sandbox/request-review",{report_id:id});await sandboxStudio();},"primary"));
  if(review&&r.state==="pending_review"){
    buttons.push(button("Publicar versão testada",async()=>{if(confirm("Publicar esta versão? Nenhuma execução será iniciada.")){await api(prefix+"decision",{report_id:id,digest:r.digest,decision:"publish"});await sandboxStudio();}},"primary"));
    buttons.push(button("Rejeitar relatório",async()=>{await api(prefix+"decision",{report_id:id,digest:r.digest,decision:"reject"});await sandboxStudio();}));
  }
  if(review&&r.state==="published")buttons.push(button("Revogar publicação",async()=>{if(confirm("Bloquear novas execuções desta versão?")){await api(prefix+"decision",{report_id:id,digest:r.digest,decision:"revoke"});await sandboxStudio();}}));
  view.replaceChildren(heading("Relatório de testes","Versão "+r.version+" · "+r.state),panel("Resultado",pill(r.passed?"approved":"failed"),details(r.report),...buttons),button("Voltar",sandboxStudio));
}
