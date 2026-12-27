# V5.1 — Estúdio de serviços (manual de uso)

Crie e administre serviços reutilizáveis pelo portal DataFlow Space, sem editar
JSON ou Python. O estúdio é uma interface guiada sobre o Editor de fluxos
V4.6; todos os serviços são definições versionadas de fluxos nativos. A lista
inclui os fluxos existentes e os instalados a partir do Marketplace.

## Atualização local no Windows

Depois de integrar a V5.1 à branch main, no diretório do projeto:

```powershell
git pull
docker compose --profile jobs --profile triggers --profile processes up -d --build
docker compose exec api python -m crewai_starter.ops preflight
```

Não apague o volume, nem substitua as chaves ou políticas existentes.
Mantenha a configuração SaaS e `STARTER_PORTAL=on`,
`STARTER_WORKFLOW_BUILDER=on`. Não há variável adicional, migração de banco
ou serviço Docker novo. Use `STARTER_PRINCIPAL_DEMO_A` do seu .env (writer no
exemplo SaaS) para entrar em http://localhost:8000/portal. Recarregue e entre
novamente caso a versão anterior esteja aberta.

## Criar um serviço

1. Abra **Estúdio de serviços**, selecione um tipo e clique em **Configurar**.
2. Informe o nome, a regra, um identificador opaco e os dados tipados.
3. Para um serviço com IA, escolha também o modelo de trabalho e o assunto
   em linguagem natural (até 500 caracteres). Não use dados confidenciais.
4. Clique **Validar configuração**. A API nativa valida permissões, contratos
   e o grafo. Não há execução nem reserva de franquias nessa etapa.
5. Clique **Criar serviço**, confirme e confira a versão 1 no editor.
6. Clique **Executar versão salva** somente quando estiver pronto.
   Acompanhe a execução, as aprovações e eventuais trabalhos na Fila de agentes.
7. Para modificar, abra o serviço na lista, edite no Editor de fluxos, valide
   e salve uma nova versão. O histórico registra as versões e execuções.

## Modelos guiados

| Tipo | Regra inicial | Caminho quando pronto | Exceção |
|---|---|---|---|
| Automação de negócio | Documentos, valores ou leads | Conclusão sem LLM | Aprovação humana |
| Agente especializado | Triagem documental obrigatória | Agente CrewAI, revisão do resultado, aprovação de processo | Aprovação sem agente |
| Processo agentico | Documentos, valores ou leads | Agente CrewAI, revisão do resultado, aprovação de processo | Aprovação sem agente |

O tipo de agente não é uma nova definição de CrewAI: utiliza um modelo de
trabalho nativo existente. A triagem avalia os metadados informados, não lê
um documento. O modelo usa a base de conhecimento autorizada e o assunto
informado; registros não são transferidos automaticamente para o prompt.
Um perfil sem generate pode criar apenas automações. Os planos, limites e
permissões continuam sendo validados no servidor.

### Exemplo sem custo de inferência: conciliação

- Nome: Conciliação de notas.
- Tipo: Automação de negócio.
- Regra: Conciliação de valores.
- Registro: NF-DEMO-001.
- Esperado: 150000 (R$ 1.500,00); recebido: 145000 (R$ 1.450,00).
- Tolerância: 0.

Valide, crie e execute. A divergência segue para aprovação humana; não há
pagamento ou lançamento contábil. Para testar o outro caminho, edite a
versão mais recente e use valores iguais, salve e execute a nova versão.

### Exemplo com IA: arquitetura de soluções

- Tipo: Agente especializado.
- Nome: Proposta técnica de arquitetura.
- Registro: PROPOSTA-DEMO-001; categoria técnico; metadados completos.
- Especialidade: Arquitetura.
- Assunto: Elabore uma proposta técnica para um assistente corporativo com
  CrewAI e RAG, com governança e observabilidade.

A execução precisa de provedor configurado, corpus autorizado e job worker;
revise a saída antes de aprová-la. Com o exemplo SaaS, os documentos começam
sem ACL. Configure-os pelo operador antes de criar trabalhos. Alterar a
política pode tornar registros de revisões anteriores inacessíveis.

## Limites e segurança

Não há publicação comercial pelo estúdio, upload de documentos, geração de
grafos por LLM, variáveis dinâmicas, edição de prompts ou integração externa
nova nesta versão. O assunto em linguagem natural orienta o trabalho do
agente, não cria um processo automaticamente. Os dados ficam gravados na
versão, e uma nova execução repete os dados salvos. Use o editor para
personalizações (até 12 etapas, dois agentes, 100 registros por automação).

As definições são privadas por tenant, principal e revisão da política.
Não há cópia compartilhada, exclusão ou arquivamento pela interface;
a lista usa os mesmos limites nativos do Editor de fluxos. Em erro de
conexão durante criação, verifique a lista antes de reenviar; a mesma
submissão no formulário mantém seu ID idempotente. Uma mudança de conteúdo
após envio exige conferir a lista e abrir uma nova criação se necessário.
Executar é sempre explícito; a aprovação do agente não delega credenciais
nem autoriza ações externas.

## Validação

```sh
node --test tests/test_service_studio_ui.cjs
python -m unittest discover -s tests -p test_v51.py -v
```

A navegação compartilha os mecanismos do portal. Faça um teste de aceitação
no navegador local, incluindo ambos os caminhos de conciliação e um agente
com o modelo real. Não há chamadas pagas nos testes automatizados.
