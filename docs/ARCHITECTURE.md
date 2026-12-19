# Arquitetura

> Documento de referência da implementação das Fases 0 e 1. Para requisitos e roadmap, veja o [PLAN.md](PLAN.md); para decisões pontuais, as [ADRs](ADR/).

## Visão geral

O `ifabrica-business-rules` é composto por três camadas executáveis que compartilham o mesmo pacote Python (`ifabrica`):

1. **Servidor MCP** (`ifabrica-business-rules-mcp` / `python -m ifabrica.mcp_server`) — expõe 8 ferramentas (5 de leitura, 3 de escrita) via FastMCP. Transporte padrão **stdio**; HTTP também é suportado (`--transport http --host 127.0.0.1 --port 8765`).
2. **CLI** (`ifabrica`, Typer + Rich) — cliente MCP stdio para consulta, histórico, diff, impacto, propostas e aprovação; também instala hooks git e executa o **gate** local (`ifabrica validate`). O CLI fala com o servidor por MCP em subprocesso (`sys.executable -m ifabrica.mcp_server`, sobrescrito por `IFABRICA_MCP_COMMAND`).
3. **Gate git** — hooks `pre-commit` e `pre-push` que chamam `ifabrica validate`, garantindo verificação independente do editor ou do agente de IA.

```
┌──────────────────────────────────────────────────────────────────────┐
│ Clientes MCP: Claude Code · Cursor · Grok Build · CLI `ifabrica`      │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ MCP (stdio por padrão; HTTP opcional)
┌───────────────────────────────▼──────────────────────────────────────┐
│ FastMCP `ifabrica-business-rules`                                     │
│  R: consultar_regras · validar_alteracao · historico_regra ·          │
│     impacto_regra · diff_regras                                       │
│  W: propor_regra · aprovar_regra · rejeitar_regra                     │
└───────┬─────────────────────┬──────────────────────┬─────────────────┘
        │                     │                      │
┌───────▼─────────┐   ┌───────▼────────┐     ┌───────▼────────────────┐
│ PostgreSQL 16   │   │ Neo4j 5         │     │ Embeddings              │
│ + pgvector      │   │ Community       │     │ FastEmbed local (ONNX)  │
│ (fonte de       │   │ (grafo de       │     │ ou API OpenAI-compat.   │
│  verdade)       │   │  dependências)  │     │ ou disabled (BM25)      │
└───────┬─────────┘   └────────────────┘     └────────────────────────┘
        │
┌───────▼─────────────────────────────────┐
│ Git hooks (pre-commit / pre-push)        │
│ → ifabrica validate → MCP validar_alteracao│
└─────────────────────────────────────────┘
```

## Componentes do pacote

| Módulo | Responsabilidade |
|---|---|
| `mcp_server.py` | Instancia `FastMCP`, registra as 8 ferramentas com anotações (`readOnlyHint`, `destructiveHint`, etc.) e converte `IfabricaError` em `ToolError("CODIGO: mensagem")`. Define `main()` com `--transport`, `--host`, `--port`. |
| `config.py` | `Settings` (pydantic-settings) com prefixo `IFABRICA_*` e leitura opcional de `.env`. `read_database_url` escolhe `IFABRICA_READONLY_DATABASE_URL` quando `IFABRICA_MCP_READONLY=true`. |
| `errors.py` | `ErrorCode` (12 códigos padronizados) e `IfabricaError`; `format_tool_error` gera `CODIGO: mensagem`. |
| `tools/` | Implementação de cada ferramenta: `consultar`, `validar`, `propor`, `aprovar` (aprovar + rejeitar), `historico`, `diff`, `impacto`, `common` (checagem de modo somente leitura e embeddings tolerantes a falha). |
| `retrieval/temporal_filter.py` | `TemporalFilter`: valida `as_of` (ISO-8601; default agora UTC) e produz o `WHERE` rígido de vigência/status/domínio. |
| `retrieval/hybrid_search.py` | Busca híbrida: BM25 via `tsvector` português, dense via pgvector (`<=>`), fusão RRF. |
| `retrieval/reranker.py` | Reranker cross-encoder opcional (FastEmbed `TextCrossEncoder`), desligado por padrão; qualquer falha mantém a ordem do RRF. |
| `domain/` | Schema declarativo (`models.py`), motor determinístico (`matcher.py`), hash canônico (`hashing.py`), validação de identificadores (`identifiers.py`). |
| `storage/postgres.py` | Conexão, migrações, leitura de regras/versões, propostas, tokens de aprovação, auditoria. |
| `storage/seed.py` | Carga de regras YAML/JSON com validação de janelas de vigência. |
| `storage/neo4j.py` | Driver Neo4j e consultas de impacto (grafo; sincronização prevista para a Fase 2). |
| `embeddings/` | `FastEmbedProvider` (local, ONNX), `APIProvider` (endpoint `/embeddings` compatível com OpenAI) e resolução de provider. |
| `manifest/recorder.py` | Persistência de `validation_manifests` e redução de regras a `{code, version, content_hash}`. |
| `gate/` | Coleta de contexto git para staged e range, sem dependência de GitPython. |
| `cli/` | Typer + Rich; comandos, hooks, cliente MCP stdio (`mcp_client.py`) e helpers de saída/fallback. |

