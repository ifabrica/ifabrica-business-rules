# ifabrica-business-rules

> **Governança de regras de negócio assistida por IA** — servidor MCP com regras versionadas, Temporal RAG e gate executável em git hooks. Toda decisão cita a versão exata e o hash da regra consultada e gera um manifesto do que o agente sabia quando decidiu.

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE) ![Status](https://img.shields.io/badge/status-Fase%200–1-blue)

- ⚙️ [Configuração detalhada](docs/CONFIGURATION.md) — todas as variáveis, Docker Compose, receitas e diagnóstico
- 📘 [Plano de implementação](docs/PLAN.md)
- 🏗️ [Arquitetura](docs/ARCHITECTURE.md) · [Modelo de dados](docs/DATA_MODEL.md) · [Contrato MCP](docs/MCP_CONTRACT.md) · [Gate](docs/GATE.md)
- 🔌 Clientes: [Claude Code](docs/CLIENTS/claude-code.md) · [Cursor](docs/CLIENTS/cursor.md) · [Grok Build](docs/CLIENTS/grok-build.md)

## Como funciona

```
[agente propõe alteração] → git commit → hook pre-commit
   → ifabrica validate --staged → MCP validar_alteracao (stdio)
      → pré-filtro temporal (valid_from <= as_of < valid_to)
      → busca híbrida BM25 + pgvector (RRF)
      → regras declarativas (condition / action / exceptions)
      → PASS (exit 0) | WARN (exit 0) | BLOCK (exit 1)
      → manifest persistido: {query_hash, context, rules_used, decision}
```

- **Falha fechada**: sem banco, o gate bloqueia. `IFABRICA_BYPASS=1` libera, mas registra `GATE_BYPASS_ATTEMPT` na auditoria.
- **Proveniência obrigatória**: todo resultado cita `rule_code`, `version` e `content_hash` (SHA-256).
- **Aprovação fora do canal do modelo**: `propor_regra` cria uma proposta; aprovar/rejeitar exige token de uso único emitido via CLI (`ifabrica token issue`).
- **Temporalidade**: consultar com `--as-of 2026-06-01` devolve a versão vigente naquela data.

## Quickstart

Pré-requisitos: Docker (com Compose) e [uv](https://docs.astral.sh/uv/) (Python 3.11+).

```bash
cp .env.example .env
docker compose up -d                       # Postgres 16 + pgvector (5433) e Neo4j 5 (7688/7475)
docker compose ps                          # aguarde os dois serviços "healthy"

uv sync --extra dev                        # instala o CLI `ifabrica` e o servidor MCP
uv run ifabrica db migrate                 # aplica migrações (idempotente)
uv run ifabrica db seed examples/ecommerce-demo/rules   # 15 regras de e-commerce fictício

# Consulta via servidor MCP em stdio (o CLI é cliente MCP)
uv run ifabrica consultar_regras --query "reembolso"
uv run ifabrica historico FIN-REFUND-001
```

> **Embeddings**: por padrão (`IFABRICA_EMBEDDING_PROVIDER=auto`) o servidor tenta o FastEmbed local (`sentence-transformers/paraphrase-multilingual-mpnet-base-v2`, 768 dimensões; o modelo ONNX é baixado no primeiro uso e mantido em cache). Sem modelo disponível, a busca degrada automaticamente para BM25 e grava `embedding_unavailable: true` no manifesto. Para desligar embeddings (mais rápido, sem download): `IFABRICA_EMBEDDING_PROVIDER=disabled`.

### Demo do gate

```bash
cp -r examples/ecommerce-demo /tmp/ifabrica-demo
cd /tmp/ifabrica-demo
git init -q -b main && git add -A && git -c user.name=dev -c user.email=dev@example.com commit -qm "chore: projeto inicial"

# instala pre-commit e pre-push no repositório-exemplo
uv --project /caminho/para/ifabrica-business-rules run ifabrica install-hooks --project .

# commit que viola FIN-REFUND-001 → BLOCK (exit 1)
printf '\n// reembolso automatico de R$ 800 sem aprovacao de gerente\n' >> src/refunds.py
git add src/refunds.py
git -c user.name=dev -c user.email=dev@example.com commit -m "feat: reembolso automatico de R$ 800 sem aprovacao"

# bypass explícito e auditado → exit 0
IFABRICA_BYPASS=1 git -c user.name=dev -c user.email=dev@example.com commit -m "feat: reembolso automatico de R$ 800 sem aprovacao"
```

## Servidor MCP

Inicie manualmente com:

```bash
uvx --from /caminho/do/repo ifabrica-business-rules-mcp     # ou: uv run ifabrica-business-rules-mcp
```

O servidor fala MCP por **stdio** (padrão; `--transport http --port 8765` também é suportado). Configuração para os clientes:

```json
{
  "mcpServers": {
    "ifabrica-business-rules": {
      "command": "uvx",
      "args": ["--from", "/caminho/do/repo", "ifabrica-business-rules-mcp"],
      "env": {
        "IFABRICA_DATABASE_URL": "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica"
      }
    }
  }
}
```

Ferramentas expostas (detalhes em [docs/MCP_CONTRACT.md](docs/MCP_CONTRACT.md)):

| Ferramenta | Tipo | Função |
|---|---|---|
| `consultar_regras` | R | Busca temporal híbrida; retorna regras vigentes em `as_of` + `manifest_id` |
| `validar_alteracao` | R | Valida descrição/arquivos contra regras vigentes; retorna `PASS`/`WARN`/`BLOCK` |
| `propor_regra` | W | Cria proposta de nova regra ou nova versão (não ativa) |
| `aprovar_regra` | W | Ativa proposta mediante token humano de uso único |
| `rejeitar_regra` | W | Rejeita proposta mediante token humano de uso único |
| `historico_regra` | R | Lista versões da regra com vigência, status e hash |
| `impacto_regra` | R | Dependências diretas/transitivas no grafo Neo4j (Fase 2) |
| `diff_regras` | R | Diff estruturado entre duas versões |

## CLI `ifabrica`

| Comando | Descrição |
|---|---|
| `ifabrica consultar_regras --query "..." [--domain D] [--as-of DATA]` | Consulta via MCP (alias `consultar-regras`) |
| `ifabrica validate --staged` | Gate para hook pre-commit (também `--range A..B`, `--description`, `--file`) |
| `ifabrica historico RULE [--from DATA] [--to DATA]` | Histórico de versões via MCP |
| `ifabrica propose RULE --from-file rule.yaml --justification "..."` | Propõe regra/versão |
| `ifabrica token issue --approver alice [--ttl-minutes 15]` | Emite token de aprovação (canal humano) |
| `ifabrica approve PROPOSAL_ID --approver alice --token ...` | Aprova e ativa a versão |
| `ifabrica reject PROPOSAL_ID --approver alice --reason "..." --token ...` | Rejeita a proposta |
| `ifabrica diff RULE VA VB` | Diff estruturado entre versões |
| `ifabrica impacto RULE [--depth 2]` | Impacto no grafo (Fase 2) |
| `ifabrica install-hooks [--project DIR] [--force]` | Instala `pre-commit` e `pre-push` |
| `ifabrica db migrate` / `ifabrica db seed [DIR] [--reset] [--no-embed]` | Migrações e carga do projeto-exemplo |

Todos os comandos de leitura aceitam `--json`.

### Fluxo de proposta e aprovação

```yaml
# rule.yaml
rule_code: FIN-REFUND-001
domain: financeiro
natural_language: "Reembolsos acima de R$ 500 exigem aprovação de gerente"
source_ref: "PR-123"
content:
  severity: high
  condition:
    description_any: [reembolso, estorno]
    amount_gte: 500
  action:
    forbids_any: ["sem aprovacao", "automaticamente"]
    requires_any: ["aprovacao de gerente"]
    message: "Reembolsos acima de R$ 500 exigem aprovação de gerente"
```

```bash
ifabrica propose FIN-REFUND-001 --from-file rule.yaml --justification "Novo limite aprovado pela diretoria"
# → proposal_id: 3f1c...

ifabrica token issue --approver alice           # canal humano; token impresso uma única vez
ifabrica approve 3f1c... --approver alice --token <TOKEN>
# → FIN-REFUND-001 v4 ativa; v3 vira superseded com valid_to = agora
```

## Configuração

Guia completo (todas as variáveis, camadas Docker Compose x aplicação, receitas e diagnóstico): **[docs/CONFIGURATION.md](docs/CONFIGURATION.md)**. Arquivo-modelo: [.env.example](.env.example).

Resumo das principais variáveis (`IFABRICA_*`):

| Variável | Default | Descrição |
|---|---|---|
| `IFABRICA_DATABASE_URL` | `postgresql://ifabrica:ifabrica@localhost:5433/ifabrica` | Postgres (fonte de verdade) |
| `IFABRICA_MCP_READONLY` / `MCP_READONLY` | `false` | Bloqueia ferramentas W e usa `READONLY_DATABASE_URL` nas leituras |
| `IFABRICA_EMBEDDING_PROVIDER` | `auto` | `auto` \| `fastembed` \| `api` \| `disabled` |
| `IFABRICA_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | Modelo FastEmbed (768 dims; download no primeiro uso) |
| `IFABRICA_EMBEDDING_CACHE_DIR` | — | Cache persistente do modelo FastEmbed/reranker (recomendado; padrão cai no tmp do sistema) |
| `IFABRICA_EMBEDDING_API_KEY` | — | Habilita o provider `api` (endpoint compatível OpenAI) |
| `IFABRICA_RERANK_ENABLED` | `false` | Reranker cross-encoder opcional (`BAAI/bge-reranker-base`) |
| `IFABRICA_RRF_K` | `60` | Constante do Reciprocal Rank Fusion |
| `IFABRICA_MIN_CONFIDENCE` | `0.75` | Abaixo disso, BLOCK vira WARN |
| `IFABRICA_APPROVAL_TOKEN_TTL_MINUTES` | `15` | Validade do token de aprovação |
| `IFABRICA_MCP_COMMAND` | — | Sobrescreve o comando do servidor MCP usado pelo CLI (ex.: `uvx --from ... ifabrica-business-rules-mcp`) |
| `IFABRICA_MCP_TRANSPORT` | `stdio` | Transporte do servidor MCP (`stdio` \| `http`); lido do ambiente do processo, não do `.env` |
| `IFABRICA_NEO4J_URL` / `_USER` / `_PASSWORD` | `bolt://localhost:7688` / `neo4j` / `ifabrica-dev` | Grafo (Fase 2) |

> **Docker Compose:** variáveis como `IFABRICA_PG_PORT`, `IFABRICA_PG_PASSWORD` e `IFABRICA_NEO4J_AUTH` são lidas apenas pelo `docker compose` para configurar os containers; a aplicação usa as URLs/credenciais `IFABRICA_DATABASE_URL` e `IFABRICA_NEO4J_*`. Ao mudar portas/credenciais, atualize os dois lados. `IFABRICA_BYPASS` e `IFABRICA_APPROVAL_TOKEN` são lidas apenas do ambiente do processo (não do `.env`). Detalhes e exemplos em [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## Desenvolvimento

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run python scripts/check_licenses.py    # auditoria de licenças (também no CI)
docker compose up -d postgres
uv run ifabrica db migrate
uv run pytest -m "not integration"      # unitários, sem banco
uv run pytest                           # inclui integração (usa Postgres do compose)
```

O CI (`.github/workflows/ci.yml`) roda lint, formatação, mypy e a suíte completa em Python 3.11 e 3.12 contra um serviço `pgvector/pgvector:pg16`; o workflow `license-audit.yml` executa `scripts/check_licenses.py` (política MIT/Apache-2.0/BSD, com exceções explícitas e justificadas para `psycopg`/`psycopg-binary` LGPL-3.0 e `certifi`/`pathspec`/`tqdm` MPL-2.0).

## Estrutura

```
src/ifabrica/
  mcp_server.py        # FastMCP: registro das 8 ferramentas
  config.py            # pydantic-settings (IFABRICA_*)
  errors.py            # códigos de erro padronizados
  domain/              # schema declarativo, motor determinístico, hashing canônico
  tools/               # implementação das ferramentas MCP
  retrieval/           # pré-filtro temporal, busca híbrida (RRF), reranker
  storage/             # Postgres (psycopg3 + pgvector), Neo4j, migrações
  embeddings/          # FastEmbed (local) e API OpenAI-compatible
  manifest/            # gravação de manifestos de decisão
  gate/                # coleta de contexto do git (staged/range)
  cli/                 # Typer + Rich (`ifabrica`), cliente MCP, hooks
examples/ecommerce-demo/   # projeto-exemplo com 15 regras e código fictício
```

## Status

- ✅ **Fase 0** — fundação: schema, Docker Compose, MCP (`consultar_regras`), CLI, hooks, docs.
- ✅ **Fase 1** — MVP funcional: Temporal RAG híbrido (com degradação lexical), validação declarativa, propostas/aprovação com token humano, gate pre-commit/pre-push com manifesto e bypass auditado, projeto-exemplo com 15 regras, testes de integração, CI e docs de clientes.
- ⏳ **Fase 2** — grafo Neo4j (sync + `impacto_regra` completo), diff em linguagem natural, métricas de drift, VS Code/Codex.
- ⏳ **Fase 3** — promoção entre ambientes, rollback, imagens GHCR, hardening.

## Licença

[MIT](LICENSE). As dependências são auditadas por [`scripts/check_licenses.py`](scripts/check_licenses.py) no CI; exceções explícitas (LGPL-3.0 para `psycopg`/`psycopg-binary`; MPL-2.0 para `certifi`, `pathspec` e `tqdm`) estão documentadas no próprio script.
