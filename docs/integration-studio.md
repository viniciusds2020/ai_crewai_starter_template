# V5.6 — Integration Studio

Crie mapeamentos de integração reutilizáveis sem escrever código. O motor de
integração da V4.1 permanece responsável por propostas, aprovação independente,
CrewAI Flow e execução pelo process-worker. A simulação nunca chama o fornecedor.

## Operações disponíveis

| Conector | Campos de entrada | Resultado confirmado |
|---|---|---|
| Gmail / Outlook | subject, body | external_id do rascunho (não envia email) |
| Teams | body | external_id da mensagem |
| Slack Incoming Webhook | body | delivered (confirmação do webhook) |
| HubSpot | subject, body, due_at com fuso | external_id da tarefa |
| Odoo | state: draft, sent, sale, cancel | count agregado somente leitura |

O catálogo exibe apenas destinos concedidos ao solicitante. Não há URL, método,
headers, código, interpolação ou consultas arbitrárias configuráveis pelo cliente.
O mapeamento é plano, de nomes de entrada para os campos tipados da operação.

## Configuração

Use a [política de integrações](integrations.md), com identidades distintas
integrator e integration_reviewer. Em SaaS, acrescente os respectivos planos de
tenant e obtenha credenciais dedicadas no fornecedor. O portal requer governança
enforced e SaaS; a API também suporta o modo enforced não-SaaS da V4.1.

```dotenv
STARTER_INTEGRATIONS=on
STARTER_INTEGRATION_STUDIO=on
```

Para Slack, acrescente uma entrada de destino sob o tenant, adaptando os
grant IDs já autorizados. O rótulo é uma descrição de canal informada pelo
operador; a associação real deverá ser conferida no Slack.
```yaml
alias: slack_comercial
kind: slack_webhook
credential_env: STARTER_INTEGRATION_SLACK_TOKEN
requesters: [jarvis]
reviewers: [reviewer]
slack_channel_label: Comercial
```

Use um Incoming Webhook criado no canal correto. No secret manager, armazene
somente o sufixo após https://hooks.slack.com/services/ (três segmentos T.../B.../secret).
O adaptador aceita somente esse formato restrito, reconstrói o host fixo,
não envia o token no header e não segue redirects. Nunca insira a URL completa,
o token ou credenciais no Git, portal, mapeamentos ou prompts. O rótulo não
prova o canal; a associação, escopos e rotação são responsabilidade do operador.

Faça backup offline; reconstrua os containers e execute
python -m crewai_starter.ops init antes de iniciar API e process-worker.
Verifique preflight e readiness. A flag vem desligada; para rollback desative
o estúdio, mantendo as tabelas e as solicitações anteriores. Não desligue
integrações nem restaure backup antigo sem reconciliar efeitos externos.

## Fluxo do portal

1. Entre com um principal que tenha integration_request e uma concessão de
   destino. Abra **Estúdio de integrações**.
2. Crie um mapeamento (por exemplo, titulo → subject e mensagem → body).
   Salve uma versão; ao editar, uma nova versão imutável será criada.
3. Informe dados de teste explícitos, sem segredos ou dados pessoais. Clique
   **Simular mapeamento**. São validados os campos e o contrato de entrada; a
   resposta mostra o destino, payload normalizado e esquema de saída, não uma
   resposta real do fornecedor. Nenhum LLM é chamado.
4. Confira o resultado e clique **Solicitar revisão independente**. A simulação
   dura 30 minutos e fica vinculada à versão, inputs, destino, política e
   fingerprint da credencial. Alterações exigem nova simulação.
5. Um outro usuário com integration_review abre **Integrações** e autoriza ou
   rejeita exatamente a proposta. O process-worker existente realiza no máximo
   uma tentativa. Confira o status; se unknown, reconcilie no fornecedor, sem
   reenvio automático.

## API

- GET /v1/integration-studio/catalog — operações concedidas e contratos.
- GET /v1/integration-studio/mappings — lista de mapeamentos privados.
- POST /v1/integration-studio/mappings — {event_id,mapping:{title,destination,kind,fields}}.
- POST /v1/integration-studio/detail — {mapping_id}.
- POST /v1/integration-studio/update — {mapping_id,expected_version,event_id,mapping}.
- POST /v1/integration-studio/dry-run — {mapping_id,version,event_id,inputs}.
- POST /v1/integration-studio/submit — {dry_run_id,inputs}; mesmos inputs da simulação.
  Retorna a solicitação nativa pending_review, 202. Reutilize os IDs para retries.
- Revisão e status: endpoints existentes /v1/integrations/review/* e /requests/status.

As versões são imutáveis e podem ser simuladas pela API por número explícito;
o portal usa a versão mais recente. Há limites de 50 mapeamentos por proprietário,
1000 globais, 20 versões, até 2500 simulações retidas; as cotas existentes de
integração permanecem. Simulações não persistem seus dados brutos, só digest,
referências e expiração; a solicitação aprovada/persistida segue a proteção e
retenção da fila existente. A detecção de segredos é heurística, não DLP.

## Limites

A V5.6 não cria OAuth, não conecta contas automaticamente, não oferece webhooks
arbitrários, não envia email, não executa SQL nem insere passos externos
automaticamente em grafos do designer. O operador precisa configurar cada destino
e aprovar permissões. O estúdio permite preparar e solicitar a integração
explicitamente; a orquestração permanece na fila e revisão nativas. A V5.7
ampliará testes e simulação de processos. Testes de fornecedor live, contas sandbox,
recuperação e segurança devem preceder o uso comercial.