## Fluxo de requisição MCP

O servidor é **stateless** entre chamadas: cada ferramenta abre sua própria conexão PostgreSQL (`with connect(...) as conn`). A conexão faz `commit` ao final de um bloco bem-sucedido e `rollback` em exceções; erros de conexão/perda viram `DB_UNAVAILABLE`.

- Ferramentas de leitura (`consultar_regras`, `historico_regra`, `diff_regras`, `impacto_regra`) abrem conexão com `readonly=True`, usando `read_database_url` quando `IFABRICA_MCP_READONLY=true` e houver `IFABRICA_READONLY_DATABASE_URL`.
- `validar_alteracao`, embora seja `R`, grava `validation_manifests` e `rule_audit_log`; por isso usa a conexão primária (e falha fechada se ela não estiver disponível).
- Ferramentas de escrita exigem `IFABRICA_MCP_READONLY=false`; caso contrário retornam `BLOCK_NOT_PERMITTED` antes de tocar o banco.
- `consultar_regras` em modo somente leitura não grava manifesto: retorna um UUID efêmero com `manifest_persisted: false`. No modo normal o manifesto é persistido com `decision: "PASS"` e `manifest_persisted: true`.

### Mapeamento de erros

`IfabricaError` levantada dentro de uma ferramenta é capturada por `_call` e convertida em `ToolError("CODIGO: mensagem")`. O CLI interpreta esse texto em `parse_tool_error` e aborta com `✗ ifabrica: CODIGO: mensagem` (exit 1). Erros não previstos são expostos pelo FastMCP com `mask_error_details=False`.

Códigos padronizados: `BLOCK_NOT_PERMITTED`, `VALIDATION_REQUIRED`, `RULE_NOT_FOUND`, `VERSION_NOT_FOUND`, `APPROVAL_TOKEN_INVALID`, `PROPOSAL_NOT_FOUND`, `DB_UNAVAILABLE`, `GRAPH_UNAVAILABLE`, `EMBEDDING_UNAVAILABLE`, `INVALID_CONTENT`, `CONFLICT_DETECTED`, `GATE_BYPASS_ATTEMPT`.

## Pipeline de recuperação temporal

A ordem das etapas é uma garantia do projeto: **o pré-filtro temporal sempre precede qualquer ranking**.

1. **Pré-filtro rígido** (`TemporalFilter.where`):
   ```sql
   rv.status IN ('active', 'superseded')
   AND rv.valid_from <= :as_of
   AND (rv.valid_to IS NULL OR :as_of < rv.valid_to)
   [AND r.domain = :domain]
   ```
   - `active` cobre a versão vigente; `superseded` permite recuperar a versão que estava vigente em um `as_of` passado.
   - `proposed`, `rejected` e `draft` nunca são recuperadas.
   - A janela é semiaberta `[valid_from, valid_to)`. Veja a [ADR-0013](ADR/0013-status-vs-vigencia.md).
