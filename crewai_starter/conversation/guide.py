"""Deterministic clarification, with exact native capabilities and review gates."""
from .contracts import State

CHECKS=("inputs","outputs","exceptions","constraints")
INPUTS={
    "document_intake":"Os registros informam ID opaco, categoria e se os metadados estão completos.",
    "invoice_reconciliation":"Os registros informam ID opaco, valores esperado e recebido em centavos e tolerância.",
    "lead_triage":"Os registros informam ID opaco, consentimento de contato e qualificação."
}

def questions(state:State):
    intent=state.intent
    if intent.blockers or not intent.rule:
        return [{"checkpoint":None,"text":"Reformule os requisitos bloqueados. Acrescente detalhes ou substitua a descrição; não ignore requisitos não suportados."}]
    data={
        "inputs":INPUTS[intent.rule]+" Os dados serão informados explicitamente no momento de compilar.",
        "outputs":("O agente produz uma saída consultiva com conhecimento autorizado e assunto explícito, sem receber automaticamente a saída da regra." if intent.agent_template else "O resultado é a decisão da regra por registro; não há etapa de modelo."),
        "exceptions":"Se houver exceção, solicitar aprovação humana sem executar o agente. Se todos estiverem prontos, concluir ou executar o agente e revisar sua saída.",
        "constraints":"Uma regra, até um agente, sem agendamento, mapeamento dinâmico ou ações externas. Compilar não salva nem executa; publicação e execução são explícitas."
    }
    return [{"checkpoint":k,"text":data[k]} for k in CHECKS if k not in state.confirmed]

def diff(before,after):
    fields=("description","intent","source_job","confirmed")
    old=before.model_dump(mode="json") if before else {}
    new=after.model_dump(mode="json")
    return [{"field":k,"before":old.get(k),"after":new[k]} for k in fields if old.get(k)!=new[k]]

def ready(state):
    return not state.intent.blockers and bool(state.intent.rule) and state.confirmed==CHECKS
