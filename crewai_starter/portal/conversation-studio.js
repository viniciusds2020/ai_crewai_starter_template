/* Conversational workflow drafts; all state, revisions and graph validation are server-owned. */
const conversationCheckLabels={inputs:"Entradas",outputs:"Saídas",exceptions:"Exceções",constraints:"Restrições"};
const conversationActionLabels={create:"Descrição inicial",append:"Complemento",replace:"Descrição revisada",confirm:"Confirmação",adopt:"Proposta CrewAI adotada"};
const conversationDiffLabels={description:"Descrição",intent:"Proposta",source_job:"Origem CrewAI",confirmed:"Confirmações"};
function conversationRef(c){return {conversation_id:c.conversation_id,expected_revision:c.revision};}

async function conversationStudio(){
  workflowDirty=null;
  const list=await api("/v1/conversations");
  const description=textarea(500),event=uuid();
  description.placeholder="Ex.: Quero qualificar os leads da empresa e analisar os casos prontos.";
  let submitted=null;
  const create=form([field("O que você quer automatizar?",description)],"Iniciar conversa",async()=>{
    const text=description.value.trim();
    if(submitted!==null&&submitted!==text)throw new Error("Confira a lista antes de reenviar com outra descrição.");
    submitted=text;
    const c=await api("/v1/conversations",{event_id:event,description:text});
    await conversationDetail(c);
  });
  show(el("div","section",heading("Estúdio conversacional","Refine uma automação com Jarvis, valide os requisitos e continue de onde parou."),
    panel("Nova conversa",create,notice("Até 500 caracteres de descrição. Não inclua dados pessoais, documentos, senhas ou chaves.")),
    panel("Conversas privadas",listing(list.conversations,"conversation_id",c=>c.title+" · revisão "+c.revision,c=>conversationOpen(c.conversation_id)))));
}
async function conversationOpen(id){
  await conversationDetail(await api("/v1/conversations/detail",{conversation_id:id}));
}
async function conversationDetail(c){
  workflowDirty=null;
  const state=c.state,intent=state.intent,ref=conversationRef(c),turnEvent=uuid();
  const go=async(action,payload={},event=uuid())=>await conversationDetail(await api("/v1/conversations/turn",{...ref,event_id:event,action,...payload}));
  const text=textarea(500),mode=select({append:"Acrescentar informação",replace:"Substituir a descrição"});
  text.placeholder="Ex.: Qualificar leads com consentimento, sem agente.";
  let submitted=null;
  const refine=form([field("Como deseja refinar?",mode),field("Seu próximo esclarecimento",text)],"Enviar esclarecimento",async()=>{
    const packet={action:mode.value,message:text.value.trim()};
    if(submitted!==null&&submitted!==JSON.stringify(packet))throw new Error("Atualize a conversa antes de mudar uma solicitação enviada.");
    submitted=JSON.stringify(packet);
    await go(packet.action,{message:packet.message},turnEvent);
  });
  const history=el("div","rows",c.history.map(h=>el("div","task",
    el("div","",el("strong","",conversationActionLabels[h.action]||h.action+" · "+h.revision),el("small","muted","Revisão "+h.revision),
      h.message?el("p","",h.message):null,h.checkpoint?el("p","",conversationCheckLabels[h.checkpoint]):null,
      el("p","muted","Jarvis: "+h.title+(h.blockers.length?" · requer esclarecimento":""))))));
  const question=c.questions[0],confirmationEvent=uuid();
  const review=el("div","section",el("p","","Confirmações: "+state.confirmed.length+"/4"),
    ...state.confirmed.map(x=>el("p","","✓ "+conversationCheckLabels[x])),
    question?el("div","section",el("strong","",question.checkpoint?"Jarvis — "+conversationCheckLabels[question.checkpoint]:"Jarvis — esclarecimento"),notice(question.text),
      question.checkpoint?button("Confirmar requisito",async()=>{if(confirm("Confirma este requisito?"))await go("confirm",{checkpoint:question.checkpoint},confirmationEvent);},"primary"):null):notice("Requisitos confirmados. Você pode compilar o rascunho."));
  let planning=null;
  if(c.can_plan){
    const job=c.planning_job;
    const actions=[];
    let proposal=null;
    if(!job)actions.push(button("Planejar esta revisão com CrewAI",async()=>{
      if(!confirm("Enfileirar planejamento com IA? Ele consome a franquia do espaço e não executa a automação."))return;
      await api("/v1/conversations/plan",ref);await conversationOpen(c.conversation_id);
    }));
    if(job){
      if(["review","approved"].includes(job.status)){
        const preview=await api(job.status==="review"?"/v1/jobs/preview":"/v1/jobs/result",{job_id:job.job_id});
        proposal=designerSummary(preview.proposal);
      }
      if(job.status==="review")for(const [decision,label] of [["approve","Aprovar proposta"],["reject","Rejeitar proposta"]])
        actions.push(button(label,async()=>{if(confirm(label+"? Nenhum fluxo será executado.")){await api("/v1/jobs/decision",{job_id:job.job_id,decision});await conversationOpen(c.conversation_id);}},decision==="approve"?"primary":"danger"));
      if(job.status==="approved"){
        const adoptionEvent=uuid();
        actions.push(button("Adotar proposta aprovada",async()=>{if(confirm("Adotar a proposta e reiniciar as confirmações?"))await go("adopt",{},adoptionEvent);},"primary"));
      }
      if(job.status==="queued")actions.push(button("Cancelar planejamento",async()=>{if(confirm("Cancelar?")){await api("/v1/jobs/cancel",{job_id:job.job_id});await conversationOpen(c.conversation_id);}},"danger"));
    }
    planning=panel("Planejamento assistido",notice("Opcional. O modelo propõe uma interpretação da descrição completa desta revisão. Revise antes de adotar; as confirmações serão reiniciadas."),
      job?el("div","",pill(job.status),details(job)):null,proposal,el("div","actions",actions));
  }
  const changes=el("div","section",...c.diff.map(d=>el("div","",el("strong","",conversationDiffLabels[d.field]||d.field),details({antes:d.before,depois:d.after}))));
  const bindings=c.status==="ready"?button("Configurar dados e abrir editor",()=>conversationBindings(c),"primary"):null;
  show(el("div","section",heading(intent.title,"Conversa privada · revisão "+c.revision+" de 24 · nenhuma execução iniciada"),
    el("div","actions",button("Voltar às conversas",()=>render("conversation")),button("Atualizar",()=>conversationOpen(c.conversation_id)),bindings),
    el("div","wf-editor",panel("Conversa",history,refine,notice("Complementar acumula texto até 500 caracteres. Substituir permite corrigir requisitos contraditórios; toda alteração reinicia as confirmações.")),
      panel("Proposta atual",designerSummary(intent),el("p","","Descrição: "+state.description),review)),
    planning,panel("Alterações da última revisão",changes)));
}