2. **Ranking lexical (BM25 aproximado)**: `ts_rank_cd(search_vector, to_tsquery('portuguese', ...))`, onde `search_vector` é uma coluna gerada `tsvector` sobre `natural_language || ' ' || content::text`, com índice GIN. A consulta é convertida em `tsquery` com termos unidos por `OR` (evita interseção excessiva). Um bônus de `0.5` é somado quando `natural_language` ou `code` contém a consulta como substring case-insensitive. Só entram candidatos com score lexical > 0 ou substring hit.
3. **Ranking denso**: `embedding <=> :query_vector` (distância de cosseno no pgvector). Só participa se o embedding da consulta estiver disponível. O vetor é enviado como literal textual `::vector` — não é necessário registrar o tipo `vector` no psycopg.
4. **Fusão RRF**: `score = Σ 1/(k + rank_i)` com `k = IFABRICA_RRF_K` (default 60), combinando listas lexical e densa via `FULL OUTER JOIN`. Sem embedding, o score é apenas `1/(k + rank_lexical)`. Cada lista é limitada a `IFABRICA_RETRIEVAL_CANDIDATES` (default 50; 100 na validação).
5. **Reranker opcional**: se `IFABRICA_RERANK_ENABLED=true`, um cross-encoder local reordena o topo e acrescenta `rerank_score`. Falhas de carregamento/inferência são silenciosas e preservam a ordem do RRF.
6. **Retorno**: o top-k (`limit`) com `code`, `domain`, `version`, `natural_language`, `content`, `valid_from`, `valid_to`, `content_hash`, `status` e `score`.

### Embeddings e degradação

| `IFABRICA_EMBEDDING_PROVIDER` | Comportamento |
|---|---|
| `auto` (default) | Usa FastEmbed local; se o pacote estiver indisponível e houver `IFABRICA_EMBEDDING_API_KEY`, usa a API. |
| `fastembed` | Força o modelo local (`IFABRICA_EMBEDDING_MODEL`, default `sentence-transformers/paraphrase-multilingual-mpnet-base-v2`, 768 dimensões). O primeiro uso baixa o modelo ONNX para o cache do FastEmbed/Hugging Face. |
| `api` | Requer `IFABRICA_EMBEDDING_API_KEY`; chama `{IFABRICA_EMBEDDING_API_BASE_URL}/embeddings` com `model`, `input` e `dimensions`. |
| `disabled` | Desliga embeddings; a recuperação opera em modo lexical. |

- A dimensão do vetor é conferida contra `IFABRICA_EMBEDDING_DIM` (768); divergência vira `EMBEDDING_UNAVAILABLE`.
- Nas ferramentas de leitura/validação, qualquer falha de embedding é absorvida: o campo `embedding_unavailable` fica `true`, `retrieval_mode` vira `"lexical"` e a resposta é gravada no manifesto. A busca nunca falha por ausência de modelo.
- Em `propor_regra` e no seed, o embedding é tentado e armazenado em `rule_versions.embedding`; se indisponível, a versão é gravada com `embedding = NULL` e `embedding_stored: false` na resposta da proposta.
- O servidor de leitura HTTP também pode ser usado sem banco vetorial: a busca lexical continua funcionando.

## Motor determinístico de validação

`validar_alteracao` recupera até `IFABRICA_VALIDATION_CANDIDATE_LIMIT` (default 100) regras vigentes relacionadas à descrição e avalia cada uma com `domain/matcher.py`:

- **Normalização**: minúsculas, remoção de acentos (NFKD), colapso de espaços.
- **Extração**: maior valor monetário em reais (`R$ 1.234,56` ou `R$ 800`) e maior percentual (`70%`, `12,5%`) encontrados na descrição.
- **Condition**: todos os grupos informados precisam casar (AND); dentro de cada lista, qualquer termo (OR). Campos: `description_any`, `description_all`, `files_any` (globs com `**`), `amount_gte`, `amount_lt`, `percent_gte`, `percent_lt`.
- **Exceptions**: se qualquer condição de exceção casar, a regra é ignorada.
- **Action**: `forbids_any` (se algum termo aparecer → violação, confiança 0.95) e `requires_any` (se nenhum termo aparecer → violação, confiança 0.88). A mensagem fica em `message`/`natural_language`.
- **Severidade → decisão**: `high` gera `BLOCK`; `medium` e `low` geram `WARN`. Conteúdo que não segue o schema (`INVALID_CONTENT` no schema) vira `WARN` com confiança 0.5.
- **Confiança mínima**: se uma violação `BLOCK` tiver `confidence < IFABRICA_MIN_CONFIDENCE` (default 0.75), ela é rebaixada para `WARN` e recebe `severity_downgraded: true` e justificativa no `reason`.
- **Decisão final**: `BLOCK` se houver ao menos uma violação; senão `WARN` se houver avisos; senão `PASS`.

