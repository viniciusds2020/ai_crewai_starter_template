# V5.4 — AI Workflow Designer

O Data-Flow Space transforma uma descrição de negócio em uma **proposta**, não
em uma execução automática. O motor continua sendo CrewAI e o editor V4.6.

## Ativar

No ambiente existente, preserve suas chaves e seus volumes. Requer
`STARTER_GOVERNANCE_MODE=enforced`, `STARTER_SAAS_MODE=on`,
`STARTER_PORTAL=on`, `STARTER_WORKFLOW_BUILDER=on` e
`STARTER_WORKFLOW_DESIGNER=on`. O recurso vem desligado por padrão.
Execute a inicialização e o preflight documentados no README depois de
reconstruir as imagens; mantenha os workers existentes em funcionamento.
Faça backup antes de atualizar. Não apague volumes.

## Primeiro serviço

1. Entre no portal com uma identidade com capacidade automation.
2. Abra **Designer de automações**.
3. Escreva: "Triar documentos jurídicos e solicitar pesquisa jurídica ao agente."
4. Clique **Propor sem IA** (regras por palavras-chave, sem inferência), ou
   **Planejar com CrewAI** (trabalho assíncrono com franquia de modelo).
5. No modo CrewAI, atualize o estado, revise e aprove ou rejeite a proposta.
6. Informe um ID opaco de registro, a categoria e se os metadados estão completos.
   Se houver agente, escreva o assunto explícito que será pesquisado. Não inclua
   dados pessoais, documentos sigilosos, tokens ou credenciais.
7. Clique **Validar e abrir editor**. O fluxo ainda não está salvo.
8. Revise o grafo, salve uma versão explicitamente e execute essa versão quando
   estiver pronto. O agente usa conhecimento autorizado, não recebe os resultados
   da regra automaticamente.

Fluxos reconhecidos: triagem de documentos, conciliação de valores em centavos,
qualificação de leads. Exemplos: "Conciliar faturas sem agente"; "Qualificar
leads e solicitar briefing comercial ao agente"; "Triagem de documentos e resumo".
O ramo de exceções solicita revisão humana, sem executar o agente.

## API

- POST /v1/designer/preview: {description}; sem persistência da proposta ou LLM.
- POST /v1/designer/plan: {description,event_id}; 202, trabalho idempotente por
  identidade e revisão de política. Reutilize o event_id após falha de conexão.
- POST /v1/jobs/preview, /decision, /result: {job_id} e decision quando exigido.
  O resultado aprovado contém proposal, não article.
- POST /v1/designer/compile: {description ou planning_job_id, intent, automation,
  agent_topic opcional, agent opcional}. Use a proposta original, os campos
  tipados de automação existentes e, se aplicável, uma referência de agente
  publicado e compatível. A resposta contém draft e validation; não grava versão.
- Use os endpoints existentes /v1/workflows para salvar e executar explicitamente.

## Limites e segurança

Regras não são compreensão geral de linguagem natural. O modelo pode errar:
revise a proposta, especialmente o significado do processo. A análise não
garante a detecção de todo requisito não suportado. O compilador controla a
topologia, não aceita código, URLs, ferramentas arbitrárias ou credenciais.
A descrição tem limite de 500 caracteres. O modo IA usa um CrewAI sem ferramentas,
com saída Pydantic, as cotas e o worker de jobs existentes; aprovar uma proposta
não aprova nem executa o processo. Propostas com bloqueios exigem nova descrição.
O modo regras ainda funciona em tenants sem permissão de modelo (sem etapa de agente).
Não há ingestão de documentos, extração de PDF, SQL, agendamento, chamadas externas,
publicação social, variáveis dinâmicas ou múltiplas regras a partir de linguagem
natural nesta versão. Configure essas capacidades separadamente quando suportadas
pelos módulos existentes. As propostas da fila são armazenadas no banco privado,
com isolamento por tenant/principal/revisão; siga a política de retenção existente.
