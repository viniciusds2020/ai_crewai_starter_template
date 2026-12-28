# V5.5 — Conversational Automation Studio

O Estúdio Conversacional permite descrever e refinar automações em português ou
inglês, continuar uma conversa mais tarde e revisar os requisitos antes de
salvar um fluxo nativo CrewAI. Não é um chatbot irrestrito: o diálogo é orientado
por requisitos e sugestões determinísticas (sem custo de LLM). Opcionalmente,
o usuário pode solicitar uma interpretação CrewAI da descrição completa em
uma revisão, usando a fila metered existente.

## Ativação

Preserve as chaves, política e volumes. Faça backup offline antes da atualização.
Habilite a governança SaaS, o portal e o editor/designer existentes e acrescente:

```dotenv
STARTER_GOVERNANCE_MODE=enforced
STARTER_SAAS_MODE=on
STARTER_PORTAL=on
STARTER_WORKFLOW_BUILDER=on
STARTER_WORKFLOW_DESIGNER=on
STARTER_CONVERSATION_STUDIO=on
```

Reconstrua as imagens e inicialize o banco privado existente (sem apagar volumes):
```bash
docker compose --profile jobs --profile processes --profile triggers stop
docker compose --profile jobs --profile processes --profile triggers build
docker compose run --rm --no-deps api python -m crewai_starter.ops init
docker compose --profile jobs --profile processes --profile triggers up -d
```
Verifique o readiness após os workers iniciarem. A flag vem desligada por padrão;
desligá-la oculta o módulo e impede acesso, sem excluir os rascunhos. O banco
adiciona três tabelas; não exige modificar as tabelas preexistentes. Para rollback,
desative a flag e use imagens anteriores compatíveis; restauração de backup é uma
operação de manutenção, não um meio de apagar o histórico.

## Primeiro processo

1. Abra **Estúdio conversacional** e descreva: "Quero automatizar a triagem de documentos".
2. Jarvis mostra uma proposta e as limitações. Acrescente "sem agente", ou
   substitua por uma descrição completa se quiser corrigir requisitos contraditórios.
3. Se necessário, solicite **Planejar esta revisão com CrewAI**; a admissão
   usa os limites de trabalho/modelo do tenant. Atualize, revise e aprove o resultado;
   clique **Adotar proposta aprovada**. Nenhum fluxo é executado.
4. Confirme, em ordem, entradas, saídas, exceções e restrições. Requisitos
   bloqueados precisam ser reformulados; qualquer alteração ou adoção reinicia
   as quatro confirmações. Confira o antes/depois e o histórico de revisões.
5. Clique **Configurar dados e abrir editor**. Informe os dados operacionais
   tipados, um assunto explícito quando houver agente e confirme.
6. Revise o rascunho no editor. Só após salvar uma versão e solicitar sua
   execução o processo poderá ser iniciado.

Exemplos suportados: triagem documental, conciliação de faturas, qualificação
de leads. Ações externas, múltiplas regras, SQL, OCR, agendamento e mapeamento
dinâmico continuam fora do escopo do designer; integrações e sandbox virão em
versões posteriores. Um agente consultivo não recebe automaticamente a saída
da regra. A classificação não garante compreensão semântica; revise todas as
limitações. Não confunda confirmação de requisitos com aprovação de execução.

## API

Todos os endpoints exigem uma identidade autorizada. Listar/criar/editar/compilar
exige automation; planejar/adotar IA exige adicionalmente generate e processamento
de modelo permitido. O histórico pertence ao tenant, principal e revisão da política.

- GET /v1/conversations: lista de conversas privadas.
- POST /v1/conversations: {event_id,description}.
- POST /v1/conversations/detail: {conversation_id}.
- POST /v1/conversations/turn: {conversation_id,expected_revision,event_id,action,message? ,checkpoint?}.
  action = append ou replace (message); confirm (checkpoint inputs/outputs/exceptions/constraints);
  adopt (proposta CrewAI aprovada da revisão atual, sem argumentos extras).
- POST /v1/conversations/plan: {conversation_id,expected_revision}, retorna JobStatus.
  Use os endpoints /v1/jobs/preview, /decision e /result existentes para revisão.
- POST /v1/conversations/compile: {conversation_id,expected_revision,automation,agent_topic?,agent?}.
  O servidor valida a proposta original, os checkpoints e as permissões e retorna
  um draft nativo sem salvar. O campo agent opcional permite referência publicada
  compatível pela API; o portal utiliza os templates nativos.

Use expected_revision em todas as mutações e reutilize o event_id após perda de
resposta. Edições concorrentes geram conflito; atualize antes de reenviar.
O planejamento é idempotente por revisão, vinculado atomicamente à fila; uma
proposta de revisão antiga não pode ser adotada na nova. Para repetir um
planejamento terminal, crie uma nova revisão com uma descrição confirmada.
Não há chamada de modelo automática a cada mensagem.

## Segurança e capacidade

Até 500 caracteres na descrição completa, 24 revisões por conversa, 50 conversas
por proprietário e 1000 no banco; limites de fila/modelo permanecem em vigor.
A triagem heurística de segredos/CPF ajuda a bloquear entradas antes de persistir,
mas não é um DLP completo. Não insira credenciais, dados pessoais ou documentos.
Respeite a política de retenção e backup do operador, pois os rascunhos e
as descrições são persistidos no SQLite privado; não há exclusão automática.
Uma alteração da política invalida o acesso à revisão anterior. A aplicação
não executa ações externas, nem altera políticas, nem publica serviços por conversa.