Cada entrada de `violations`/`warnings` cita `rule_code`, `version`, `content_hash`, `severity`, `decision`, `reason`, `confidence`, `natural_language`, `valid_from` e `score` (e `rule_id: null`, campo reservado).

### Manifesto e auditoria

- Toda validação (PASS/WARN/BLOCK) persiste um manifesto em `validation_manifests` com `query_hash` (SHA-256 do JSON canônico do contexto), `context`, `rules_used` e `decision`.
- O contexto inclui descrição, arquivos, domínio, `as_of`, `retrieval_mode`, `embedding_unavailable` e a lista de regras candidatas avaliadas (`evaluated_rules`: `{code, version}`).
- `rules_used` deduplica as regras efetivamente citadas (violações + avisos) no formato `{code, version, content_hash}`.
- Um evento de auditoria (`entity = "manifest"`, `action = decision.lower()`, `actor = "mcp:validar_alteracao"`) é gravado na mesma transação.
- Se o PostgreSQL estiver indisponível, `validar_alteracao` **não levanta exceção**: retorna `decision: "BLOCK"`, `manifest_id: null` e `errors: [{code: "DB_UNAVAILABLE", message}]` (falha fechada). O CLI então grava um manifesto local de fallback.

## Propostas, aprovação humana e tokens

O ciclo de vida de uma versão é: `proposed` → (`active` | `rejected`) → `superseded`. Detalhes do modelo em [DATA_MODEL.md](DATA_MODEL.md).

1. **`propor_regra`** valida código/domínio e o schema declarativo, calcula `content_hash` canônico e insere, em uma transação, a próxima versão com status `proposed` e a linha correspondente em `rule_approvals`. Só é permitida uma proposta pendente por regra; nova proposta enquanto há pendência retorna `CONFLICT_DETECTED`. A proposta não é ativa nem recuperável.
2. **Token humano**: `ifabrica token issue --approver <nome> --ttl-minutes 15` (fora do MCP, no canal humano) gera `secrets.token_urlsafe(32)`, armazena apenas `SHA-256(token)` em `approval_tokens` com emissor, emissão, expiração e uso, e imprime o token em claro uma única vez. Esse comando não é exposto como ferramenta MCP.
3. **`aprovar_regra`** recebe `proposal_id`, `approver` e `token`:
   - valida o token (existência, não usado, não expirado, `approver` coincide) com `FOR UPDATE`;
   - verifica se a proposta ainda está pendente — se já resolvida, retorna `CONFLICT_DETECTED` **sem consumir** o token;
   - marca o token como usado (`used_at`, `used_for`), encerra a versão `active` anterior (`status = superseded`, `valid_to = agora`) e ativa a versão proposta (`valid_from = agora`, `valid_to = NULL`, `transaction_time = agora`);
   - grava auditoria `proposal/approved` e `rule_version/activated`.
   - A versão ativa anterior é preservada integralmente para consultas históricas.
4. **`rejeitar_regra`** segue o mesmo protocolo de token; marca a versão como `rejected` e registra `proposal/rejected` e `rule_version/rejected`. Versões rejeitadas nunca são recuperadas.
5. O CLI também aceita `IFABRICA_APPROVAL_TOKEN` como alternativa a `--token` em `approve`/`reject`.

O token é de uso único, tem TTL padrão de 15 minutos e é vinculado ao `approver`. O servidor MCP não oferece nenhuma forma de emitir tokens.

## Modo somente leitura (`IFABRICA_MCP_READONLY`)

- `true` (ou `MCP_READONLY=true`): `propor_regra`, `aprovar_regra` e `rejeitar_regra` retornam `BLOCK_NOT_PERMITTED`.
- Ferramentas de leitura usam `IFABRICA_READONLY_DATABASE_URL` quando configurada; caso contrário, a URL primária.
- `consultar_regras` não persiste manifesto (`manifest_persisted: false`).
- `validar_alteracao` continua disponível e usa a conexão primária configurada para persistir manifesto/auditoria; se o banco estiver inacessível, falha fechada (`BLOCK`).

## Gate git

