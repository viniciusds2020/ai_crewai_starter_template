"""Conservative bilingual recognition, not free-form process understanding."""
import re
import unicodedata
from .intent import Intent

RULE_HINTS={
 "document_intake":("triagem","documento","documentos","metadados","document intake","document triage","manual","peticao","peticoes","contrato","contratos"),
 "invoice_reconciliation":("conciliar","conciliacao","fatura","faturas","nota fiscal","notas fiscais","divergencia de valores","invoice","reconciliation","valor esperado","valor recebido"),
 "lead_triage":("lead","leads","prospect","prospects","qualificacao comercial","consentimento","lead qualification")
}
AGENT_HINTS={
 "legal_research":("pesquisa juridica","pesquisar jurisprudencia","analise juridica","agente juridico"),
 "technical_runbook":("agente tecnico","manual tecnico","diagnostico tecnico","runbook"),
 "document_summary":("resumir","resumo","sintetizar","summary","summarize"),
 "workforce_finance":("agente financeiro","analise financeira","especialista financeiro"),
 "workforce_commercial":("agente comercial","especialista comercial","briefing comercial"),
 "workforce_architecture":("agente de arquitetura","arquiteto","proposta tecnica","arquitetura de ia"),
 "workforce_administration":("agente administrativo","especialista administrativo"),
 "workforce_projects":("agente de projetos","cronograma de projeto","especialista de projetos"),
 "workforce_marketing":("agente de marketing","rascunho de conteudo","especialista de marketing"),
 "workforce_quality":("agente de qualidade","especialista de qualidade","revisao de qualidade"),
 "enterprise_analysis":("analise empresarial","analise corporativa"),
 "knowledge_briefing":("briefing de conhecimento","pesquisa de conhecimento")
}
BLOCK_HINTS={
 "external_action":("enviar email","enviar e-mail","envie email","enviar whatsapp","mandar mensagem","publicar no","postar no","pagar","efetuar pagamento","atualizar crm","atualizar erp","integrar com","chamar api","executar sql","consultar banco de dados","extrair automaticamente","extrair texto","ocr","raspar site","webhook","enviar para","enviar mensagem","gerar peticao","assinar contrato","criar arquivo","salvar arquivo","upload","send email","send a message","make payment","post to","update crm"),
 "schedule":("todo dia","todos os dias","diariamente","semanalmente","cron","agendar","agendamento","daily","every day","schedule"),
 "dynamic_mapping":("saida do agente","resultado do agente para","resultado da etapa","passar os dados","variavel dinamica","loop","repetir ate","em paralelo","parallel","for each"),
}
TITLES={"document_intake":"Triagem de documentos","invoice_reconciliation":"Conciliação de valores","lead_triage":"Qualificação de leads"}

def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKD",text.casefold()) if not unicodedata.combining(c))

def has(text,phrase):
    return bool(re.search(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",text))

def recognize(description):
    text=normalize(description)
    rules=[k for k,hints in RULE_HINTS.items() if any(has(text,h) for h in hints)]
    # Explicit invoice reconciliation or lead qualification owns incidental references
    # to invoices/documents respectively only when no explicit document triage exists.
    if len(rules)>1 and "document_intake" in rules and not any(has(text,h) for h in ("triagem de documentos","triagem documental","metadados","document triage","document intake")):
        rules.remove("document_intake")
    agents=[k for k,hints in AGENT_HINTS.items() if any(has(text,h) for h in hints)]
    if any(has(text,h) for h in ("sem agente","sem ia","sem llm","no agent","no llm")):
        agents=[]
    blocks=[k for k,hints in BLOCK_HINTS.items() if any(has(text,h) for h in hints)]
    if len(rules)>1:blocks.append("multiple_rules")
    if len(agents)>1:blocks.append("ambiguous_agent")
    return rules,agents,blocks

def propose(description,can_generate):
    rules,agents,blocks=recognize(description)
    if not rules:blocks.append("unknown_rule")
    if not agents and any(has(normalize(description),h) for h in ("agente","usar ia","usar llm","inteligencia artificial","agent")) and not any(has(normalize(description),h) for h in ("sem agente","sem ia","sem llm","no agent","no llm")):
        blocks.append("ambiguous_agent")
    if agents and not can_generate:blocks.append("permission")
    rule=rules[0] if len(rules)==1 else None
    agent=agents[0] if len(agents)==1 else None
    return Intent(title=TITLES.get(rule,"Processo a esclarecer"),rule=rule,agent_template=agent,
        objective=description if agent else None,blockers=tuple(dict.fromkeys(blocks)),
        notes=("Confirme os dados operacionais e os critérios antes de salvar. A proposta não executa ações externas.",))

def constrain(intent,description,can_generate):
    rules,agents,blocks=recognize(description)
    combined=list(dict.fromkeys((*intent.blockers,*blocks)))
    if not intent.rule:combined.append("unknown_rule")
    if len(rules)==1 and intent.rule!=rules[0]:combined.append("conflict")
    if len(agents)==1 and intent.agent_template!=agents[0]:combined.append("conflict")
    if len(agents)==0 and intent.agent_template and any(has(normalize(description),h) for h in ("sem agente","sem ia","sem llm")):combined.append("conflict")
    if intent.agent_template and not can_generate:combined.append("permission")
    text=normalize(description)
    if intent.agent_template and any(has(text,h) for h in ("sem agente","sem ia","sem llm","no agent","no llm")):combined.append("conflict")
    if not intent.agent_template and any(has(text,h) for h in ("agente","usar ia","usar llm","inteligencia artificial","agent")) and not any(has(text,h) for h in ("sem agente","sem ia","sem llm","no agent","no llm")):combined.append("ambiguous_agent")
    return intent.model_copy(update={"blockers":tuple(dict.fromkeys(combined))})
