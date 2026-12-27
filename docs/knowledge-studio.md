# V5.3 — Estúdio de conhecimento (manual)

A V5.3 integra catálogo, inspeção de chunks, gestão de versões e laboratório
de recuperação ao portal DataFlow Space. A mesma base publicada é usada
pelos agentes CrewAI, inclusive os agentes personalizados da V5.2.
O corpus original continua montado somente para leitura. Não há novo
servidor, armazenamento externo ou alteração automática de política.

## Atualização no Windows

Depois do merge, faça backup do estado pela rotina operacional existente.
Preserve as chaves, a política e o volume do Docker.

```powershell
git pull
notepad .env
```

Adicione uma única linha `STARTER_KNOWLEDGE_STUDIO=on`. Mantenha as
configurações SaaS, enforced e portal. Depois:

```powershell
docker compose --profile jobs --profile triggers --profile processes stop
docker compose build
docker compose run --rm --no-deps api python -m crewai_starter.ops init
docker compose --profile jobs --profile triggers --profile processes up -d
docker compose exec api python -m crewai_starter.ops preflight
```

Abra http://localhost:8000/portal e autentique-se com seu perfil writer ou
reader autorizado. O menu **Estúdio de conhecimento** permite consultar
documentos existentes imediatamente, sem editar a política, se já houver
ACLs válidas.

## Autorizar gerenciamento de documentos (operador confiável)

O novo papel `knowledge_manager` permite ler o corpus autorizado e
gerenciar apenas espaços virtuais exatos, explicitamente concedidos ao
papel, no próprio tenant. Não confere geração ou administração SaaS.
Para o piloto Demo A, por exemplo, acrescente o papel à identidade writer
existente e adicione um grant à lista documents do tenant demo_a:
 
```yaml
# No tenant demo_a, acrescente à lista documents existente:
- resource: local/studio/demo_a/technical/manual.md
  roles: [writer, knowledge_manager]
  classification: internal
  model_allowed: true

# Na identidade demo_a/service, altere somente roles:
roles: [writer, knowledge_manager]
```

Não substitua outras ACLs e não use nomes de tenants de outros clientes.
Os IDs são virtuais: não são caminhos de arquivos. A política deve ser
editada pelo operador, não pelo portal. **Qualquer edição da política
altera sua revisão global** e pode tornar inacessíveis jobs, fluxos e
agentes de revisões anteriores. Planeje um piloto e drene o trabalho ativo
antes de alterar. A publicação de documentos em espaços já concedidos
não modifica a política.

Para outras bases, conceda recursos como:
- local/studio/demo_a/legal/norma.md
- local/studio/demo_a/technical/manual.md
- local/studio/demo_a/structured/inventory.csv
- local/studio/demo_a/long_document/relatorio.txt
- local/studio/demo_a/petition/modelo.md
- local/studio/demo_a/linkedin/posts.jsonl
- local/studio/demo_a/instagram/posts.jsonl
- local/studio/demo_a/facebook/posts.jsonl
- local/studio/demo_a/x/posts.jsonl

Somente documentos public/internal podem ser gerenciados. Conceda
`model_allowed: true` apenas quando o conteúdo puder ser enviado ao
provedor configurado durante uma execução agentica. O gestor é uma
identidade confiável para influenciar o corpus daquele tenant.

## Ingestão e publicação

1. Abra Estúdio de conhecimento > Documentos gerenciados > Gerenciar.
2. Escolha um espaço autorizado. Cole texto ou carregue arquivo UTF-8
   correspondente (.md/.txt, .csv no perfil structured, .jsonl em structured
   ou redes sociais). Limite: 512 KiB. Não envie credenciais, dados sensíveis,
   arquivos binários ou informações de outro cliente.
3. Clique **Salvar nova versão**. A API valida formato e recorta o conteúdo
   com o chunking nativo do perfil. A versão permanece não publicada.