O gate vive fora do servidor MCP, nos hooks do repositório alvo:

- `pre-commit` → `ifabrica validate --staged`
- `pre-push` → `ifabrica validate --range origin/main..HEAD`

O CLI coleta o contexto da alteração (arquivos, mensagem de commit, linhas adicionadas), chama `validar_alteracao` via MCP stdio e traduz a decisão em exit code: `PASS`/`WARN` → 0, `BLOCK` → 1. Bypass explícito (`IFABRICA_BYPASS=1|true|yes`) libera com exit 0 e grava `GATE_BYPASS_ATTEMPT` na auditoria (Postgres ou `.ifabrica/audit.log`). Falhas de contexto ou de MCP bloqueiam (fail-closed) e geram manifesto local em `.ifabrica/manifests/`. Detalhes completos em [GATE.md](GATE.md).

## Modelo de ameaças e garantias

| Garantia | Mecanismo |
|---|---|
| Agente não aprova regras sozinho | Token de uso único emitido pelo CLI, fora do MCP; vinculado a `approver`, TTL curto, só hash armazenado. |
| Regra fora de vigência nunca é usada | `TemporalFilter` no `WHERE` antes de BM25/dense/RRF. |
| Decisão sempre rastreável | `content_hash` SHA-256 por versão; manifesto por validação/consulta; `rule_audit_log` para escrita/ativação/bypass. |
| Banco fora do ar não libera commit | `validar_alteracao` retorna `BLOCK`; CLI captura erros MCP e sai com 1; fallback de manifesto local. |
| Bypass não é silencioso | `GATE_BYPASS_ATTEMPT` com ator git, modo, range e projeto; fallback em arquivo se o banco cair. |
| Injeção em consulta de grafo | `depth` é convertido para inteiro e limitado a 1..5 antes de interpolar no Cypher; restante é parametrizado. |
| Escrita bloqueada em servidor RO | `require_writable` verifica `mcp_readonly` antes de qualquer operação W. |
| Credenciais fora do modelo | Tokens/chaves apenas em variáveis de ambiente; MCP não expõe emissão de token; documentação orienta negar ferramentas W nos clientes. |

Limites conhecidos da v1: aprovação é autenticação por posse do token (não há SSO/PKI); single-tenant; o hash de conteúdo usa SHA-256 sem assinatura; a sincronização Postgres → Neo4j ainda não está implementada (Fase 2), de modo que `impacto_regra` consulta o grafo como estiver populado.

## Implantação e operação

- **Docker Compose** (`docker-compose.yml`): PostgreSQL 16 + pgvector (`pgvector/pgvector:pg16`) publicado em `5433` e Neo4j Community 5 em `7688` (Bolt) / `7475` (HTTP), ambos com healthcheck. O script SQL inicial é montado em `/docker-entrypoint-initdb.d` apenas na criação do volume; em volumes existentes use `ifabrica db migrate`. As variáveis do Compose (`IFABRICA_PG_*`, `IFABRICA_NEO4J_AUTH`, portas) são separadas das variáveis lidas pela aplicação; detalhes em [CONFIGURATION.md](CONFIGURATION.md).
- **Migrações**: `ifabrica db migrate` aplica os arquivos SQL de `src/ifabrica/storage/migrations` ainda não registrados em `schema_migrations`, cada um em transação própria. É idempotente.
- **Seed**: `ifabrica db seed [DIR]` carrega arquivos YAML/JSON (default `examples/ecommerce-demo/rules`), gerando embeddings quando o provider estiver disponível. `--reset` trunca as tabelas; `--no-embed` evita geração de vetores.
- **Instalação local**: `scripts/install.sh` sobe o compose, aguarda o Postgres saudável, executa `uv sync --extra dev`, migra e carrega o seed.
- **Distribuição**: `uvx --from /caminho/do/repo ifabrica-business-rules-mcp` executa o servidor sem instalação global; `ifabrica` é o console script do projeto.
- **Testes**: unitários (`uv run pytest -m "not integration"`) e de integração contra o Postgres do compose (`uv run pytest`), com embeddings desligados (`IFABRICA_EMBEDDING_PROVIDER=disabled`).

## Configuração principal

