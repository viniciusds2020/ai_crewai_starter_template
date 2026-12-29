"use strict";
// The browser is a client, never an authorization boundary. Keys live only in RAM.
const $ = id => document.getElementById(id);
const view = $("view"), nav = $("nav"), message = $("message");
let session = null, busy = false, current = "overview", ssoAvailable = false, workflowDirty = null;
const pages = [
  ["overview", "Visão geral", null, "◫"],
  ["command", "Central Jarvis", "saas_usage", "◉"],
  ["capabilities", "Catálogo de capacidades", null, "▦"],
  ["missions", "Equipe e missões", "automation", "◎"],
  ["jobs", "Fila de agentes", "generate", "≋"],
  ["automations", "Automações", "automation", "↯"],
  ["processes", "Processos e agendas", "automation", "▤"],
  ["studio", "Estúdio de serviços", "automation", "◈"],
  ["agents", "Estúdio de agentes", "generate", "◎"],
  ["knowledge", "Estúdio de conhecimento", "knowledge", "▤"],
  ["conversation", "Estúdio conversacional", "automation", "◇"],
  ["designer", "Designer de automações", "automation", "◇"],
  ["builder", "Editor de fluxos", "automation", "⌘"],
  ["marketplace", "Marketplace", "automation", "▧"],
  ["pilot", "Implantação piloto", "automation|sandbox_review", "✓"],
  ["intelligence", "Inteligência de processos", "automation|saas_usage|sandbox_review", "↗"],
  ["supervisor", "Supervisor multiagente", "generate|sandbox_review", "◎"],
  ["sandbox", "Sandbox de automações", "automation|sandbox_review", "✓"],
  ["integrationStudio", "Estúdio de integrações", "integration_request", "⇄"],
  ["integrations", "Integrações", "integration_request|integration_review", "⇄"],
  ["usage", "Plano e consumo", "saas_usage", "▥"],
  ["billing", "Cobrança", "saas_usage", "¤"],
  ["operations", "Indicadores operacionais", "saas_usage", "◴"],
  ["incidents", "Incidentes", "saas_usage", "⚑"],
  ["audit", "Auditoria", "audit", "◇"],
  ["members", "Usuários e acessos", "identity_admin", "⊞"],
];
const labels = {pending_approval:"Aguardando aprovação",pending_review:"Aguardando revisão",queued:"Na fila",
  running:"Em execução",review:"Em revisão",awaiting_review:"Em revisão",waiting_approval:"Aguardando aprovação",
  waiting_agent:"Aguardando agente",completed:"Concluído",approved:"Aprovado",rejected:"Rejeitado",
  cancelled:"Cancelado",failed:"Falhou",active:"Ativo",attention_required:"Requer atenção",
  in_progress:"Em andamento",review_required:"Revisão necessária",ready:"Pronto",blocked:"Bloqueado"};
const workflows = {document_intake:"Triagem de documentos",invoice_reconciliation:"Conciliação de valores",lead_triage:"Qualificação de leads"};
const templates = {knowledge_briefing:"Briefing de conhecimento",legal_research:"Pesquisa jurídica",technical_runbook:"Manual técnico",
  enterprise_analysis:"Análise empresarial",document_summary:"Resumo de documento",workforce_commercial:"Comercial",
  workforce_finance:"Financeiro",workforce_administration:"Administrativo",workforce_architecture:"Arquitetura",
  workforce_projects:"Projetos",workforce_marketing:"Marketing",workforce_quality:"Qualidade"};
