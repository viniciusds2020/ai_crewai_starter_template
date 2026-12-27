# V5.2 — Estúdio de agentes

Crie configurações privadas de agentes usando a equipe nativa CrewAI, com
pesquisador, redator, saída estruturada, citações verificadas e supervisor.
O motor, as permissões, as cotas e a fila existentes continuam sendo a
autoridade. Não há execução em validação, salvamento ou publicação.

## Atualização local (PowerShell)

Depois do merge, faça backup da configuração e do estado com o procedimento
operacional existente. Preserve seu .env, política, chaves e volume:

```powershell
git pull
notepad .env
```

Acrescente uma única linha `STARTER_AGENT_STUDIO=on`. Mantenha o SaaS,
governança enforced e portal ativados. Pare os serviços antes de atualizar
a imagem e inicializar as novas tabelas privadas:

```powershell
docker compose --profile jobs --profile triggers --profile processes stop
docker compose build
docker compose run --rm --no-deps api python -m crewai_starter.ops init
docker compose --profile jobs --profile triggers --profile processes up -d
docker compose exec api python -m crewai_starter.ops preflight
```

Não remova o volume. A inicialização é aditiva e idempotente. Abra
http://localhost:8000/portal e entre com o perfil writer (DEMO_A no exemplo).
Para usar o agente no Estúdio de serviços, mantenha também
`STARTER_WORKFLOW_BUILDER=on`. O recurso é opt-in e não funciona no modo local
sem governança. Desativá-lo impede novas admissões e falha em segurança para
execuções personalizadas já enfileiradas.

## Criar, testar e publicar

1. Abra **Estúdio de agentes > Criar agente**.
2. Nome: Arquiteto de IA e dados. Modelo nativo: Arquitetura.
3. Função: Arquiteto de soluções corporativas.
4. Objetivo: Propor arquiteturas de IA baseadas em evidências autorizadas.
5. Instruções: Compare alternativas, dependências, riscos e etapas.
6. Resultado esperado: Proposta técnica com recomendações e referências.
7. Clique **Validar sem executar** e **Salvar versão**.
8. No Playground, escreva um assunto de teste (ex. proposta RAG corporativa),
   confirme o enfileiramento, acompanhe o trabalho na fila e revise o resultado.
9. Clique **Publicar versão**, depois de revisar os testes e riscos. A
   publicação é uma confirmação do proprietário, não prova que houve um
   teste aprovado, certificação ou aprovação independente.
10. Em **Estúdio de serviços**, configure um serviço de agente ou híbrido.
    Escolha o agente personalizado publicado. O serviço grava a versão
    exata e o modelo nativo. Valide, salve e execute explicitamente.

Alterar e salvar o conteúdo cria nova versão não publicada. A versão
publicada anterior continua disponível para serviços existentes. O
seletor usa a versão publicada mais recente; a API aceita referências
explícitas a versões publicadas anteriores. A alteração da política pode
tornar inacessíveis configurações, testes e serviços antigos, como nas
demais funcionalidades. Não há revogação individual, exclusão ou migração
automática entre revisões.

## API (X-API-Key, capacidade generate)

| Método | Rota | Uso |
|---|---|---|
| GET | /v1/agent-studio | Lista privada |
| POST | /v1/agent-studio/validate | Spec, validação sem inferência |
| POST | /v1/agent-studio | event_id e spec |
| POST | /v1/agent-studio/detail | agent_id, version opcional |
| POST | /v1/agent-studio/update | agent_id, expected_version, spec |
| POST | /v1/agent-studio/publish | agent_id, version |
| POST | /v1/agent-studio/test | agent_id, version, event_id, topic |

O JobRequest existente aceita uma referência opcional
`agent: {agent_id, version}`; o template precisa corresponder à versão e
a versão precisa estar publicada. Apenas o endpoint de teste admite uma
versão privada ainda não publicada, com registro transacional de teste.
Repetir o mesmo evento e conteúdo retorna o trabalho original. Trabalhos
usam as cotas normais e passam pela revisão humana da fila. Não há custo
de modelo nas operações de catálogo/validação/publicação.

## Limites e segurança

- 500 agentes por implantação, 30 por proprietário/revisão, 20 versões
  imutáveis por agente e 5.000 vínculos de teste. SQLite privado existente,
  sem novo serviço Docker. As tabelas são incluídas no backup do jobs DB.
- O modelo nativo determina a estratégia de recuperação de conhecimento.
  Apenas documentos autorizados pela política entram no contexto; o operador
  precisa conceder ACLs previamente. Não há upload nem ACL por agente.
- Objetivos e instruções são texto literal limitado. Não há execução de
  scripts, interpolação de placeholders, escolha de ferramentas, credenciais,
  memória, delegação, acesso externo ou seleção de provedor por agente.
- O agente personalizado mantém a dupla pesquisa/redação, saída Article,
  citações, supervisor (incluindo critérios personalizados) e aprovação. Não há editor de topologia de crews,
  treinamento/fine-tuning ou avaliação semântica automática nova.
- A validação estrutural não comprova correção semântica. O playground usa
  o modelo real e pode consumir créditos; não é sandbox de um serviço externo.
  Realize avaliação humana com dados sintéticos antes de publicar.
- Os textos ficam no banco local não criptografado. Não inclua informações
  confidenciais nem credenciais. A triagem de segredos é limitada, não é DLP.
- Uma versão publicada é privada do proprietário, não um item do Marketplace
  aberto a clientes. A aprovação é do proprietário, não segregação de funções.

## Testes

```sh
node --test tests/test_agent_studio_ui.cjs
python -m unittest discover -s tests -p test_v52.py -v
```

Testes de contratos, admissão, versão, escopo e construção de CrewAI não
fazem chamadas pagas. A aceitação no navegador e com corpus/provedor reais
deve ocorrer no ambiente do usuário.