function conversationBindings(c){
  const intent=c.state.intent,automation=automationFields({[intent.rule]:workflows[intent.rule]});
  const fields=[automation.node];let topic=null;
  if(intent.agent_template){topic=textarea(500);fields.push(field("Assunto explícito do agente",topic));}
  const [checkNode,confirmed]=check("Conferi os dados e entendo que a compilação não salva nem executa.");
  fields.push(checkNode);
  const bindings=form(fields,"Validar e abrir editor",async()=>{
    if(!confirmed.checked)throw new Error("Confirme os dados operacionais.");
    const result=await api("/v1/conversations/compile",{...conversationRef(c),automation:automation.read(),...(topic?{agent_topic:topic.value}:{})});
    workflowDirty=null;current="builder";$("breadcrumb").textContent="Editor de fluxos";
    for(const n of nav.children)n.setAttribute("aria-current",n.dataset.page==="builder"?"page":"false");
    wfEditor(null,result.draft);message.textContent="Rascunho validado. Salve explicitamente uma versão se desejar.";
  });
  show(el("div","section",heading("Vincular dados operacionais","Revisão "+c.revision+" · o fluxo não será salvo automaticamente."),button("Voltar à conversa",()=>conversationOpen(c.conversation_id)),panel("Proposta confirmada",designerSummary(intent)),panel("Dados",bindings,notice("Use identificadores opacos, sem segredos ou informações pessoais."))));
}