Todas as variáveis usam o prefixo `IFABRICA_*` (veja [.env.example](../.env.example)). Referência completa, camadas Docker Compose x aplicação, receitas e diagnóstico: **[CONFIGURATION.md](CONFIGURATION.md)**.

| Variável | Default | Uso |
|---|---|---|
| `IFABRICA_DATABASE_URL` | `postgresql://ifabrica:ifabrica@localhost:5433/ifabrica` | Postgres primário |
| `IFABRICA_READONLY_DATABASE_URL` | — | Usuário `ro` para leituras quando `IFABRICA_MCP_READONLY=true` |
| `IFABRICA_MCP_READONLY` / `MCP_READONLY` | `false` | Bloqueia ferramentas W |
| `IFABRICA_DB_CONNECT_TIMEOUT` | `3` | Timeout de conexão (s) |
| `IFABRICA_EMBEDDING_PROVIDER` | `auto` | `auto` \| `fastembed` \| `api` \| `disabled` |
| `IFABRICA_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | Modelo FastEmbed |
| `IFABRICA_EMBEDDING_DIM` | `768` | Dimensão esperada do vetor |
| `IFABRICA_EMBEDDING_CACHE_DIR` | — | Cache persistente do FastEmbed/reranker (padrão: tmp do sistema) |
| `IFABRICA_EMBEDDING_API_BASE_URL` / `_API_KEY` / `_API_MODEL` | OpenAI / — / `text-embedding-3-small` | Provider `api` |
| `IFABRICA_EMBEDDING_API_DIM` | — | Dimensão pedida à API (default: `IFABRICA_EMBEDDING_DIM`) |
| `IFABRICA_EMBEDDING_TIMEOUT` | `20` | Timeout HTTP da API (s) |
| `IFABRICA_RERANK_ENABLED` | `false` | Liga o cross-encoder opcional |
| `IFABRICA_RERANKER_MODEL` | `BAAI/bge-reranker-base` | Modelo do reranker |
| `IFABRICA_RETRIEVAL_LIMIT` | `5` | Declarada; na Fase 1 o limite efetivo é o parâmetro `limit`/`--limit` |
| `IFABRICA_RETRIEVAL_CANDIDATES` | `50` | Candidatos por lista antes do RRF |
| `IFABRICA_VALIDATION_CANDIDATE_LIMIT` | `100` | Candidatos avaliados na validação |
| `IFABRICA_RRF_K` | `60` | Constante do RRF |
| `IFABRICA_MIN_CONFIDENCE` | `0.75` | Abaixo disso, `BLOCK` vira `WARN` |
| `IFABRICA_APPROVAL_TOKEN_TTL_MINUTES` | `15` | Validade do token de aprovação |
| `IFABRICA_NEO4J_URL` / `_USER` / `_PASSWORD` / `_CONNECT_TIMEOUT` | `bolt://localhost:7688` / `neo4j` / `ifabrica-dev` / `2.0` | Grafo |
| `IFABRICA_MCP_TRANSPORT` | `stdio` | Transporte do servidor (`stdio` \| `http`); lido do ambiente do processo, não do `.env` |
| `IFABRICA_MCP_COMMAND` | — | Sobrescreve o comando do servidor usado pelo CLI |
| `IFABRICA_MCP_CLIENT_TIMEOUT` | `90` | Timeout do cliente MCP do CLI (s) |
| `IFABRICA_APPROVAL_TOKEN` | — | Alternativa a `--token` em `approve`/`reject` (ambiente do processo, não `.env`) |
| `IFABRICA_PG_*` / `IFABRICA_NEO4J_AUTH` / `IFABRICA_NEO4J_*_PORT` | ver Compose | Lidas apenas pelo `docker compose` (interpolação do `docker-compose.yml`) |

## Estado por fase

- **Fase 0** — concluída: schema, Compose, servidor MCP, CLI, hooks, documentação.
- **Fase 1** — concluída: Temporal RAG híbrido com degradação, validação declarativa, propostas/tokens, gate pre-commit/pre-push, projeto-exemplo com 15 regras, testes e docs de clientes.
- **Fase 2** — pendente: sincronização Postgres → Neo4j, enriquecimento do impacto e detecção de conflitos pelo grafo, diff em linguagem natural, métricas de drift, VS Code e Codex.
- **Fase 3** — pendente: promoção entre ambientes, rollback, imagens GHCR, hardening.
