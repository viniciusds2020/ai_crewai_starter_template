/* Typed connector mappings and local dry-runs. External dispatch remains in the existing reviewed queue. */
const integrationStudioLabels={gmail_draft:"Gmail — criar rascunho",outlook_draft:"Outlook — criar rascunho",teams_message:"Teams — mensagem de canal",slack_webhook:"Slack — webhook de mensagem",hubspot_task:"HubSpot — criar tarefa",odoo_order_count:"Odoo — contar pedidos"};
const integrationFieldLabels={subject:"Assunto",body:"Mensagem",due_at:"Prazo com fuso",state:"Estado do pedido"};

async function integrationStudio(){
  const [catalog,listingResult]=await Promise.all([api("/v1/integration-studio/catalog"),api("/v1/integration-studio/mappings")]);
  const connectors=catalog.connectors;
  show(el("div","section",heading("Estúdio de integrações","Configure mapeamentos reutilizáveis e teste os dados antes de solicitar uma operação externa."),
    el("div","actions",connectors.length?button("Novo mapeamento",()=>integrationMappingEditor(connectors),"primary"):null,button("Solicitações e revisões",()=>render("integrations"))),
    panel("Conectores autorizados",connectors.length?el("div","grid",connectors.map(c=>el("div","task",el("div","",el("strong","",integrationStudioLabels[c.target.kind]||c.target.kind),el("p","muted",c.target.alias),el("p","",c.effect==="read"?"Leitura agregada":"Operação externa"),details(c.target))))):notice("Nenhum destino foi autorizado pelo operador.")),
    panel("Meus mapeamentos",listingResult.mappings.length?el("div","rows",listingResult.mappings.map(m=>el("div","task",el("div","",el("strong","",m.mapping.title),el("small","muted",m.mapping.destination+" · versão "+m.version)),button("Abrir",()=>integrationMappingDetail(m,connectors))))):notice("Nenhum mapeamento criado."))));
}
function integrationMappingEditor(connectors,existing=null){
  const title=input("text",existing?.mapping.title||"",{required:true,maxLength:120}),
    dest=select(Object.fromEntries(connectors.map(c=>[c.target.alias,c.target.alias+" · "+(integrationStudioLabels[c.target.kind]||c.target.kind)]))),fields=el("div","fields"),event=uuid();
  if(existing)dest.value=existing.mapping.destination;
  let selected,controls=[];
  function refresh(){
    selected=connectors.find(c=>c.target.alias===dest.value);fields.replaceChildren();controls=[];
    if(!selected)return;
    for(const name of selected.fields){
      const i=input("text",existing?.mapping.destination===dest.value?existing.mapping.fields[name]||name:name,{required:true,maxLength:64,pattern:"[A-Za-z0-9_-]{1,64}"});
      controls.push([name,i]);fields.append(field((integrationFieldLabels[name]||name)+" ← nome da entrada",i));
    }
    fields.append(notice("O resultado confirmado terá: "+Object.keys(selected.result_schema).join(", ")));
  }
  dest.addEventListener("change",refresh);refresh();
  let submitted=null;
  const editor=form([field("Nome do mapeamento",title),field("Destino autorizado",dest),fields],existing?"Salvar nova versão":"Criar mapeamento",async()=>{
    if(!selected)throw new Error("Escolha um destino.");
    const mapping={title:title.value.trim(),destination:dest.value,kind:selected.target.kind,fields:Object.fromEntries(controls.map(([key,i])=>[key,i.value]))};
    const body={event_id:event,mapping,...(existing?{mapping_id:existing.mapping_id,expected_version:existing.version}:{})};
    if(submitted!==null&&submitted!==JSON.stringify(body))throw new Error("Atualize antes de alterar uma solicitação enviada.");
    submitted=JSON.stringify(body);
    await integrationMappingDetail(await api(existing?"/v1/integration-studio/update":"/v1/integration-studio/mappings",body),connectors);
  });
  show(el("div","section",heading(existing?"Editar mapeamento":"Novo mapeamento","Vincule cada campo do conector a um nome de entrada, sem expressões ou credenciais."),button("Voltar",()=>render("integrationStudio")),panel("Configuração",editor)));
}
function integrationMappingDetail(m,connectors){
  const fields=[],controls=[];
  const event=uuid();
  for(const [name,source] of Object.entries(m.mapping.fields)){
    let i;
    if(name==="state")i=select({draft:"Rascunho",sent:"Enviado",sale:"Venda",cancel:"Cancelado"});
    else if(name==="body")i=textarea(4000);
    else i=input("text","",{required:true,maxLength:name==="subject"?160:64,placeholder:name==="due_at"?"2027-01-15T10:00:00-03:00":""});
    controls.push([source,i]);fields.push(field(source+" → "+(integrationFieldLabels[name]||name),i));
  }
  let submitted=null;
  const preview=form(fields,"Simular mapeamento",async()=>{
    const inputs=Object.fromEntries(controls.map(([name,i])=>[name,i.value]));
    const body={mapping_id:m.mapping_id,version:m.version,event_id:event,inputs};
    if(submitted!==null&&submitted!==JSON.stringify(body))throw new Error("Atualize antes de alterar uma simulação enviada.");
    submitted=JSON.stringify(body);
    const dry=await api("/v1/integration-studio/dry-run",body);
    integrationDryRun(dry,inputs,m,connectors);
  });
  show(el("div","section",heading(m.mapping.title,"Versão "+m.version+" · teste local, sem chamadas externas."),
    el("div","actions",button("Voltar",()=>render("integrationStudio")),button("Editar nova versão",()=>integrationMappingEditor(connectors,m))),
    panel("Configuração",details(m.mapping),details(m.target)),panel("Entradas de teste",preview,notice("Não insira senhas, tokens ou dados pessoais. A simulação não consulta nem altera o sistema externo."))));
}
function integrationDryRun(dry,inputs,m,connectors){
  show(el("div","section",heading("Simulação validada","Confira o destino, a mensagem e o contrato de resposta. Nenhuma chamada externa foi feita."),
    panel("Resultado local",details(dry)),
    el("div","actions",button("Nova simulação",()=>integrationMappingDetail(m,connectors)),
      button("Solicitar revisão independente",async()=>{
        if(!confirm("Enviar exatamente esta operação para um revisor independente? Somente a aprovação poderá autorizar a execução externa."))return;
        const result=await api("/v1/integration-studio/submit",{dry_run_id:dry.dry_run_id,inputs});
        detail("Solicitação encaminhada",result,"integrations");
      },"primary"))));
}