const num = x => x == null ? "Não informado" : Number(x).toLocaleString("pt-BR");
const money = (x,currency) => x == null ? "Não informado" : Number(x).toLocaleString("pt-BR",{style:"currency",currency,maximumFractionDigits:6});
const allowed = cap => !!session && (!cap || cap.split("|").some(c => session.identity.capabilities.includes(c) && (c!=="identity_admin"||ssoAvailable)));
const pageEnabled = p => allowed(p[2]) && (!["command","capabilities"].includes(p[0]) || session?.commandCenter === true) && (p[0]!=="studio" || session?.serviceStudio===true) && (p[0]!=="agents" || session?.agentStudio===true) && (p[0]!=="knowledge" || session?.knowledgeStudio===true) && (p[0]!=="designer" || session?.workflowDesigner===true) && (p[0]!=="conversation" || session?.conversationStudio===true) && (p[0]!=="pilot" || session?.enterprisePilot===true) && (p[0]!=="intelligence" || session?.processIntelligence===true) && (p[0]!=="supervisor" || (session?.supervisor===true && (allowed("sandbox_review")||(allowed("generate")&&allowed("automation"))))) && (p[0]!=="sandbox" || session?.sandbox===true) && (p[0]!=="integrationStudio" || session?.integrationStudio===true);
const uuid = () => Array.from(crypto.getRandomValues(new Uint32Array(4)),x=>x.toString(16).padStart(8,"0")).join("");
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  for (const child of children.flat()) if (child !== null && child !== undefined)
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return node;
}
function notice(s) { return el("p","notice",s); }
function heading(title,description) { return el("div","heading",el("h1","",title),el("p","muted",description)); }
function panel(title,...children) { return el("section","panel",el("h2","",title),...children); }
function grid(...children) { return el("div","grid",...children); }
function details(value) { return el("pre","detail",JSON.stringify(value,null,2)); }
function pill(s) { return el("span","pill "+(["completed","approved","active","ready"].includes(s)?"good":(["failed","rejected","blocked","cancelled"].includes(s)?"bad":"warning")),labels[s]||s||"—"); }
function metric(label,value,hint) { return el("div","metric",el("span","muted",label),el("strong","",value),el("small","muted",hint)); }
function button(label,action,style="secondary") {
  const b=el("button",style,label); b.type="button"; b.addEventListener("click",()=>run(action)); return b;
}
function field(label,control) { return el("label","field",el("span","",label),control); }
function input(type="text",value="",attrs={}) { const i=el("input",""); i.type=type; i.value=value; Object.assign(i,attrs); return i; }
function select(options) { const s=el("select",""); for(const [value,label] of Object.entries(options)) { const o=el("option","",label);o.value=value;s.append(o); } return s; }
function textarea(max=500) { const t=el("textarea",""); t.required=true;t.maxLength=max;t.rows=3;return t; }
function check(label) { const i=input("checkbox"); return [el("label","inline",i,label),i]; }
function eventId() { return input("text",uuid(),{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"}); }
function form(fields,caption,action) {
  const f=el("form","fields",...fields); const b=el("button","primary",caption);b.type="submit";f.append(b);
  f.addEventListener("submit",e=>{e.preventDefault(); if(f.reportValidity()) run(action);});return f;
}
function listing(items,idKey,caption,open) {
  if(!items.length) return notice("Nenhum registro disponível neste espaço.");
  return el("div","rows",items.map(item=>el("div","task",
    el("div","",el("strong","",caption(item)),el("small","muted",item[idKey])),
    pill(item.status),button("Detalhes",()=>open(item),"link-btn"))));
}
function disconnect(reason="") {
  if(session) { session.controller.abort();session.key=""; }
  session=null;busy=false;workflowDirty=null;view.replaceChildren();nav.replaceChildren();message.textContent="";
  $("tenant-name").textContent="";$("principal-name").textContent="";$("principal-role").textContent="";
  $("workspace").hidden=true;$("login").hidden=false;$("access-key").value="";
  $("login-error").textContent=reason;$("connect").disabled=false;$("refresh").disabled=false;view.inert=false;
}
async function api(path,data,ctx=session) {
  if(!ctx || ctx!==session) throw new Error("Sessão encerrada.");
  const options={method:data===undefined?"GET":"POST",headers:{...(ctx.sso?{"X-Portal-Session":"1"}:{"X-API-Key":ctx.key}),"Accept":"application/json"},
    credentials:ctx.sso?"same-origin":"omit",cache:"no-store",redirect:"error",referrerPolicy:ctx.sso?"same-origin":"no-referrer",signal:ctx.controller.signal};
  if(data!==undefined){options.headers["Content-Type"]="application/json";options.body=JSON.stringify(data);}
  const r=await fetch(path,options);
  if(ctx!==session) throw new Error("Sessão encerrada.");
  if(r.status===401){disconnect("Acesso inválido, expirado ou revogado. Entre novamente.");throw new Error("Sessão encerrada.");}
  if(!r.ok) throw new Error(({403:"Sem permissão para esta operação.",404:"Registro ou recurso indisponível.",409:"Estado alterado ou limite atingido. Atualize e confira.",422:"Dados inválidos. Confira os campos.",429:"Limite de uso atingido.",503:"Recurso ou configuração indisponível."})[r.status]||"Não foi possível concluir a operação.");
  const value=await r.json();if(ctx!==session)throw new Error("Sessão encerrada.");return value;
}
async function run(action) {
  if(busy||!session)return;
  const ctx=session;busy=true;view.inert=true;view.setAttribute("aria-busy","true");$("refresh").disabled=true;message.textContent="";
  try{await action();}catch(e){if(session===ctx)message.textContent=e instanceof TypeError?"Falha de conexão. Confira o estado antes de reenviar.":e.message;}
  finally{if(session===ctx){busy=false;view.inert=false;view.removeAttribute("aria-busy");$("refresh").disabled=false;}}
}
async function optional(path) { const ctx=session;try{return await api(path);}catch(e){if(session!==ctx)throw e;return null;} }
function show(content) { view.replaceChildren(content); }
function detail(title,value,back,...buttons) {
  show(el("div","section",heading(title,"Confira os dados atuais antes de tomar uma decisão."),button("Voltar à lista",()=>render(back)),
    panel("Detalhes",details(value),el("div","actions",buttons))));
}
async function render(id) {
  const page=pages.find(p=>p[0]===id); if(!page||!pageEnabled(page))return;
  if(workflowDirty?.()&&!confirm("Descartar alterações não salvas do fluxo?"))return;
  workflowDirty=null;
  current=id;$("breadcrumb").textContent=page[1];for(const n of nav.children) n.setAttribute("aria-current",n.dataset.page===id?"page":"false");
  show(notice("Carregando…")); await views[id]();
}
const views={
  async knowledge(){await knowledgeStudio();},
  async agents(){await agentStudio();},
  async studio(){await serviceStudio();},
  async conversation(){await conversationStudio();},
  async designer(){await workflowDesigner();},
  async builder(){await workflowBuilder();},
  async marketplace(){await marketplaceView();},
  async overview(){
    const identity=session.identity;
    const tasks=await Promise.all([
      allowed("automation")?optional("/v1/workforce/missions"):null,
      allowed("generate")?optional("/v1/jobs"):null,
      allowed("automation")?optional("/v1/processes"):null,
      allowed("saas_usage")?optional("/v1/saas/usage"):null]);
    if(!session)return;
    show(el("div","section",heading("Visão geral","Acompanhe a operação do seu espaço."),
      el("div","hero",el("div","",el("span","pill good","Ambiente autenticado"),el("h2","","Olá, "+identity.principal),
        el("p","","Gerencie suas atividades com Jarvis e os especialistas CrewAI.")),el("div","hero-art",el("span","","J"))),
      el("div","grid metrics",
        allowed("automation")?metric("Missões",tasks[0]?num(tasks[0].missions.length):"—","Registros acessíveis"):null,
        allowed("generate")?metric("Jobs",tasks[1]?num(tasks[1].jobs.length):"—","Registros acessíveis"):null,
        allowed("automation")?metric("Processos",tasks[2]?num(tasks[2].length):"—","Registros acessíveis"):null,
        allowed("saas_usage")?metric("Registros hoje",tasks[3]?num(tasks[3].automation_records_today):"—","Consumo da empresa"):null),
      panel("Acesso rápido",el("div","grid",pages.slice(1).filter(pageEnabled).map(p=>button(p[1],()=>render(p[0])))))));
  },
  async missions(){
    const [catalog,list]=await Promise.all([api("/v1/workforce/catalog"),api("/v1/workforce/missions")]);
    const title=input("text","",{required:true,maxLength:120}),event=eventId(), taskList=el("div","fields"); const tasks=[];
    const types=Object.fromEntries(catalog.specialists.flatMap(s=>s.advisory_types.map(t=>[t,templates[t]||s.name])));
    function addTask(){
      if(tasks.length>=6)return;
      const kind=select(allowed("generate")?{advisory:"Trabalho especializado",automation:"Automação determinística"}:{automation:"Automação determinística"});
      const type=select(types),topic=textarea(), auto=automationFields(), contents=el("div","fields");
      const row=el("div","panel",field("Tipo de tarefa",kind),contents);
      function update(){contents.replaceChildren(...(kind.value==="advisory"?[field("Especialidade",type),field("Assunto",topic)]:[auto.node]));}
      const task={row,read:()=>kind.value==="advisory"?{kind:"advisory",work_type:type.value,topic:topic.value}:{kind:"automation",automation:auto.read()}};
      const remove=el("button","link-btn","Remover tarefa");remove.type="button";remove.addEventListener("click",()=>{if(tasks.length>1){tasks.splice(tasks.indexOf(task),1);row.remove();}});
      row.append(remove);kind.addEventListener("change",update);update();tasks.push(task);taskList.append(row);
    }
    addTask();const add=el("button","secondary","Adicionar tarefa");add.type="button";add.addEventListener("click",addTask);
    show(el("div","section",heading("Equipe e missões","Organize tarefas para Jarvis coordenar; nenhuma missão é executada antes da aprovação."),
      panel("Especialistas",el("div","specialists",catalog.specialists.map(s=>el("div","person",el("span","avatar small",s.name.slice(0,2).toUpperCase()),el("div","",el("strong","",s.name),el("small","muted",s.objective)))))),
      grid(panel("Nova missão",form([field("Título",title),field("ID do evento (reutilize em caso de falha)",event),taskList,add],"Solicitar missão",async()=>{
        const result=await api("/v1/workforce/missions",{event_id:event.value,title:title.value,tasks:tasks.map((t,i)=>({id:"task-"+(i+1),...t.read()}))});await missionDetail(result.mission_id);
      })),panel("Missões",listing(list.missions,"mission_id",m=>m.title,m=>missionDetail(m.mission_id))))));
  },
  async jobs(){
    const list=await api("/v1/jobs"), type=select(templates), topic=textarea();
    show(el("div","section",heading("Fila de agentes","Solicite trabalhos CrewAI e revise os resultados antes de aprová-los."),
      grid(panel("Novo trabalho",form([field("Modelo de trabalho",type),field("Assunto",topic)],"Enfileirar trabalho",async()=>{
        if(!confirm("Enfileirar este trabalho? A execução pode consumir créditos do modelo."))return;
        const j=await api("/v1/jobs",{template:type.value,topic:topic.value});await jobDetail(j.job_id);
      })),panel("Trabalhos",listing(list.jobs,"job_id",j=>j.template==="workflow_design"?"Planejamento de fluxo":templates[j.template]||j.template,j=>jobDetail(j.job_id))))));
  },
  async automations(){
    const a=automationFields(),result=el("div","panel",el("h2","","Resultado"),notice("Execute uma automação para ver o resultado."));
    show(el("div","section",heading("Automações","Execute regras determinísticas sem chamadas ao LLM. Cada formulário processa um registro."),
      grid(panel("Executar regra",form([a.node],"Executar automação",async()=>{
        const r=await api("/v1/automations/run",a.read());result.replaceChildren(el("h2","","Resultado"),pill(r.status),
          el("div","grid metrics",metric("Prontos",num(r.ready)),metric("Revisar",num(r.review)),metric("Bloqueados",num(r.blocked))),details(r));
      })),result)));
  },
  async processes(){
    const [processes,schedules,runs]=await Promise.all([api("/v1/processes"),api("/v1/triggers/schedules"),api("/v1/triggers/runs")]);
    const p=automationFields(),s=automationFields(),event=eventId(),time=input("datetime-local","",{required:true});
    show(el("div","section",heading("Processos e agendas","Crie fluxos de automação com aprovação e agende uma execução."),
      grid(panel("Novo processo",form([field("ID do evento",event),p.node,notice("Fluxo: automação → aprovação humana → conclusão.")],"Criar processo",async()=>{
        let r=await api("/v1/processes",{event_id:event.value,steps:[{kind:"automation",id:"intake",automation:p.read(),next:"review"},{kind:"approval",id:"review",next:"end"},{kind:"end",id:"end"}]});await processDetail(r.process_id);
      })),panel("Nova agenda",form([field("Data e hora local",time),s.node],"Agendar execução única",async()=>{
        if(!confirm("Agendar esta execução única?"))return;
        const r=await api("/v1/triggers/schedules",{automation:s.read(),first_run_at:new Date(time.value).toISOString(),max_runs:1});await scheduleDetail(r.schedule_id);
      }))),panel("Processos",listing(processes,"process_id",p=>p.current_step,p=>processDetail(p.process_id))),
      panel("Agendas",listing(schedules,"schedule_id",s=>s.next_run_at||"Agenda",s=>scheduleDetail(s.schedule_id))),
      panel("Execuções",listing(runs,"run_id",r=>r.source,async r=>detail("Execução",await api("/v1/triggers/runs/status",{run_id:r.run_id}),"processes")))));
  },
  async intelligence(){await intelligenceStudio();},
  async pilot(){await enterprisePilotStudio();},
  async supervisor(){await supervisorStudio();},
  async sandbox(){await sandboxStudio();},
  async integrationStudio(){await integrationStudio();},
  async integrations(){
    const root=el("div","section",heading("Integrações","Solicite operações em destinos permitidos; um revisor distinto deve autorizar a execução."));
    if(allowed("integration_request")){
      const [c,l]=await Promise.all([optional("/v1/integrations/catalog"),optional("/v1/integrations/requests")]);
      if(!c||!l)root.append(notice("Integrações indisponíveis neste ambiente."));
      else{
        const dest=select(Object.fromEntries(c.destinations.map(d=>[d.alias,d.alias+" · "+d.kind]))),event=eventId(),fields=el("div","fields");
        let payload, target;
        function change(){target=c.destinations.find(d=>d.alias===dest.value);fields.replaceChildren();if(!target)return;
          const subject=input("text","",{required:true,maxLength:120}),body=textarea(2000),due=input("datetime-local","",{required:true}),state=select({draft:"Rascunho",sent:"Enviado",sale:"Venda",cancel:"Cancelado"});
          fields.append(details(target));
          if(target.kind==="odoo_order_count"){fields.append(field("Estado",state));payload=()=>({kind:target.kind,state:state.value});}
          else{if(!["teams_message","slack_webhook"].includes(target.kind))fields.append(field("Assunto",subject));fields.append(field("Mensagem",body));if(target.kind==="hubspot_task")fields.append(field("Prazo local",due));
            payload=()=>({kind:target.kind,body:body.value,...(["teams_message","slack_webhook"].includes(target.kind)?{}:{subject:subject.value}),...(target.kind==="hubspot_task"?{due_at:new Date(due.value).toISOString()}:{})});}
        }
        dest.addEventListener("change",change);change();
        root.append(grid(panel("Nova solicitação",c.destinations.length?form([field("Destino autorizado",dest),field("ID do evento",event),fields],"Enviar para revisão",async()=>{
          const r=await api("/v1/integrations/requests",{event_id:event.value,destination:dest.value,payload:payload()});detail("Solicitação enviada",r,"integrations");
        }):notice("Nenhum destino autorizado.")),panel("Minhas solicitações",listing(l.requests,"request_id",r=>r.destination,async r=>detail("Solicitação",await api("/v1/integrations/requests/status",{request_id:r.request_id}),"integrations")))));
      }
    }
    if(allowed("integration_review")){
      const list=await optional("/v1/integrations/review/pending");root.append(panel("Revisão independente",list?listing(list.requests,"request_id",r=>r.destination,r=>integrationReview(r.request_id)):notice("Revisão indisponível.")));
    }
    show(root);
  },
  async usage(){
    const r=await api("/v1/saas/usage"),p=r.plan,ops=await optional("/v1/llmops/usage");
    show(el("div","section",heading("Plano e consumo","Contadores do tenant. Os períodos de medição usam UTC."),
      panel("Plano "+p.code,el("div","grid metrics",metric("Mensalidade",money(p.monthly_fee_brl_cents==null?null:p.monthly_fee_brl_cents/100,"BRL"),"Valor configurado, não uma fatura"),
      metric("Jobs iniciados",num(r.jobs_started_today)+" / "+num(p.jobs_per_day),"Hoje"),metric("Registros",num(r.automation_records_today)+" / "+num(p.automation_records_per_day),"Hoje"),
      metric("Jobs ativos",num(r.active_jobs)+" / "+num(p.max_active_jobs)),metric("Processos ativos",num(r.active_processes)+" / "+num(p.max_active_processes)),metric("Agendas ativas",num(r.active_schedules)+" / "+num(p.max_active_schedules)))),
      panel("Consumo mensal · "+r.month_utc,el("div","grid metrics",metric("Tokens observados",num(r.observed_tokens_this_month)),metric("Custo conhecido",money(r.estimated_known_cost_usd,"USD"),"Estimativa parcial"),
      metric("Jobs sem tokens completos",num(r.jobs_with_unknown_tokens))),notice("O custo conhecido pode ser parcial. Ausência de estimativa não significa custo zero.")),
      panel("Orçamento diário LLMOps",ops?el("div","grid metrics",metric("Limite diário",money(ops.tenant_daily_budget_micro_usd/1e6,"USD")),metric("Custo observado",money(ops.known_micro_usd/1e6,"USD")),metric("Saldo conhecido",money(ops.tenant_known_remaining_micro_usd==null?null:ops.tenant_known_remaining_micro_usd/1e6,"USD"),ops.estimate_complete?"Estimativa observada":"Estimativa incompleta")):notice("Perfil de custo LLMOps não disponível.")),
      panel("Governança de consumo",details(r))));
  },
  async capabilities(){
    const root=el("div","section",heading("Catálogo de capacidades","Ferramentas e especialistas disponíveis para seu perfil. A execução continua sujeita a autorizações, cotas e aprovações."));
    const data=await optional("/v1/command-center/catalog");
    if(!data){root.append(notice("Catálogo não habilitado ou indisponível."));show(root);return;}
    const names={knowledge:"Conhecimento",graph:"GraphRAG",structured_data:"Dados estruturados",agents:"Agentes CrewAI",missions:"Missões Jarvis",automation:"Automações",processes:"Processos",workflows:"Editor de fluxos",marketplace:"Marketplace",integration_requests:"Solicitações de integração",integration_review:"Revisão de integrações",usage:"Consumo",billing:"Cobrança",operations:"Indicadores",incidents:"Incidentes",audit:"Auditoria",identity:"Usuários e acessos"};
    root.append(panel("Capacidades do perfil",el("div","rows",data.capabilities.map(c=>{
      const page=pages.find(p=>p[0]===c.portal_page);
      return el("div","task",el("strong","",names[c.code]||c.code),el("span","pill "+(c.configured?"good":"warning"),c.configured?"Configurado":"Indisponível"),c.configured&&page&&allowed(page[2])?button("Abrir",()=>render(page[0]),"link-btn"):null);
    }))));
    const roles={commercial:"Comercial",finance:"Financeiro",administration:"Administrativo",architecture:"Arquitetura",projects:"Projetos",marketing:"Marketing",quality:"Qualidade"};
    if(data.specialists.length)root.append(panel("Especialistas Jarvis",grid(...data.specialists.map(i=>el("div","metric",el("strong","",roles[i.role]||i.name),el("small","muted",i.advisory_types.length?"Advisoria com revisão humana":""),el("small","muted",i.automation_types.map(t=>workflows[t]||t).join(" · ")))))));
    show(root);
  },
  async command(){
    const root=el("div","section",heading("Central Jarvis","Resumo executivo do seu tenant. Contagens de registros retidos e valores comerciais parciais, sem novas ações automáticas."));
    const period=select({"1":"Hoje","7":"Últimos 7 dias","30":"Últimos 30 dias"});period.value="7";
    const body=el("div","section");
    const stage={evaluation:"Avaliação",pilot:"Piloto",service:"Em serviço",paused:"Pausado"};
    const source={available:"Disponível",partial:"Parcial",unavailable:"Indisponível",disabled:"Desativado",invalid:"Inválido",inactive:"Inativo",no_cycle:"Sem ciclo",open:"Aberto",closed:"Fechado"};
    const checks={contract_reviewed:"Contrato revisado",data_access_reviewed:"Acesso aos dados revisado",acceptance_tests_passed:"Testes de aceitação",rollback_exercised:"Plano de reversão exercitado",support_owner_assigned:"Responsável de suporte definido"};
    const suggestions={verify_state:["Verificar fonte de dados",""],inspect_incidents:["Investigar incidentes","incidents"],verify_incident_source:["Verificar fonte de incidentes",""],inspect_slo:["Investigar objetivos fora da meta","operations"],collect_slo_evidence:["Coletar evidências adicionais de SLO","operations"],verify_slo_source:["Verificar fonte de SLO",""],review_agent_outputs:["Revisar entregas de agentes","jobs"],review_process_approvals:["Verificar aprovações de processos","processes"],review_missions:["Verificar missões pendentes","missions"],verify_billing_cycle:["Verificar ciclo comercial","billing"],review_pilot_checklist:["Revisar checklist com o operador",""]};
    const total=(obj,keys)=>obj?keys.reduce((sum,key)=>sum+(obj[key]||0),0):null;
    const pct=n=>n==null?"Sem dados":(n/100).toLocaleString("pt-BR",{maximumFractionDigits:2})+"%";
    async function refreshCommand(){
      const r=await api("/v1/command-center/dashboard",{days:Number(period.value)});
      const w=r.work,c=r.commercial,s=r.slo,p=r.pilot;
      const recommendations=r.recommendations.map(i=>{
        const [title,target]=suggestions[i.code]||[i.code,""];
        const page=pages.find(p=>p[0]===target);
        return el("div","task",el("div","",el("strong","",title),el("small","muted",i.count==null?"":num(i.count)+" ocorrências")),el("span","pill "+(i.priority==="high"?"bad":"warning"),i.priority==="high"?"Alta":"Moderada"),page&&allowed(page[2])?button("Abrir",()=>render(page[0]),"link-btn"):null);
      });
      body.replaceChildren(
        panel("Conta e ciclo comercial",grid(metric("Plano",r.plan_code,stage[r.stage]),metric("Demonstrativo",money(c.statement_total_brl_cents==null?null:c.statement_total_brl_cents/100,"BRL"),source[c.status]),metric("Checklist do piloto",p.checklist_complete?"Completo":"Pendente","Atestações do operador")),notice("Demonstrativo não representa receita recebida. Checklist não certifica prontidão em produção.")),
        panel("Trabalho retido",grid(metric("Jobs em fila / execução",num(total(w.jobs,["queued","running"]))),metric("Jobs aprovados",num(total(w.jobs,["approved"]))),metric("Processos concluídos",num(total(w.processes,["completed"]))),metric("Missões aguardando aprovação",num(total(w.missions,["pending_approval"]))),metric("Registros reservados no mês",num(w.automation?.reserved_records_month)),metric("Incidentes ativos",num(total(w.incidents,["open","acknowledged"])))),notice("Fonte de jobs: "+source[w.status]+" · Gatilhos: "+source[r.triggers.status]+". Registros reservados não equivalem a sucesso ou horas economizadas.")),
        panel("Indicadores de serviço",grid(metric("Sucesso HTTP",pct(s.api_success_bps),source[s.status]),metric("Sucesso técnico dos agentes",pct(s.job_execution_success_bps),source[s.status]))),
        panel("Recomendações do Jarvis",recommendations.length?recommendations:notice("Nenhuma recomendação com base nas fontes disponíveis. Não é garantia de ausência de falhas.")),
        panel("Checklist do piloto",Object.entries(p.attestations).map(([k,v])=>el("div","task",el("strong","",checks[k]||k),el("span","pill "+(v?"good":"warning"),v?"Atestado":"Pendente"))),p.missing_features.length?notice("Recursos requeridos não configurados: "+p.missing_features.join(", ")):null),
        notice("Horário de referência: "+r.as_of_utc+" · Janela selecionada aplica-se aos SLOs; demonstrativo e reservas são mensais."));
    }
    period.addEventListener("change",()=>run(refreshCommand));
    root.append(panel("Janela dos SLOs",field("Período UTC",period)),body);show(root);await refreshCommand();
  },
  async incidents(){
    const root=el("div","section",heading("Incidentes","Acompanhe desvios operacionais do seu tenant e confirme a ciência das ocorrências."));
    const signals={api_success_bps:"Sucesso HTTP",api_p95_ms:"Latência HTTP P95",job_success_bps:"Execução de agentes",job_queue_p95_ms:"Fila de agentes"};
    const severity={critical:"Crítico",high:"Alto",medium:"Moderado"};
    const states={open:"Aberto",acknowledged:"Reconhecido",resolved:"Resolvido"};
    const runbooks={api_success_bps:"Verifique respostas 5xx, logs do serviço e dependências.",api_p95_ms:"Verifique latência, filas e tempos de resposta do provedor.",job_success_bps:"Revise falhas e configuração do provedor; não reexecute sem validação.",job_queue_p95_ms:"Verifique os heartbeats dos workers, capacidade e fila."};
    const slotDate=slot=>slot==null?"—":new Date(slot*300000).toLocaleString("pt-BR",{timeZone:"UTC"})+" UTC";
    const data=await optional("/v1/incidents");
    if(!data){root.append(notice("Gestão de incidentes não habilitada ou indisponível."));show(root);return;}
    const count=s=>data.incidents.filter(i=>i.state===s).length;
    root.append(panel("Ocorrências recentes",grid(metric("Abertas",num(count("open"))),metric("Reconhecidas",num(count("acknowledged"))),metric("Resolvidas",num(count("resolved"))))));
    if(!data.incidents.length)root.append(notice("Nenhum incidente registrado. Isso não garante disponibilidade externa."));
    for(const i of data.incidents){
      const confirm=allowed("incident_manage")&&i.state==="open"?button("Confirmar ciência",async()=>{
        await api("/v1/incidents/acknowledge",{incident_id:i.incident_id});await render("incidents");
      }):null;
      root.append(panel(signals[i.signal]||i.signal,
        el("div","task",el("div","",el("strong","",severity[i.severity]),el("small","muted",i.incident_id)),el("span","pill "+(i.state==="resolved"?"good":i.state==="open"?"bad":"warning"),states[i.state]),confirm),
        el("p","muted","Abertura: "+slotDate(i.opened_slot)+" · Recuperação: "+slotDate(i.resolved_slot)),
        notice(runbooks[i.signal]||i.runbook)));
    }
    root.append(notice("Reconhecer não encerra a ocorrência. O encerramento depende de novas avaliações na meta; sem reexecução automática."));
    show(root);
  },
  async operations(){
    const root=el("div","section",heading("Indicadores operacionais","Desempenho do seu tenant. Metas indicativas, não SLA contratual. Períodos UTC."));
    const period=select({"1":"Hoje","7":"Últimos 7 dias","30":"Últimos 30 dias"});period.value="7";
    const body=el("div","section");
    const pct=n=>n==null?"Sem dados":(n/100).toLocaleString("pt-BR",{maximumFractionDigits:2})+"%";
    const ms=n=>n==null?"Sem dados":num(n)+" ms";
    const outcome={pass:"Na meta",fail:"Fora da meta",no_data:"Amostra insuficiente"};
    const names={api_success_bps:"Sucesso HTTP observado",api_p95_ms:"P95 HTTP (limite superior)",job_success_bps:"Execução de agentes",job_queue_p95_ms:"P95 fila de agentes"};
    const tally=(states)=>Object.entries(states).filter(([k,v])=>v>0).map(([k,v])=>(labels[k]||k)+": "+num(v)).join(" · ")||"Sem registros";
    async function loadReport(){
      const r=await api("/v1/operations/report",{days:Number(period.value)});
      const a=r.api,j=r.jobs;
      const table=el("table","",el("thead","",el("tr","",["Indicador","Observado","Meta","Amostras","Situação"].map(t=>el("th","",t)))),
        el("tbody","",Object.entries(r.objectives).map(([k,o])=>{
          const fmt=k.endsWith("_bps")?pct:ms;
          return el("tr","",el("td","",names[k]),el("td","",k==="api_p95_ms"&&a.p95_overflow?"> 60.000 ms":fmt(o.value)),el("td","",fmt(o.target)),el("td","",num(o.samples)+" / "+num(o.minimum_samples)),el("td","",outcome[o.status]));
        })));
      body.replaceChildren(
        panel("Objetivos de serviço",el("div","rows",table),notice("Sucesso HTTP exclui 4xx; o P95 inclui respostas 2xx/3xx e é estimado por faixas. Não mede uptime externo.")),
        panel("Requisições observadas",grid(metric("2xx / 3xx",num(a.successful)),metric("4xx",num(a.client_errors)),metric("5xx",num(a.server_errors)))),
        panel("Agentes",grid(metric("Sucesso técnico",pct(j.execution_success_bps)),metric("P95 execução",ms(j.execution_p95_ms),num(j.execution_samples)+" amostras")),notice(tally(j.states))),
        panel("Processos e automações",grid(metric("P95 ponta a ponta",ms(r.processes.end_to_end_p95_ms),"Inclui espera e aprovação"),metric("Tentativas de automação",num(r.automation.attempts)),metric("Registros reservados",num(r.automation.records))),notice("Processos: "+tally(r.processes.states)),notice("Gatilhos: "+tally(r.triggers.states))),
        notice("Janela desde "+r.start_utc+" · Jobs, processos e gatilhos são coortes de registros retidos. Ausência de observação não significa ausência de falha."));
    }
    period.addEventListener("change",()=>run(loadReport));
    root.append(panel("Período",field("Janela UTC",period)),body);show(root);
    await loadReport();
  },
  async billing(){
    const data=await optional("/v1/billing/periods");
    if(!data){show(el("div","section",heading("Cobrança","Demonstrativos comerciais do seu espaço."),notice("Cobrança não habilitada ou indisponível.")));return;}
    const root=el("div","section",heading("Cobrança","Mensalidade, franquias e excedentes dos ciclos comerciais em UTC."));
    if(!data.periods.length){root.append(notice("Nenhum ciclo comercial disponível."));show(root);return;}
    const period=select(Object.fromEntries(data.periods.map(p=>[p.period,p.period+" · "+(p.status==="closed"?"Fechado":"Aberto")])));
    if(data.periods.some(p=>p.period===data.current_period))period.value=data.current_period;
    const body=el("div","section");
    async function loadStatement(){
      const r=await api("/v1/billing/statement",{period:period.value});
      const units={agent_jobs:"Trabalhos de agentes iniciados",automation_records:"Registros de automação",process_runs:"Processos aceitos"};
      const table=el("table","",el("thead","",el("tr","",["Unidade","Consumo","Franquia","Excedente","Valor"].map(t=>el("th","",t)))),
        el("tbody","",r.lines.map(l=>el("tr","",el("td","",units[l.unit]),el("td","",num(l.used)),el("td","",num(l.included)),el("td","",num(l.overage)+" × "+money(l.overage_brl_cents/100,"BRL")),el("td","",money(l.amount_brl_cents/100,"BRL"))))));
      body.replaceChildren(panel("Demonstrativo · "+r.period,el("div","grid metrics",metric("Mensalidade",money(r.monthly_fee_brl_cents/100,"BRL")),metric("Excedentes",money((r.total_brl_cents-r.monthly_fee_brl_cents)/100,"BRL")),metric(r.status==="closed"?"Total fechado":"Total parcial",money(r.total_brl_cents/100,"BRL"))),
        el("div","rows",table),notice(r.status==="closed"?"Ciclo fechado. Nenhum pagamento foi processado.":"Valor parcial, sujeito ao consumo até o fechamento."),
        notice("Demonstrativo comercial, não é nota fiscal ou confirmação de pagamento.")));
    }
    period.addEventListener("change",()=>run(loadStatement));
    root.append(panel("Ciclo comercial",field("Período",period)),body);show(root);await loadStatement();
  },
  async members(){
    const data=await api("/v1/identity/members");
    show(el("div","section",heading("Usuários e acessos","Consulte os acessos da sua empresa e encerre sessões SSO. O cadastro e as permissões são definidos pelo operador."),
      panel("Membros",data.members.map(m=>el("div","task",el("div","",el("strong","",m.principal),
        el("small","muted",m.roles.join(", ")),el("small","muted",m.sso_enrolled?"SSO cadastrado":"Chave de acesso")),
        el("span","pill",num(m.active_sessions)+" sessões"),
        m.active_sessions?button("Revogar sessões",async()=>{if(confirm("Encerrar todas as sessões SSO deste usuário?")){
          await api("/v1/identity/revoke",{principal:m.principal});
          if(session.sso&&session.identity.principal===m.principal){disconnect("Sua sessão foi revogada.");return;}
          await render("members");
        }},"danger"):null)))));
  },
  async audit(){show(el("div","section",heading("Auditoria","Resumo permitido pela política de governança."),panel("Eventos",details(await api("/v1/governance/audit")))));},
};
function automationFields(ruleOptions=workflows){
  const flow=select(ruleOptions),id=input("text","",{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"}),dynamic=el("div","fields");
  let record,extra=()=>({});
  function update(){
    dynamic.replaceChildren();extra=()=>({});
    if(flow.value==="document_intake"){
      const cat=select({legal:"Jurídico",technical:"Técnico",invoice:"Nota/fatura",other:"Outro",unknown:"Desconhecido"}),[c,i]=check("Metadados completos");
      dynamic.append(field("Categoria",cat),c);record=()=>({category:cat.value,metadata_complete:i.checked});
    }else if(flow.value==="invoice_reconciliation"){
      const amount=()=>input("number","0",{required:true,min:0,max:1000000000000,step:1}),expected=amount(),received=amount(),tol=amount();
      dynamic.append(field("Valor esperado (centavos)",expected),field("Valor recebido (centavos)",received),field("Tolerância (centavos)",tol));
      record=()=>({expected_cents:Number(expected.value),received_cents:Number(received.value)});extra=()=>({tolerance_cents:Number(tol.value)});
    }else{
      const [c,consent]=check("Consentimento de contato"),[q,qualified]=check("Lead qualificado");dynamic.append(c,q);
      record=()=>({consent_to_contact:consent.checked,qualified:qualified.checked});
    }
  }
  flow.addEventListener("change",update);update();
  return {node:el("div","fields",field("Regra",flow),field("Identificador do registro",id),dynamic),
    read:()=>({batch:{workflow:flow.value,records:[{record_id:id.value,...record()}],...extra()}})};
}
async function missionDetail(mission_id){
  const r=await api("/v1/workforce/missions/status",{mission_id});const actions=[];
  if(r.status==="pending_approval")for(const [decision,label] of [["approve","Aprovar missão"],["reject","Rejeitar missão"]])
    actions.push(button(label,async()=>{if(confirm(label+"? A aprovação poderá enfileirar trabalhos com custo de modelo.")){await api("/v1/workforce/missions/decision",{mission_id,decision});await missionDetail(mission_id);}},decision==="approve"?"primary":"danger"));
  detail(r.title,r,"missions",...actions);
}
async function jobDetail(job_id){
  const r=await api("/v1/jobs/status",{job_id});const actions=[];
  let content={...r};
  if(["review","approved"].includes(r.status))content.output=await api(r.status==="review"?"/v1/jobs/preview":"/v1/jobs/result",{job_id});
  if(r.status==="review")for(const [decision,label] of [["approve","Aprovar resultado"],["reject","Rejeitar resultado"]])
    actions.push(button(label,async()=>{if(confirm(label+"?")){await api("/v1/jobs/decision",{job_id,decision});await jobDetail(job_id);}},decision==="approve"?"primary":"danger"));
  if(r.status==="queued")actions.push(button("Cancelar trabalho",async()=>{if(confirm("Cancelar trabalho?")){await api("/v1/jobs/cancel",{job_id});await jobDetail(job_id);}},"danger"));
  detail(r.template==="workflow_design"?"Planejamento de fluxo":templates[r.template]||"Trabalho",content,"jobs",...actions);
}
async function processDetail(process_id){
  const r=await api("/v1/processes/status",{process_id}),actions=[];
  if(r.status==="waiting_approval")for(const [decision,label] of [["approve","Aprovar etapa"],["reject","Rejeitar etapa"]])
    actions.push(button(label,async()=>{if(confirm(label+"?")){await api("/v1/processes/decision",{process_id,step_id:r.current_step,decision});await processDetail(process_id);}},decision==="approve"?"primary":"danger"));
  if(["queued","waiting_approval"].includes(r.status))actions.push(button("Cancelar processo",async()=>{if(confirm("Cancelar processo?")){await api("/v1/processes/cancel",{process_id});await processDetail(process_id);}},"danger"));
  detail("Processo",r,"processes",...actions);
}
async function scheduleDetail(schedule_id){
  const r=await api("/v1/triggers/schedules/status",{schedule_id});
  detail("Agenda",r,"processes",r.status==="active"?button("Cancelar agenda",async()=>{if(confirm("Cancelar agenda?")){await api("/v1/triggers/schedules/cancel",{schedule_id});await scheduleDetail(schedule_id);}},"danger"):null);
}
async function integrationReview(request_id){
  const r=await api("/v1/integrations/review/preview",{request_id});
  detail("Revisar proposta e destino",r,"integrations",...["approve","reject"].map(decision=>button(decision==="approve"?"Autorizar operação externa":"Rejeitar proposta",async()=>{
    if(confirm(decision==="approve"?"Autorizar exatamente a proposta e o destino exibidos? A operação poderá afetar um serviço externo.":"Rejeitar esta proposta?")){
      const result=await api("/v1/integrations/review/decision",{request_id,decision,review_digest:r.review_digest});detail("Decisão registrada",result,"integrations");
    }
  },decision==="approve"?"primary":"danger")));
}
async function enter(ctx){
  session=ctx;$("access-key").value="";$("connect").disabled=true;$("sso-start").disabled=true;$("login-error").textContent="";
  try{
    const response=await api("/v1/portal/session",undefined,ctx);if(session!==ctx)return;
    ctx.identity=response.identity;ctx.commandCenter=response.command_center===true;ctx.serviceStudio=response.service_studio===true;ctx.agentStudio=response.agent_studio===true;ctx.knowledgeStudio=response.knowledge_studio===true;ctx.workflowDesigner=response.workflow_designer===true;ctx.conversationStudio=response.conversation_studio===true;ctx.integrationStudio=response.integration_studio===true;ctx.sandbox=response.sandbox===true;ctx.supervisor=response.supervisor===true;ctx.processIntelligence=response.process_intelligence===true;ctx.enterprisePilot=response.enterprise_pilot===true;
    $("tenant-name").textContent=ctx.identity.tenant;$("tenant-initial").textContent=ctx.identity.tenant.slice(0,2).toUpperCase();
    $("principal-name").textContent=ctx.identity.principal;$("principal-initial").textContent=ctx.identity.principal.slice(0,1).toUpperCase();$("principal-role").textContent=ctx.identity.roles.join(", ");
    nav.replaceChildren(...pages.filter(pageEnabled).map(p=>{const b=button("",()=>render(p[0]),"nav-btn");b.dataset.page=p[0];b.append(el("span","nav-icon",p[3]),el("span","",p[1]));return b;}));
    $("login").hidden=true;$("workspace").hidden=false;await run(()=>render("overview"));
  }catch(e){if(session===ctx)disconnect(e instanceof TypeError?"Falha de conexão.":e.message);}
  finally{$("sso-start").disabled=false;}
}
$("login-form").addEventListener("submit",async e=>{
  e.preventDefault();if(session||!$("login-form").reportValidity())return;
  await enter({key:$("access-key").value,controller:new AbortController(),identity:null,sso:false});
});
$("sso-start").addEventListener("click",async()=>{
  if(session||!ssoAvailable)return;
  $("connect").disabled=true;$("sso-start").disabled=true;$("login-error").textContent="";
  try{
    const r=await fetch("/v1/identity/start",{method:"POST",headers:{"X-Portal-Session":"1"},credentials:"same-origin",cache:"no-store",redirect:"error",referrerPolicy:"same-origin"});
    if(!r.ok)throw Error("Não foi possível iniciar o SSO.");
    const {authorization_url}=await r.json();
    const url=new URL(authorization_url);if(url.protocol!=="https:")throw Error("Destino SSO inválido.");
    window.location.assign(url.href);
  }catch(e){$("login-error").textContent=e.message;$("connect").disabled=false;$("sso-start").disabled=false;}
});
$("logout").addEventListener("click",async()=>{
  if(!session)return;
  if(!session.sso){disconnect();return;}
  const ctx=session;$("logout").disabled=true;
  try{
    const r=await fetch("/v1/identity/logout",{method:"POST",headers:{"X-Portal-Session":"1"},credentials:"same-origin",cache:"no-store",redirect:"error",referrerPolicy:"same-origin"});
    if(!r.ok)throw Error("Não foi possível encerrar a sessão no servidor. Tente novamente.");
    if(session===ctx)disconnect("Sessão encerrada.");
  }catch(e){if(session===ctx)message.textContent=e.message;}
  finally{$("logout").disabled=false;}
});
$("refresh").addEventListener("click",()=>run(()=>render(current)));
window.addEventListener("beforeunload",e=>{if(workflowDirty?.()){e.preventDefault();e.returnValue="";}});
window.addEventListener("pagehide",()=>disconnect());
window.addEventListener("pageshow",e=>{if(e.persisted)window.location.reload();});
(async()=>{
  $("connect").disabled=true;
  try{
    const r=await fetch("/v1/identity/options",{credentials:"omit",cache:"no-store",redirect:"error"});
    if(!r.ok)return;
    ssoAvailable=(await r.json()).sso===true;$("sso-start").hidden=!ssoAvailable;
    if(new URLSearchParams(location.search).get("auth")==="failed"){$("login-error").textContent="Acesso corporativo não autorizado ou tentativa expirada.";return;}
    if(ssoAvailable&&!session){
      // Check the HttpOnly cookie; there is no JS-readable session token.
      const r=await fetch("/v1/portal/session",{headers:{"X-Portal-Session":"1"},credentials:"same-origin",cache:"no-store",redirect:"error"});
      if(r.ok&&!session)await enter({key:"",controller:new AbortController(),identity:null,sso:true});
    }
  }catch{ /* API-key login remains available. */ }
  finally{$("connect").disabled=false;}
})();