4. Abra **Prévia**, inspecione os chunks e escolha a visualização
   parent-child para simular passagens de busca ligadas ao trecho pai.
5. Volte à gestão e clique **Publicar**. A versão passa a fazer parte do
   corpus acessível conforme ACL atual. Não há chamada ao modelo.
6. Para corrigir, salve outra versão, revise e publique. É possível
   republicar uma versão anterior ou retirar a publicação mantendo histórico.

As versões guardam os trechos normalizados, hash do conteúdo original,
metadados de criação e versões, não o arquivo binário original. A
publicação tem concorrência otimista. A análise dos conflitos é feita
pelo gestor. A versão de corpus não é fixada em jobs enfileirados: a
recuperação usa o conteúdo publicado no momento da execução. Não altere
bases durante avaliações que precisem de evidência reproduzível.

## Laboratório de recuperação

Use um texto fictício, por exemplo:
`# Diagnóstico E104 — valide o certificado e verifique a latência.`
Publique no perfil technical, selecione pergunta "diagnóstico E104",
perfil Técnico, estratégia Busca e Top K=4. Marque o documento esperado.
O laboratório apresenta trechos, identificadores, localizadores, scores,
precisão documental@K, recall e reciprocal rank.

A precisão@K é documentos relevantes únicos retornados / K; o recall é
documentos relevantes únicos retornados / documentos esperados; RR é
1/posição do primeiro trecho relevante. São indicadores de recuperação
contra rótulos manuais, não verificação de veracidade. O retorno inclui
relatório próprio quando a estratégia é Agentic RAG.

Estratégias nativas: Busca BM25, Visão geral, Resumo extrativo, GraphRAG,
Agentic RAG com regras. Em modo governado, roteamento, planner e recuperação
continuam locais. Parent-child é uma **prévia** e não altera a estratégia
ativa. Embeddings semânticos e reranking remoto continuam sendo
configurações do operador fora do modo governado; não enviamos documentos
a serviços de embedding pela interface. PDF, DOCX, SQLite e OCR continuam
suportados pelo pipeline de arquivos/snapshots existente, com ingestão
operador; upload binário/multimodal pelo portal não foi incluído.

## API

| Método | Rota | Capacidade |
|---|---|---|
| GET | /v1/knowledge-studio/catalog | knowledge |
| POST | /v1/knowledge-studio/inspect | knowledge |
| POST | /v1/knowledge-studio/evaluate | knowledge |
| GET | /v1/knowledge-studio/slots | knowledge_manage |
| POST | /v1/knowledge-studio/stage | knowledge_manage |
| POST | /v1/knowledge-studio/version | knowledge_manage |
| POST | /v1/knowledge-studio/publish | knowledge_manage |
| POST | /v1/knowledge-studio/withdraw | knowledge_manage |

## Limites de operação

Até 32 espaços históricos por tenant, 256 por instalação, 20 versões por
espaço, 64 MiB de trechos armazenados na implantação, até 16 espaços e
1024 chunks publicados por tenant. Aplicam-se também os limites nativos
combinados de 32 fontes e 2048 chunks disponíveis ao principal; uma
publicação pode exigir que o operador reduza o corpus original. Não há
deleção de versões, upload livre, alteração de ACL, OCR novo, execução
arbitrária de SQL ou modelo de embedding remoto. O catálogo gerenciado é
compartilhado entre os membros explicitamente autorizados daquele tenant.
A retirada de publicação não remove backups ou versões históricas.
O SQLite privado continua sem criptografia em repouso por este recurso.
Triagem de conteúdo não é DLP. Use TLS, controle de tamanho de requisição
no proxy, dados sintéticos e backup/restore verificado.

## Testes

```sh
node --test tests/test_knowledge_studio_ui.cjs
python -m unittest discover -s tests -p test_v53.py -v
```

A suíte usa corpus sintético, sem inferência paga. Os testes de aceitação
do portal e execução real devem ser feitos no ambiente alvo.
