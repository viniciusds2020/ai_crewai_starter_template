# V6.0 — Autonomous Enterprise Platform: implantação piloto governada

O CrewAI continua sendo o motor nativo de agentes, equipes e Flows; o processo persistente existente continua executando regras e aprovações. Este módulo não cria agentes, não agenda tarefas, não faz chamadas a provedores ou conectores, não concede permissões e não publica automaticamente.

## Instalação e compatibilidade

No ambiente de teste, com SaaS e governança enforced já configurados, habilite:

```dotenv
STARTER_WORKFLOW_BUILDER=on
STARTER_AUTOMATION_SANDBOX=on
STARTER_MULTI_AGENT_SUPERVISOR=on
STARTER_PROCESS_INTELLIGENCE=on
STARTER_ENTERPRISE_PILOT=on
STARTER_PORTAL=on
```

Faça backup protegido, atualize todos os serviços (API e workers) com a mesma versão e configuração, execute `python -m crewai_starter.ops init` e `python -m crewai_starter.ops preflight`. Em Docker Compose use os comandos no container apropriado conforme o manual de operação. O esquema é aditivo no mesmo banco de jobs/processos. Não apague históricos para migrar. Por padrão o flag novo fica off. Ao habilitar, **novas execuções via /v1/workflows/run ficam bloqueadas** até autorização do piloto para a versão publicada. Não é um bloqueio global de APIs de processos, jobs ou integrações, nem de agendamentos e execuções já admitidos. Use a governança existente e restrinja essas superfícies no ambiente piloto. Desabilitar o flag por decisão de operador restaura o comportamento V5.9, inclusive o gate sandbox; não revoga trabalhos admitidos.

## Jornada para uma PME

1. Defina objetivo, entradas, saídas, responsáveis, exceções e limites no estúdio conversacional. Se aplicável, vincule conhecimento autorizado e configure integrações no estúdio dedicado; teste-as separadamente com aprovação humana.
2. Salve a versão no editor de fluxos. Simule cenários normais, exceções, rejeições e etapas de agentes no Sandbox. Solicite publicação por revisor independente.
3. Crie caso de supervisão apontando para esse relatório. Os três especialistas fazem avaliações consultivas metered; revise cada resultado, solicite revisão do caso e obtenha reconhecimento independente. Se houver recomendações, pendências ou escalonamento, corrija e gere novas evidências. O supervisor não autoriza produção.
4. Registre as validações reais abaixo fora do sistema; use somente um identificador opaco (não URL/segredo/dado pessoal).
5. Em **Implantação piloto**, indique o fluxo, versão, ID do caso, referência, declarações e limites (1–25 execuções novas; 1–30 dias). Envie ao revisor. A criação não executa nada.
6. Um principal diferente, no mesmo tenant e revisão de política, com capacidade sandbox_review, confere evidências reais e autoriza ou rejeita. Apenas uma autorização por fluxo por vez; revogue anterior antes de autorizar outra. A admissão revalida relatório publicado, digest, caso reconhecido e limites atomicamente com a fila existente. Repetir o mesmo evento não consome outra admissão. Revogação, expiração, esgotamento e evidência alterada bloqueiam novas admissões; não cancelam processos previamente admitidos.
7. Execute primeiro um caso controlado pelo editor. Observe os resultados no histórico e em Inteligência de processos, incluindo amostragem, ausência de custo medido e métricas de erro/latência. Indicadores são observações, não certificação ou prova de disponibilidade.
8. Revogue ao detectar incidente, falha de segurança, custo inesperado ou mudança de escopo. Use controles nativos de cancelamento e incidentes para execução em andamento; revogação não desfaz efeitos externos.

## Registro externo de aceitação (a preencher, não resultados)

| Declaração | Evidência mínima para revisão humana |
|---|---|
| Contrato | escopo, responsabilidades, critérios de aceite e responsável cliente |
| Dados e acesso | isolamento entre tenants, classificação, retenção, mínimo privilégio, testes de negação e privacidade |
| Backup/restore | restauração em ambiente isolado, integridade e RPO/RTO medidos |
| Provedores reais | teste real de cada modelo/conector previsto, erros, timeouts e ausência de efeitos sem aprovação |
| Custos | teto, limites do plano, consumo real, alertas e ação de parada |
| Suporte | responsável, canal, escalonamento e procedimento de incidente |
| Disponibilidade | objetivos acordados e teste de carga, restart e recuperação; não prometer HA sem medição |
| Rollback | versão anterior / restauração e procedimentos para ações irreversíveis |

Registre data, ambiente, responsável, resultado, artefato e pendências para cada item. Não confirme item cuja validação não ocorreu. As declarações booleanas e a referência não verificam automaticamente evidência externa. Use clientes-piloto com escopo reduzido e aprovação de dados. Primeira execução pode não ter histórico de métricas; ausência não equivale a zero erros.

## API

- GET /v1/enterprise-pilot/candidates — proprietário.
- POST /v1/enterprise-pilot/create — criação idempotente (workflow_id, version, case_id, event_id, evidence_ref, attestations, max_runs, days).
- POST /v1/enterprise-pilot/detail — candidate_id.
- GET /v1/enterprise-pilot/review/candidates — revisor independente.
- POST /v1/enterprise-pilot/review/detail — candidate_id.
- POST /v1/enterprise-pilot/review/decision — candidate_id, digest, decision (authorize/reject/revoke).
- POST /v1/workflows/run — execução nativa, sujeita a governança, sandbox e novo gate opcional.
- POST /v1/process-intelligence/report — métricas observadas por workflow_id, version e days.

O módulo usa a autenticação de principal/SSO já configurada, escopo por tenant/principal/revisão, evidência fixada por digests, limites de histórico e transação de admissão. Digests detectam inconsistências, não substituem proteção do banco. Não há provisionamento automático, SLA certificado, teste real de provedor, teste de carga ou garantia de produção incluída nesta implementação.
